"""Synthetic API journeys for draft visibility and explicit Coach replacement."""

from copy import deepcopy
from datetime import timedelta
import sqlite3
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api.deps import get_database
from api.routers import coach, swim_imports
from data.database import Database
from data import swim_import_store as store
from data import swim_program_store as library
from tests.smoke._swim_import_fixtures import SERIES_WEEK, SOURCE, flat_series_week
from tests.smoke.test_api_swim_coach import Provider, broken_call, call
from tests.smoke.test_swim_import_store import capture, content, parse, patch, prepare
from tests.smoke.test_swim_program_store import NOW

pytestmark = pytest.mark.smoke
ROOT = "/api/swim-imports"


def command(revision, **kwargs):
    return {"request_id": str(uuid4()), "expected_revision": revision, **kwargs}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    db = Database(str(tmp_path / "draft.sqlite"))
    app = FastAPI()
    app.include_router(swim_imports.router)
    app.dependency_overrides[get_database] = lambda: db
    provider = Provider()
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    with TestClient(app) as client:
        yield client, db, provider


def test_empty_archive_restore_parse_and_delete(setup):
    client, db, _ = setup
    raw = {"request_id": str(uuid4()), "source_text": SOURCE + "PRIVATE_CANARY", "source_label": "One"}
    first = client.post(ROOT, json=raw).json()
    other = client.post(ROOT, json={**raw, "request_id": str(uuid4())}).json()
    url = f"{ROOT}/{first['import_id']}"
    archive = command(0, action="archive")
    result = client.post(url + "/lifecycle", json=archive)
    assert result.status_code == 200
    assert result.json() == {"import_id": first["import_id"], "revision": 1, "state": "archived"}
    assert client.post(url + "/lifecycle", json=archive).json() == result.json()
    archived = client.get(url).json()
    assert archived["archived"] and archived["document"] is None
    assert store.list_drafts(Database(db.db_path), archived=True) == [archived]
    assert client.get(ROOT + "?archived=true").json()["items"] == [archived]
    assert client.get(ROOT).json()["items"] == [other]
    assert client.post(url + "/parse", json=command(1, content=content())).status_code == 409
    assert client.post(url + "/lifecycle", json=command(0, action="delete")).status_code == 409
    assert client.post(url + "/lifecycle", json=command(1, action="restore")).json()["revision"] == 2
    assert not client.get(url).json()["archived"]
    rich = client.post(url + "/parse", json=command(2, content=content())).json()
    assert rich["revision"] == 3 and rich["document"]
    assert client.get(url + "/revisions/0").json() == first
    delete = command(3, action="delete")
    deleted = client.post(url + "/lifecycle", json=delete)
    assert deleted.json() == {"import_id": first["import_id"], "revision": 4, "state": "deleted"}
    assert client.post(url + "/lifecycle", json=delete).json() == deleted.json()
    for reply in (
        client.get(url), client.get(url + "/revisions/0"), client.post(ROOT, json=raw),
        client.post(url + "/lifecycle", json=command(4, action="restore")),
    ):
        assert reply.status_code == 410 and reply.json()["detail"]["code"] == "swim_import_deleted"
        assert "PRIVATE_CANARY" not in reply.text
    assert client.get(ROOT + "?archived=true").json()["items"] == []
    assert client.get(ROOT).json()["items"] == [other]


