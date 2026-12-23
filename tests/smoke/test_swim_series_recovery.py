"""A failed series alignment gets one bounded, source-only second attempt."""

import json

import pytest

from api.routers import coach
from data import swim_import_store as store, swim_program_store as library
from models.swim_coach_tools import SwimCoachTools
from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week
from tests.smoke.test_api_swim_coach import (
    Provider, _ask, broken_call, call, events, request, setup as coach_setup,  # noqa: F401
)
from tests.smoke.test_swim_exercise import definition
from tests.smoke.test_swim_exercise_context import RequiredProvider
from tests.smoke.test_swim_exercise_store import save
from tests.smoke.test_swim_import_lifecycle import ROOT, command, setup as reparse_setup  # noqa: F401
from tests.smoke.test_swim_import_store import capture, parse

pytestmark = pytest.mark.smoke

_URL = "/api/coach/swim-import"
_SOURCE = SERIES_WEEK.replace("900м кроль", "850м кроль SOURCE_CANARY").replace(
    "300 м на спине", "300 м (25 м на спине + 50 м кроль)"
)
_ANSWER = (
    "ДЗ 1: 100 м купание один раз после всех четырёх кругов. "
    "ДЗ 2: 12×100 м, отдых 3 выдоха после каждой сотни, включая последнюю."
)
_MARKER = "SWIM_SERIES_FLAT_RETRY"


def _attempt(*, wrong=False):
    data = flat_series_week()
    steps = data["workouts"][0]["steps"]
    steps[1].update(stroke="freestyle", quantity={"kind": "distance", "meters": 850})
    steps[-1:] = steps[-1]["steps"]
    if wrong:
        data["title"] = "REJECTED_CANARY"
        steps[3]["quantity"]["meters"] = 150  # 3x50 incorrectly collapsed
    return call("parse_swim_import", {"content": data})


def _check_prompt(provider):
    first, second = provider.calls[-2:]
    assert _MARKER not in first[2] and "repeat.kind=count" in first[2]
    messages, schemas, system = second
    guidance, data = system.split("\nSOURCE_DATA_JSON\n")
    assert _MARKER in guidance and "repeat.kind=count" not in guidance and "last_rest=" not in guidance
    assert "quantity=attempts" not in guidance and "quantity.meters" in guidance
    assert "ДЗ 1: 400, 850, 100, 50, 50, 100" in guidance
    assert "ДЗ 2: 400, 100, 100, 300, 100" in guidance
    assert "ДЗ 3: 500, 50, 400" in guidance
    assert "300 м = 4 × (25 м + 50 м)" in guidance
    assert "SOURCE_CANARY" not in guidance and json.loads(data)["source_text"] == _SOURCE
    assert "REJECTED_CANARY" not in str(second) and "swim_import_series_mismatch" not in str(second)
    assert _ANSWER not in guidance and {"role": "user", "content": _ANSWER} in messages
    assert schemas == first[1]


def _check_result(result):
    assert result["summary"]["distance_meters"] == 6750 and not result["summary"]["source_gaps"]
    one, two, three = result["document"]["workouts"]
    assert one["steps"][1]["stroke"] == "freestyle"
    assert one["steps"][3]["steps"][0]["steps"][0]["equipment"] == ["fins"]
    assert two["steps"][2]["last_rest"] == "include"
    assert two["steps"][2]["steps"][1]["breaths"]["minimum"] == 3
    assert "25 м на спине + 50 м кроль" in two["steps"][3]["instructions"]
    assert "Чётные 125м + 75м" in three["steps"][2]["instructions"]


def test_single_mismatch_recovers_with_original_context(coach_setup, monkeypatch):  # noqa: F811
    client, db, tmp = coach_setup
    save(db, {**definition(), "aliases": ["разминка"]})
    empty = capture(db, _SOURCE)

    class Required(Provider):
        supports_required_tool_choice = True

        def generate_with_tools(self, messages, tools, system_prompt="", *, require_tool=False):
            assert require_tool and store.get_draft(db, empty["import_id"]) == empty
            return super().generate_with_tools(messages, tools, system_prompt)

    provider = Required([_attempt(wrong=True), _attempt()])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    out = events(client.post(_URL, json=request(empty, intent="parse", message=_ANSWER)))
    assert len(provider.calls) == 2
    _check_prompt(provider)
    assert '"swim_exercises"' in provider.calls[1][0][0]["content"]
    assert [e["status"] for e in out if e["type"] == "tool_call"] == ["error", "done"]
    status = next(e for e in out if e["type"] == "swim_import")
    assert (status["status"], status["revision"], status["code"]) == ("draft", 1, None)
    saved = store.get_draft(db, empty["import_id"])
    _check_result(saved)
    assert saved["source_text"] == _SOURCE and not library.list_programs(db)
    for forbidden in (_MARKER, "REJECTED_CANARY", "swim_exercises"):
        assert forbidden not in str(out)
        assert all(forbidden not in p.read_text() for p in (tmp / "chats").rglob("*.json"))