def test_archive_aba_invalidates_previews_and_keeps_saved_receipt(setup):
    client, db, _ = setup
    draft = parse(db, capture(db))
    url = f"{ROOT}/{draft['import_id']}"
    saved_preview = prepare(db, draft)
    saved = library.confirm_preview(db, saved_preview["preview_id"], now=NOW)
    stale = prepare(db, draft, base=1)
    assert client.post(url + "/lifecycle", json=command(1, action="archive")).status_code == 200
    assert client.post(url + "/preview", json={
        "draft_revision": 2, "request_id": str(uuid4()), "base_library_revision": 1,
    }).status_code == 409
    assert client.post(url + "/lifecycle", json=command(2, action="restore")).status_code == 200
    restored = client.get(url).json()
    assert restored["revision"] == 3 and restored["document"] == draft["document"]
    with pytest.raises(library.SwimProgramError, match="stale"):
        library.confirm_preview(db, stale["preview_id"], now=NOW)
    assert client.post(url + "/lifecycle", json=command(3, action="archive")).status_code == 200
    assert client.post(url + "/lifecycle", json=command(4, action="delete")).status_code == 200
    assert library.get_version(db, saved["program_id"]) == saved
    assert library.confirm_preview(db, saved_preview["preview_id"], now=NOW) == saved


def test_reparse_asks_then_previews_without_writing_until_confirmation(setup):
    client, db, provider = setup
    draft = parse(db, capture(db, SERIES_WEEK), **flat_series_week())
    assert draft["summary"]["distance_meters"] == 4150
    draft = patch(db, draft, {"op": "set_title", "title": "Manual title"})
    url = f"{ROOT}/{draft['import_id']}"
    provider.supports_required_tool_choice = False
    wrong = call("parse_swim_import", {"content": flat_series_week()})
    provider.rounds.extend([wrong, wrong])
    request = command(2, message="Разобрать заново")
    response = client.post(url + "/reparse", json=request)
    assert response.status_code == 200
    question = response.json()
    assert "после всех кругов" in question["message"]
    assert question["candidate_id"] is question["document"] is question["summary"] is None
    assert client.get(url).json() == draft
    answer = command(2, message="После всех кругов", chat_id=question["chat_id"])
    candidate = client.post(url + "/reparse", json=answer).json()
    assert candidate["import_id"] == draft["import_id"] and candidate["revision"] == 2
    assert candidate["summary"]["distance_meters"] == 6800
    assert candidate["summary"]["source_gaps"] == []
    assert client.post(url + "/reparse", json=answer).json() == candidate
    assert client.get(url).json() == draft
    other = parse(db, capture(db))
    other_url = f"{ROOT}/{other['import_id']}"
    assert client.post(other_url + "/reparse", json=command(
        1, message="В каждом круге", chat_id=question["chat_id"],
    )).status_code == 409
    assert client.post(other_url + "/reparse/confirm", json=command(
        1, candidate_id=candidate["candidate_id"],
    )).status_code == 409
    assert len(provider.calls) == 2
    confirm = command(2, candidate_id=candidate["candidate_id"])
    accepted = client.post(url + "/reparse/confirm", json=confirm).json()
    assert accepted["revision"] == 3 and accepted["document"] == candidate["document"]
    assert accepted["summary"] == candidate["summary"]
    assert accepted["source_text"] == SERIES_WEEK and accepted["program_id"] == draft["program_id"]
    assert client.post(url + "/reparse/confirm", json=confirm).json() == accepted
    assert client.get(url).json() == accepted and client.get(url + "/revisions/2").json() == draft
    assert prepare(db, accepted)["document"] == accepted["document"]
    assert library.list_programs(db) == []
    assert len(store.list_drafts(db)) == 2


def _proposal(setup):
    client, db, provider = setup
    draft = parse(db, capture(db))
    url = f"{ROOT}/{draft['import_id']}"
    updated = content()
    updated["title"] = "Proposed title"
    provider.rounds.append(call("parse_swim_import", {"content": updated}))
    request = command(1, message="Разобрать заново")
    response = client.post(url + "/reparse", json=request)
    assert response.status_code == 200 and response.json()["document"]["title"] == "Proposed title"
    assert client.get(url).json() == draft
    return draft, url, request, command(1, candidate_id=response.json()["candidate_id"])


def test_pending_confirm_is_bound_to_exact_draft_and_rolls_back(setup):
    client, db, provider = setup
    draft, url, request, confirm = _proposal(setup)
    assert client.post(url + "/reparse", json={**request, "message": "different"}).status_code == 409
    assert len(provider.calls) == 1
    assert client.post(url + "/reparse/confirm", json={**confirm, "document": {}}).status_code == 422
    with db._connect() as conn:
        conn.execute("CREATE TRIGGER fail BEFORE INSERT ON swim_import_revisions "
                     "BEGIN SELECT RAISE(ABORT,'synthetic'); END")
    assert client.post(url + "/reparse/confirm", json=confirm).status_code == 503
    assert client.get(url).json() == draft
    with db._connect() as conn:
        conn.execute("DROP TRIGGER fail")
    old_preview = prepare(db, draft)
    accepted = client.post(url + "/reparse/confirm", json=confirm).json()
    assert accepted["revision"] == 2 and accepted["document"]["title"] == "Proposed title"
    with pytest.raises(library.SwimProgramError, match="stale"):
        library.confirm_preview(db, old_preview["preview_id"], now=NOW)
    assert client.post(url + "/reparse/confirm", json={**confirm, "request_id": str(uuid4())}).status_code == 409
    assert client.post(url + "/reparse", json=request).status_code == 409
    assert client.get(url).json() == accepted
    assert client.post(url + "/lifecycle", json=command(2, action="delete")).status_code == 200
    assert client.post(url + "/reparse/confirm", json=confirm).status_code == 410


@pytest.mark.parametrize("operation", ["archive", "delete", "edit"])
def test_late_coach_answer_cannot_write_after_user_change(setup, monkeypatch, operation):
    client, db, provider = setup
    draft = parse(db, capture(db))
    url = f"{ROOT}/{draft['import_id']}"
    request = command(1, message="Again")

    def late_answer(*args, **kwargs):
        duplicate = client.post(url + "/reparse", json=request)
        assert duplicate.status_code == 409
        if operation == "edit":
            patch(db, draft, {"op": "set_title", "title": "New title"})
        else:
            assert client.post(url + "/lifecycle", json=command(1, action=operation)).status_code == 200
        return call("parse_swim_import", {"content": content()})

    monkeypatch.setattr(provider, "generate_with_tools", late_answer)
    reply = client.post(url + "/reparse", json=request)
    assert reply.status_code in (409, 410)
    assert "candidate_id" not in reply.text
    if operation == "delete":
        assert client.get(url).status_code == 410
    else:
        new = client.get(url).json()
        assert new["revision"] == 2
        if operation == "edit":
            assert new["document"]["title"] == "New title"
        else:
            assert new["archived"] and new["document"] == draft["document"]


@pytest.mark.parametrize("invalid", [
    call("patch_swim_import", {"operation": {"op": "set_title", "title": "Injected"}}),
    call("delete_swim_import", {"action": "delete"}),
    {"provider_error": "payment_required"},
    {"text": "PRIVATE_CANARY", "tool_calls": []},
])
def test_reparse_never_executes_writes_or_trusts_free_form_success(setup, invalid):
    client, db, provider = setup
    draft = parse(db, capture(db))
    url = f"{ROOT}/{draft['import_id']}"
    provider.rounds.append(deepcopy(invalid))
    response = client.post(url + "/reparse", json=command(1, message="Again"))
    assert response.status_code == 422 and "PRIVATE_CANARY" not in response.text
    assert client.get(url).json() == draft
    with db._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM swim_import_reparses").fetchone()[0] == 0