@pytest.mark.parametrize("wrong", [False, True])
def test_reparse_only_proposes_after_alignment(reparse_setup, wrong):  # noqa: F811
    client, db, provider = reparse_setup
    draft = parse(db, capture(db, _SOURCE), **flat_series_week())
    url = f"{ROOT}/{draft['import_id']}/reparse"
    body = command(1, message=_ANSWER)
    provider.rounds = [_attempt(wrong=True), _attempt(wrong=wrong), _attempt()]
    result = client.post(url, json=body).json()
    assert client.post(url, json=body).json() == result
    assert len(provider.calls) == 2
    _check_prompt(provider)
    if wrong:
        assert result["candidate_id"] is result["document"] is result["summary"] is None
        assert "вручную" in result["message"] and "?" not in result["message"]
    else:
        assert result["candidate_id"]
        _check_result(result)
    assert store.get_draft(db, draft["import_id"]) == draft and not library.list_programs(db)


@pytest.mark.parametrize("first", [_attempt(wrong=True), broken_call(), broken_call("stop"), _ask("Как плыть?")])
def test_shared_budget_stops_without_a_fake_question(coach_setup, monkeypatch, first):  # noqa: F811
    client, db, _ = coach_setup
    empty = capture(db, _SOURCE)
    provider = Provider()
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    if first == _ask("Как плыть?"):
        provider.rounds = [first]
        initial = events(client.post(_URL, json=request(empty)))
        body = request(empty, message="Кролем.", chat_id=initial[0]["chat_id"])
    else:
        body = request(empty, message=_ANSWER)
    provider.rounds = [first, _attempt(wrong=True), _attempt()]
    out = events(client.post(_URL, json=body))
    assert provider.rounds == [_attempt()]
    reply = next(e["content"] for e in out if e["type"] == "token")
    assert "вручную" in reply and "не изменён" in reply and "Исходник сохранён" in reply
    assert "Нужно уточнить" not in reply and "?" not in reply and "REJECTED_CANARY" not in reply
    assert store.get_draft(db, empty["import_id"]) == empty


def test_final_attempt_can_still_require_a_real_answer(coach_setup, monkeypatch):  # noqa: F811
    client, db, _ = coach_setup
    empty = capture(db, _SOURCE)
    provider = Provider([_attempt(wrong=True), _attempt(), _attempt()])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    out = events(client.post(_URL, json=request(empty)))
    assert len(provider.calls) == 2 and "после всех кругов?" in str(out)
    assert store.get_draft(db, empty["import_id"]) == empty
    events(client.post(_URL, json=request(empty, chat_id=out[0]["chat_id"], message=_ANSWER)))
    _check_result(store.get_draft(db, empty["import_id"]))


@pytest.mark.parametrize("case", ["mixed", "schema", "stale"])
def test_only_one_specific_rejection_can_retry(coach_setup, monkeypatch, case):  # noqa: F811
    client, db, _ = coach_setup
    empty = capture(db, _SOURCE)
    first = _attempt(wrong=True)
    if case == "mixed":
        first["tool_calls"].extend(call("get_swim_import", {})["tool_calls"])
    elif case == "schema":
        first = call("parse_swim_import", {"content": {}})
    else:
        execute = SwimCoachTools.execute_tool

        def race(tools, name, **kwargs):
            result = execute(tools, name, **kwargs)
            assert result["error"] == "swim_import_series_mismatch"
            parse(db, empty, **flat_series_week())
            return result

        monkeypatch.setattr(SwimCoachTools, "execute_tool", race)
    provider = Provider([first, _attempt()])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    out = events(client.post(_URL, json=request(empty, message=_ANSWER)))
    assert len(provider.calls) == 1
    if case == "stale":
        assert "swim_import_stale" in str(out)
    else:
        assert store.get_draft(db, empty["import_id"]) == empty


def test_correct_first_attempt_needs_no_repair(coach_setup, monkeypatch):  # noqa: F811
    client, db, _ = coach_setup
    empty = capture(db, _SOURCE)
    provider = RequiredProvider([_attempt()])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    events(client.post(_URL, json=request(empty, intent="parse", message=_ANSWER)))
    assert len(provider.calls) == 1 and _MARKER not in provider.calls[0][2]
    _check_result(store.get_draft(db, empty["import_id"]))


@pytest.mark.parametrize("final", [
    {"text": "PRIVATE_CANARY", "tool_calls": []}, call("get_swim_import", {}),
])
def test_unproductive_retry_stops_safely(coach_setup, monkeypatch, final):  # noqa: F811
    client, db, _ = coach_setup
    empty = capture(db, _SOURCE)
    provider = Provider([_attempt(wrong=True), final])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    out = events(client.post(_URL, json=request(empty, message=_ANSWER)))
    assert "вручную" in str(out) and "PRIVATE_CANARY" not in str(out)
    assert store.get_draft(db, empty["import_id"]) == empty


@pytest.mark.parametrize("row", ["текст 100м", "3х50м и 75м", "3х50м + 4х25м"])
def test_hints_never_suggest_partial_alignment(row):
    from models.swim_import_series import flat_series_hints

    assert not flat_series_hints(_SOURCE.replace("3х50м в ластах", row))