def test_reparse_keeps_bounded_recovery_and_expires_unused_candidate(setup, monkeypatch):
    from data import swim_import_reparse

    client, db, provider = setup
    monkeypatch.setattr(swim_import_reparse, "_instant", lambda _: NOW)
    provider.rounds.append(broken_call())
    draft, url, request, confirm = _proposal(setup)
    assert len(provider.calls) == 2
    assert all(
        {schema["name"] for schema in schemas} == {"parse_swim_import", "ask_swim_import_question"}
        for _, schemas, _ in provider.calls
    )
    monkeypatch.setattr(swim_import_reparse, "_instant", lambda _: NOW + timedelta(minutes=30))
    reply = client.post(url + "/reparse/confirm", json=confirm)
    assert reply.status_code == 410 and reply.json()["detail"]["code"] == "swim_import_reparse_expired"
    assert client.get(url).json() == draft
    provider.rounds.append(call("ask_swim_import_question", {"question": "Где проходит занятие?"}))
    assert client.post(url + "/reparse", json=command(1, message="Again")).json()["document"] is None
    with db._connect() as conn:
        assert not conn.execute("SELECT 1 FROM swim_import_reparses WHERE request_id=?",
                                (request["request_id"],)).fetchone()


def test_candidate_and_archive_survive_backup_but_not_full_reset(setup, tmp_path):
    from data import swim_import_reparse
    from models.swim_import import SwimImportReparseConfirmRequest

    client, db, _ = setup
    draft, url, _, confirm = _proposal(setup)
    empty = capture(db)
    archive_url = f"{ROOT}/{empty['import_id']}/lifecycle"
    assert client.post(archive_url, json=command(0, action="archive")).status_code == 200
    path = tmp_path / "restored.sqlite"
    source, backup = db._connect(), sqlite3.connect(path)
    try:
        source.backup(backup)
    finally:
        source.close()
        backup.close()
    db.clear_all_data()
    assert client.get(url).status_code == 404 and store.list_drafts(db, archived=True) == []
    with db._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM swim_import_reparses").fetchone()[0] == 0
    restored = Database(str(path))
    assert store.list_drafts(restored, archived=True)[0]["import_id"] == empty["import_id"]
    assert store.get_draft(restored, draft["import_id"]) == draft
    result = swim_import_reparse.confirm(
        restored, draft["import_id"], SwimImportReparseConfirmRequest(**confirm),
    )
    assert result["revision"] == 2


def test_lifecycle_and_candidates_obey_selected_store(tmp_path, monkeypatch):
    from api import deps
    from config.settings import Settings

    monkeypatch.setattr(Settings, "DATABASE_PATH", str(tmp_path / "real.sqlite"))
    monkeypatch.setattr(deps, "DEMO_DB_PATH", str(tmp_path / "demo.sqlite"))
    provider = Provider([call("parse_swim_import", {"content": content()})])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    app = FastAPI()
    app.include_router(swim_imports.router)
    deps._reset_db_cache()
    try:
        with TestClient(app) as client:
            response = client.post(ROOT + "?demo=1", json={"source_text": SOURCE, "request_id": str(uuid4())})
            url = f"{ROOT}/{response.json()['import_id']}"
            assert client.post(url + "/parse?demo=1", json=command(0, content=content())).status_code == 200
            proposal = client.post(url + "/reparse?demo=1", json=command(1, message="Again")).json()
            confirm = command(1, candidate_id=proposal["candidate_id"])
            assert client.post(url + "/reparse/confirm", json=confirm).status_code == 404
            assert client.post(url + "/lifecycle", json=command(1, action="delete")).status_code == 404
            assert client.post(url + "/reparse/confirm?demo=1", json=confirm).status_code == 200
            assert client.get(ROOT).json()["items"] == []
    finally:
        deps._reset_db_cache()


def test_legacy_sources_remain_active_without_rewriting_receipts(setup):
    client, db, _ = setup
    draft = parse(db, capture(db))
    empty = capture(db)
    with db._connect() as conn:
        before = conn.execute("SELECT * FROM swim_import_revisions ORDER BY rowid").fetchall()
        conn.execute("DROP TABLE swim_import_reparses")
    reopened = Database(db.db_path)
    assert store.list_drafts(reopened) == [empty, draft]
    with reopened._connect() as conn:
        assert conn.execute("SELECT * FROM swim_import_revisions ORDER BY rowid").fetchall() == before
    url = f"{ROOT}/{empty['import_id']}"
    assert client.post(url + "/lifecycle", json=command(0, action="delete")).json()["state"] == "deleted"
    assert client.get(url).status_code == 410
    assert client.get(ROOT).json()["items"] == [draft]


def test_two_candidate_confirmations_have_one_winner(setup):
    from concurrent.futures import ThreadPoolExecutor
    from data import swim_import_reparse
    from models.swim_import import SwimImportReparseConfirmRequest

    client, db, provider = setup
    draft, url, _, first = _proposal(setup)
    provider.rounds.append(call("parse_swim_import", {"content": content()}))
    other = client.post(url + "/reparse", json=command(1, message="Another attempt")).json()
    second = command(1, candidate_id=other["candidate_id"])

    def confirm(payload):
        try:
            return swim_import_reparse.confirm(
                db, draft["import_id"], SwimImportReparseConfirmRequest(**payload),
            )["revision"]
        except store.SwimImportError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert set(pool.map(confirm, [first, second])) == {2, "swim_import_stale"}
    assert client.get(url).json()["revision"] == 2
    assert client.get(url + "/revisions/1").json() == draft


def test_reparse_scope_survives_rest_and_duplicate_without_replacing_draft(setup):
    client, db, provider = setup
    draft = parse(db, capture(db, SERIES_WEEK), **flat_series_week())
    url = f"{ROOT}/{draft['import_id']}/reparse"
    parse_call = call("parse_swim_import", {"content": flat_series_week()})
    rest = call("ask_swim_import_question", {"question": "Сколько выдохов?"})
    repeat = call("parse_swim_import", {"question": "100 м купание в каждом круге или после всех кругов?"})
    provider.rounds = [parse_call, rest, repeat, parse_call]
    first = client.post(url, json=command(1, message="Разобрать")).json()
    chat = first["chat_id"]
    answer = command(1, message="После всех кругов", chat_id=chat)
    second = client.post(url, json=answer).json()
    assert second["message"] == "Сколько выдохов?"
    assert client.post(url, json=answer).json() == second
    assert "swim_rounds" not in str(second)
    final = command(1, message="Три выдоха.", chat_id=chat)
    candidate = client.post(url, json=final).json()
    assert candidate["summary"]["distance_meters"] == 6800
    assert "swim_rounds" not in str(provider.calls)
    assert store.get_draft(db, draft["import_id"]) == draft
    assert len(provider.calls) == 4


def test_clarification_memory_outlives_reparse_window_without_exposing_receipt(setup):
    client, db, provider = setup
    draft = parse(db, capture(db, SERIES_WEEK), **flat_series_week())
    url = f"{ROOT}/{draft['import_id']}/reparse"
    ask = "Как выполнять смену рук?"
    question = call("ask_swim_import_question", {"question": ask})
    provider.rounds = [
        question, *[call("ask_swim_import_question", {"question": f"Уточнение {i}?"}) for i in range(10)],
        question, call("parse_swim_import", {"content": flat_series_week()}),
    ]
    first = client.post(url, json=command(1, message="После всех кругов")).json()
    chat = first["chat_id"]
    answer = "Поочерёдно с доской"
    for message in [answer, *[f"Ответ {i}" for i in range(9)]]:
        result = client.post(url, json=command(1, chat_id=chat, message=message)).json()
        assert "swim_rounds" not in result and result["candidate_id"] is None
    final = command(1, chat_id=chat, message="ДЗ 2. Серия 12х100м. Отдых только между повторами.")
    candidate = client.post(url, json=final).json()
    assert candidate["summary"]["distance_meters"] == 6800
    assert candidate["document"]["workouts"][1]["steps"][2]["last_rest"] == "omit"
    assert client.post(url, json=final).json() == candidate
    assert store.get_draft(db, draft["import_id"]) == draft
    messages, _, prompt = provider.calls[-1]
    assert answer not in prompt and any(answer in m["content"] and m["role"] == "user" for m in messages)
    assert "swim_rounds" not in str(provider.calls)
