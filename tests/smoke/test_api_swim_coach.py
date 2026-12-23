"""Source-bound import turns never run ordinary Coach writes or trust AI status."""

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
from openai import APIStatusError
import pytest

from api.deps import get_database
from api.routers import coach
from data.database import Database
from data import swim_import_store as drafts
from data import swim_program_store as library
from models.ai_providers import DeepSeekProvider, DeepSeekResponsesProvider
from tests.smoke.test_swim_import_store import capture, content, parse
from api.swim_coach_contract import SwimCoachTurnRequest

pytestmark = pytest.mark.smoke


class Provider:
    def __init__(self, rounds=()):
        self.rounds = list(rounds)
        self.calls = []

    def supports_native_tools(self):
        return True

    def generate_with_tools(self, messages, tools, system_prompt=""):
        self.calls.append((deepcopy(messages), deepcopy(tools), system_prompt))
        if self.rounds:
            result = self.rounds.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        return {"text": "SAVED AND SENT PRIVATE_CANARY", "tool_calls": []}


def call(name, arguments):
    return {
        "text": "",
        "tool_calls": [{"id": "call1", "name": name, "arguments": arguments}],
    }


def broken_call(finish_reason="length", name="parse_swim_import"):
    """A mutation call whose wire arguments were destroyed before the adapter."""
    return {
        "text": "",
        "finish_reason": finish_reason,
        "tool_calls": [
            {
                "id": "call1",
                "name": name,
                "arguments": {},
                "arguments_error": "invalid_json",
            }
        ],
    }


def three_workout_content():
    """Synthetic week: nested repeats, a seconds rest and a breaths rest."""
    from tests.smoke._swim_import_fixtures import meters

    base = content()
    return {
        "title": base["title"],
        "source_spans": base["source_spans"],
        "workouts": [
            {
                "id": "week-1",
                "title": "Intervals",
                "environment": "pool",
                "pool_length_meters": 25,
                "steps": [
                    {
                        "kind": "group",
                        "id": "w1.series",
                        "name": "4x100 m",
                        "repeat": {
                            "kind": "count",
                            "count": {"minimum": 4, "maximum": 4},
                        },
                        "last_rest": "omit",
                        "steps": [
                            meters("w1.swim", 100),
                            {
                                "id": "w1.rest",
                                "kind": "rest",
                                "mode": "fixed",
                                "seconds": {"minimum": 20, "maximum": 20},
                            },
                        ],
                    },
                    meters("w1.main", 200),
                ],
            },
            {
                "id": "week-2",
                "title": "Endurance",
                "environment": "pool",
                "pool_length_meters": 25,
                "steps": [
                    meters("w2.main", 400),
                    {
                        "id": "w2.rest",
                        "kind": "rest",
                        "mode": "open",
                        "breaths": {"minimum": 3, "maximum": 4},
                    },
                ],
            },
            {
                "id": "week-3",
                "title": "Open water",
                "environment": "open_water",
                "pool_length_meters": None,
                "steps": [meters("w3.main", 1000)],
            },
        ],
    }


@pytest.fixture
def setup(tmp_path, monkeypatch):
    from config.settings import Settings

    monkeypatch.setattr(Settings, "CHATS_DIR", str(tmp_path / "chats"))
    db = Database(str(tmp_path / "coach.sqlite"))
    app = FastAPI()
    app.include_router(coach.router)
    app.dependency_overrides[get_database] = lambda: db

    def forbid(*args, **kwargs):
        raise AssertionError("ordinary planning/recovery path entered")

    monkeypatch.setattr(coach, "run_recovery_replan_loop", forbid)
    monkeypatch.setattr(coach, "current_plan_snapshot", forbid)
    monkeypatch.setattr(coach, "_load_metrics_context", forbid)
    monkeypatch.setattr(db, "save_coach_proposal", forbid)
    with TestClient(app) as client:
        yield client, db, tmp_path


def request(draft, **values):
    return {
        "message": "Interpret the retained source",
        "import_id": draft["import_id"],
        "expected_revision": draft["revision"],
        "request_id": str(uuid4()),
        **values,
    }


def events(response):
    assert response.status_code == 200, response.text
    return [
        json.loads(line[5:].strip())
        for line in response.text.splitlines()
        if line.startswith("data:")
    ]


@pytest.mark.parametrize("provider_class", [DeepSeekProvider, DeepSeekResponsesProvider])
@pytest.mark.parametrize(
    "http_status, code, message",
    [
        (402, "swim_coach_provider_payment_required", "недостаточно средств"),
        (503, "swim_coach_provider_failed", "Провайдер ИИ не смог обработать запрос"),
    ],
)
def test_provider_http_failure_has_safe_reason(setup, monkeypatch, provider_class, http_status, code, message):
    client, db, _ = setup
    empty = capture(db)
    response = httpx.Response(http_status, request=httpx.Request("POST", "https://provider.invalid"))

    def rejected(**kwargs):
        raise APIStatusError("PRIVATE_CANARY", response=response, body=None)

    settings = SimpleNamespace(
        DEEPSEEK_API_KEY=None,
        DEEPSEEK_MODEL="offline",
        DEEPSEEK_BASE_URL="https://provider.invalid",
        AI_RESPONSE_MAX_TOKENS=256,
        AI_TOOLS_TEMPERATURE=0,
    )
    provider = provider_class(settings=settings)
    provider.api_key = "offline-only"
    endpoint = SimpleNamespace(create=rejected)
    provider.client = SimpleNamespace(chat=SimpleNamespace(completions=endpoint), responses=endpoint)
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    reply = client.post("/api/coach/swim-import", json=request(empty))
    out = events(reply)
    update = next(event for event in out if event["type"] == "swim_import")
    assert (update["status"], update["code"], update["revision"]) == ("error", code, 0)
    assert any(message in event["content"] for event in out if event["type"] == "token")
    assert "PRIVATE_CANARY" not in reply.text
    assert drafts.get_draft(db, empty["import_id"])["revision"] == 0


def test_text_only_reply_explains_that_no_parse_started(setup, monkeypatch):
    client, db, _ = setup
    empty = capture(db)
    # Text resembling an SDK failure must not be interpreted as provider metadata.
    provider = Provider([{"text": "Ошибка HTTP 402 PRIVATE_CANARY", "tool_calls": []}])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    reply = client.post("/api/coach/swim-import", json=request(empty))
    out = events(reply)
    update = next(event for event in out if event["type"] == "swim_import")
    assert (update["status"], update["code"], update["revision"]) == ("unparsed", "swim_coach_no_change", 0)
    assert any("не запустил разбор" in event["content"] for event in out if event["type"] == "token")
    assert "PRIVATE_CANARY" not in reply.text


def test_provider_failure_after_parse_reports_committed_draft(setup, monkeypatch):
    client, db, _ = setup
    empty = capture(db)
    provider = Provider([
        call("parse_swim_import", {"content": content()}),
        {"text": "PRIVATE_CANARY", "tool_calls": [], "provider_error": "payment_required"},
    ])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    reply = client.post("/api/coach/swim-import", json=request(empty))
    out = events(reply)
    update = next(event for event in out if event["type"] == "swim_import")
    assert update["code"] == "swim_coach_provider_payment_required"
    assert update["revision"] == 1 and update["readback_status"] == "current"
    assert any(event["type"] == "tool_call" and event["status"] == "done" for event in out)
    assert any("Черновик уже обновился" in event["content"] for event in out if event["type"] == "token")
    assert "PRIVATE_CANARY" not in reply.text
    assert drafts.get_draft(db, empty["import_id"])["revision"] == 1


def test_http_parse_emits_one_whole_draft_and_no_false_saved_status(setup, monkeypatch):
    client, db, root = setup
    empty = capture(db)
    provider = Provider([call("parse_swim_import", {"content": content()})])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    result = client.post("/api/coach/swim-import", json=request(empty))
    out = events(result)
    updates = [e for e in out if e["type"] == "swim_import"]
    assert (
        len(updates) == 1
        and updates[0]["revision"] == 1
        and updates[0]["status"] == "draft"
    )
    assert "SAVED AND SENT" not in result.text and "PRIVATE_CANARY" not in result.text
    assert not any(e["type"] == "proposal" for e in out)
    assert out[-1]["type"] == "done" and out[-1]["revision"] == 1
    assert drafts.get_draft(db, empty["import_id"])["actor"] == "coach"
    assert library.list_programs(db) == []
    chat_id = out[0]["chat_id"]
    chat = json.loads((root / "chats" / f"{chat_id}.json").read_text())
    assert [m["role"] for m in chat["messages"]] == ["user", "assistant"]
    assert "PRIVATE_CANARY" not in chat["messages"][-1]["content"]


def test_no_provider_unsupported_marker_and_stale_turn_fail_before_call(
    setup, monkeypatch
):
    client, db, _ = setup
    empty = capture(db)
    monkeypatch.setattr(coach, "resolve_provider", lambda _: None)
    result = client.post("/api/coach/swim-import", json=request(empty))
    assert result.status_code == 503
    assert result.json()["detail"]["code"] == "swim_coach_provider_unavailable"
    assert drafts.get_draft(db, empty["import_id"]) == empty
    provider = Provider()
    provider.supports_native_tools = lambda: False
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    result = client.post("/api/coach/swim-import", json=request(empty))
    assert (
        result.status_code == 422
        and result.json()["detail"]["code"] == "swim_coach_native_required"
    )
    assert provider.calls == []
    parse(db, empty)

    def never_resolve(_):
        raise AssertionError("stale turn reached provider resolution")

    monkeypatch.setattr(coach, "resolve_provider", never_resolve)
    assert client.post("/api/coach/swim-import", json=request(empty)).status_code == 409


@pytest.mark.parametrize(
    "rounds,revision",
    [
        ([call("parse_swim_import", {})], 0),
        ([call("create_plan_constraint", {"source_text": "PRIVATE_CANARY"})], 0),
        ([RuntimeError("PRIVATE_CANARY secret provider response")], 0),
        (
            [
                call("parse_swim_import", {"content": content()}),
                RuntimeError("PRIVATE_CANARY"),
            ],
            1,
        ),
    ],
)
def test_failed_or_partial_turn_has_safe_readback_and_no_false_success(
    setup, monkeypatch, rounds, revision
):
    client, db, _ = setup
    empty = capture(db)
    provider = Provider(rounds)
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    result = client.post("/api/coach/swim-import", json=request(empty))
    out = events(result)
    update = next(e for e in out if e["type"] == "swim_import")
    assert update["status"] == "error" and update["revision"] == revision
    assert "PRIVATE_CANARY" not in result.text and "SAVED AND SENT" not in result.text
    assert drafts.get_draft(db, empty["import_id"])["revision"] == revision
    assert library.list_programs(db) == []


def test_clarification_and_validation_keep_source_available(setup, monkeypatch):
    client, db, _ = setup
    empty = capture(db)
    provider = Provider(
        [call("ask_swim_import_question", {"question": "Which side first?"})]
    )
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    result = client.post("/api/coach/swim-import", json=request(empty))
    assert "Which side first?" in result.text
    assert (
        next(e for e in events(result) if e["type"] == "swim_import")["status"]
        == "unparsed"
    )
    assert drafts.get_draft(db, empty["import_id"]) == empty
    for extra in (
        {"actor": "user"},
        {"source_text": "PRIVATE_CANARY"},
        {"expected_revision": True},
        {"chat_id": "../PRIVATE_CANARY"},
    ):
        bad = client.post("/api/coach/swim-import", json=request(empty, **extra))
        assert (
            bad.status_code == 422
            and "PRIVATE_CANARY" not in bad.text
            and '"input"' not in bad.text
        )


def test_populated_typescript_swim_turn_contract(setup, monkeypatch):
    from tests.contracts.conformance import validate
    from tests.smoke.test_contract_extractor import _run_extractor

    artifact = _run_extractor(
        Path(__file__).resolve().parents[2] / "web/lib/types.ts",
        ["SwimCoachTurnRequest", "SwimCoachEvent"],
    )
    client, db, _ = setup
    empty = capture(db)
    monkeypatch.setattr(
        coach,
        "resolve_provider",
        lambda _: Provider([call("parse_swim_import", {"content": content()})]),
    )
    payload = request(empty)
    assert SwimCoachTurnRequest.model_validate(payload).expected_revision == 0
    assert (
        validate(payload, artifact["types"]["SwimCoachTurnRequest"], artifact["types"])
        == []
    )
    for event in events(client.post("/api/coach/swim-import", json=payload)):
        assert (
            validate(event, artifact["types"]["SwimCoachEvent"], artifact["types"])
            == []
        )


def test_three_workouts_stay_one_program_and_chat_continues_same_draft(
    setup, monkeypatch
):
    from tests.smoke._swim_import_fixtures import exact_program_v2

    client, db, _ = setup
    raw = exact_program_v2()
    empty = capture(db, raw["source_text"])
    initial = {key: raw[key] for key in ("title", "source_spans", "workouts")}
    monkeypatch.setattr(
        coach,
        "resolve_provider",
        lambda _: Provider([call("parse_swim_import", {"content": initial})]),
    )
    first = events(client.post("/api/coach/swim-import", json=request(empty)))
    draft = drafts.get_draft(db, empty["import_id"])
    assert [w["distance_meters"] for w in draft["summary"]["workouts"]] == [
        2200,
        2000,
        1900,
    ]
    assert draft["summary"]["distance_meters"] == 6100
    assert len([e for e in first if e["type"] == "swim_import"]) == 1
    original = deepcopy(draft["document"])
    monkeypatch.setattr(
        coach,
        "resolve_provider",
        lambda _: Provider(
            [
                call(
                    "patch_swim_import",
                    {"operation": {"op": "set_title", "title": "User-reviewed title"}},
                )
            ]
        ),
    )
    second = events(
        client.post(
            "/api/coach/swim-import",
            json=request(
                draft, chat_id=first[0]["chat_id"], message="Change only title"
            ),
        )
    )
    assert second[0]["chat_id"] == first[0]["chat_id"]
    expected = deepcopy(original)
    expected["title"] = "User-reviewed title"
    assert drafts.get_draft(db, empty["import_id"])["document"] == expected
    assert library.list_programs(db) == []


def test_demo_context_never_resolves_real_source(tmp_path, monkeypatch):
    from api import deps
    from api.routers.swim_imports import router as imports_router
    from config.settings import Settings
    from tests.smoke._swim_import_fixtures import SOURCE

    monkeypatch.setattr(Settings, "DATABASE_PATH", str(tmp_path / "real.sqlite"))
    monkeypatch.setattr(Settings, "CHATS_DIR", str(tmp_path / "chats"))
    monkeypatch.setattr(deps, "DEMO_DB_PATH", str(tmp_path / "demo.sqlite"))
    deps._reset_db_cache()
    provider = Provider([call("parse_swim_import", {"content": content()})])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    app = FastAPI()
    app.include_router(imports_router)
    app.include_router(coach.router)
    try:
        with TestClient(app) as client:
            empty = client.post(
                "/api/swim-imports?demo=1",
                json={"source_text": SOURCE, "request_id": str(uuid4())},
            ).json()
            assert (
                client.post("/api/coach/swim-import", json=request(empty)).status_code
                == 404
            )
            assert provider.calls == []
            demo = events(
                client.post("/api/coach/swim-import?demo=1", json=request(empty))
            )
            assert demo[-1]["revision"] == 1
            assert client.get("/api/swim-imports").json() == {"items": []}
            assert (
                client.get(f"/api/swim-imports/{empty['import_id']}?demo=1").json()[
                    "revision"
                ]
                == 1
            )
    finally:
        deps._reset_db_cache()


def test_chat_failure_after_tool_write_keeps_truthful_draft_readback(
    setup, monkeypatch
):
    from models.chat_manager import ChatManager

    client, db, _ = setup
    empty = capture(db)
    provider = Provider([call("parse_swim_import", {"content": content()})])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    class FailingAssistantHistory(ChatManager):
        def add_message(self, chat_id, role, content):
            if role == "assistant":
                raise OSError("PRIVATE_CANARY storage diagnostic")
            return super().add_message(chat_id, role, content)

    monkeypatch.setattr(coach, "_chat_manager", FailingAssistantHistory)
    result = client.post("/api/coach/swim-import", json=request(empty))
    update = next(e for e in events(result) if e["type"] == "swim_import")
    assert update["status"] == "error" and update["revision"] == 1
    assert update["code"] == "swim_coach_history_unavailable"
    assert drafts.get_draft(db, empty["import_id"])["revision"] == 1
    assert "PRIVATE_CANARY" not in result.text and library.list_programs(db) == []


def test_missing_chat_corrupt_source_and_unavailable_provider_stop_before_call(
    setup, monkeypatch
):
    client, db, _ = setup
    empty = capture(db)
    provider = Provider()
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    assert (
        client.post(
            "/api/coach/swim-import", json=request(empty, chat_id="missing-chat")
        ).status_code
        == 404
    )
    assert provider.calls == []
    provider.is_available = lambda: False
    assert client.post("/api/coach/swim-import", json=request(empty)).status_code == 503
    assert provider.calls == []
    with db._connect() as conn:
        conn.execute("UPDATE swim_import_sources SET source_text='PRIVATE_CANARY'")
    response = client.post("/api/coach/swim-import", json=request(empty))
    assert response.status_code == 503 and "PRIVATE_CANARY" not in response.text
    assert provider.calls == []


@pytest.mark.parametrize("channel", ["question", "unresolved"])
def test_unverified_saved_claim_cannot_enter_structured_questions(
    setup, monkeypatch, channel
):
    client, db, root = setup
    empty = capture(db)
    claim = "Программа сохранена в библиотеку и отправлена на часы. Хотите продолжить?"
    if channel == "question":
        round1 = call("ask_swim_import_question", {"question": claim})
    else:
        raw = content()
        raw["workouts"][0]["steps"] = [
            {
                "kind": "unresolved",
                "id": "unknown",
                "instructions": "Original ambiguity",
                "question": claim,
            }
        ]
        round1 = call("parse_swim_import", {"content": raw})
    monkeypatch.setattr(coach, "resolve_provider", lambda _: Provider([round1]))
    response = client.post("/api/coach/swim-import", json=request(empty))
    out = events(response)
    assert claim not in response.text
    assert next(e for e in out if e["type"] == "swim_import")["status"] == "error"
    chat = json.loads((root / "chats" / f"{out[0]['chat_id']}.json").read_text())
    assert claim not in chat["messages"][-1]["content"]
    assert drafts.get_draft(db, empty["import_id"])["revision"] == 0
    assert library.list_programs(db) == []


def test_failed_final_readback_preserves_last_confirmed_revision(setup, monkeypatch):
    client, db, _ = setup
    empty = capture(db)
    real_get = drafts.get_draft

    def final_read_failure(*args, **kwargs):
        raise drafts.SwimImportError("storage_unavailable", 503)

    class PartialProvider(Provider):
        def generate_with_tools(self, messages, tools, system_prompt=""):
            if self.calls:
                monkeypatch.setattr(drafts, "get_draft", final_read_failure)
            return super().generate_with_tools(messages, tools, system_prompt)

    provider = PartialProvider([call("parse_swim_import", {"content": content()})])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    out = events(client.post("/api/coach/swim-import", json=request(empty)))
    actual = real_get(db, empty["import_id"])
    assert actual["revision"] == 1
    for event in out:
        if event["type"] in ("swim_import", "done"):
            assert event["revision"] == 1
            assert event["readback_status"] == "unavailable"


def test_old_draft_question_claim_is_filtered_from_narrative(setup, monkeypatch):
    client, db, _ = setup
    empty = capture(db)
    raw = content()
    claim = "Workout saved and sent. Continue?"
    raw["workouts"][0]["steps"] = [
        {
            "kind": "unresolved",
            "id": "unknown",
            "instructions": "Source ambiguity",
            "question": claim,
        }
    ]
    existing = parse(db, empty, **raw)
    monkeypatch.setattr(coach, "resolve_provider", lambda _: Provider())
    response = client.post("/api/coach/swim-import", json=request(existing))
    out = events(response)
    assert claim not in response.text
    update = next(e for e in out if e["type"] == "swim_import")
    assert (
        update["status"] == "error" and update["code"] == "swim_coach_unverified_claim"
    )
    assert drafts.get_draft(db, empty["import_id"]) == existing


@pytest.mark.parametrize("provider_class", [DeepSeekProvider, DeepSeekResponsesProvider])
@pytest.mark.parametrize("clarify", [False, True])
def test_parse_button_requires_a_deepseek_tool(setup, monkeypatch, provider_class, clarify):
    client, db, _ = setup
    empty = capture(db)
    settings = SimpleNamespace(
        DEEPSEEK_API_KEY=None, DEEPSEEK_MODEL="offline", DEEPSEEK_BASE_URL="https://provider.invalid",
        AI_RESPONSE_MAX_TOKENS=1800, AI_TOOLS_TEMPERATURE=0, AI_DEEPSEEK_THINKING=True,
    )
    provider = provider_class(settings=settings)
    provider.api_key = "offline-only"
    outbound = []
    name, arguments = (
        ("ask_swim_import_question", {"question": "Длина бассейна 25 м?"})
        if clarify else ("parse_swim_import", {"content": content()})
    )

    def create(**kwargs):
        outbound.append(kwargs)
        tool = kwargs.get("tool_choice") == "required"
        if provider_class is DeepSeekResponsesProvider:
            items = [SimpleNamespace(type="function_call", call_id="call1",
                                     name=name, arguments=json.dumps(arguments))] if tool else []
            return SimpleNamespace(output=items, output_text="Plain conversation" if not tool else "")
        calls = [SimpleNamespace(id="call1", function=SimpleNamespace(
            name=name, arguments=json.dumps(arguments),
        ))] if tool else []
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content="" if tool else "Plain conversation", tool_calls=calls),
        )])

    endpoint = SimpleNamespace(create=create)
    provider.client = SimpleNamespace(chat=SimpleNamespace(completions=endpoint), responses=endpoint)
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    out = events(client.post("/api/coach/swim-import", json=request(empty, intent="parse")))
    update = next(event for event in out if event["type"] == "swim_import")
    assert (update["status"], update["code"], update["revision"]) == (
        ("unparsed", None, 0) if clarify else ("draft", None, 1)
    )
    (chosen,) = outbound
    assert chosen["tool_choice"] == "required"
    assert {item.get("function", item)["name"] for item in chosen["tools"]} == {
        "parse_swim_import", "ask_swim_import_question",
    }
    if provider_class is DeepSeekResponsesProvider:
        assert chosen["reasoning"] == {"effort": "none"}
    else:
        assert chosen["extra_body"] == {"thinking": {"type": "disabled"}}
    assert drafts.get_draft(db, empty["import_id"])["revision"] == (0 if clarify else 1)


def test_parse_button_refuses_an_unoffered_tool(setup, monkeypatch):
    client, db, _ = setup
    empty = capture(db)

    class OffContractProvider(Provider):
        supports_required_tool_choice = True

        def generate_with_tools(self, messages, tools, system_prompt="", *, require_tool=False):
            assert require_tool
            return {**call("get_swim_import", {}), "tool_calls": [
                *call("parse_swim_import", {"content": content()})["tool_calls"],
                *call("get_swim_import", {})["tool_calls"],
            ]}

    monkeypatch.setattr(coach, "resolve_provider", lambda _: OffContractProvider())
    out = events(client.post("/api/coach/swim-import", json=request(empty, intent="parse")))
    update = next(event for event in out if event["type"] == "swim_import")
    assert (update["status"], update["revision"]) == ("error", 0)
    assert not any(event["type"] == "tool_call" for event in out)


def test_invalid_deepseek_parse_logs_only_schema_details(setup, monkeypatch, caplog):
    client, db, _ = setup
    empty = capture(db, text="PRIVATE_SOURCE_CANARY")
    raw = content()
    raw["workouts"][0]["steps"] = [
        {
            "kind": "rest",
            "id": "pause",
            "mode": "open",
            "seconds": {"minimum": 15, "maximum": 15},
            "instructions": "PRIVATE_ARGUMENT_CANARY",
        }
    ]
    arguments = {"content": raw, "PRIVATE_FIELD_CANARY": True}
    provider = DeepSeekProvider(
        settings=SimpleNamespace(
            DEEPSEEK_API_KEY=None,
            DEEPSEEK_MODEL="offline",
            DEEPSEEK_BASE_URL="https://provider.invalid",
            AI_RESPONSE_MAX_TOKENS=1800,
            AI_TOOLS_TEMPERATURE=0,
        )
    )
    provider.api_key = "offline-only"
    outbound = []

    def create(**kwargs):
        outbound.append(kwargs)
        function = SimpleNamespace(
            name="parse_swim_import", arguments=json.dumps(arguments)
        )
        message = SimpleNamespace(
            content="", tool_calls=[SimpleNamespace(id="call1", function=function)]
        )
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
    )
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    command = request(empty, intent="parse")
    response = client.post("/api/coach/swim-import", json=command)
    out = events(response)
    update = next(event for event in out if event["type"] == "swim_import")
    assert update["status"] == "error"
    # Issue #890: valid JSON rejected by the schema is its own safe category.
    assert update["code"] == "swim_coach_parse_schema_error"
    assert update["revision"] == 0 and update["readback_status"] == "current"
    assert len(outbound) == 1
    assert outbound[0]["tool_choice"] == "required"
    assert drafts.get_draft(db, empty["import_id"]) == empty
    assert "parse_swim_import" in caplog.text
    assert command["request_id"] in caplog.text
    assert "content.workouts.0.steps.0.rest" in caplog.text
    assert "value_error" in caplog.text
    assert "open rest has no prescribed seconds" in caplog.text
    assert "extra_forbidden" in caplog.text
    assert "PRIVATE_" not in caplog.text
    assert "PRIVATE_" not in response.text


def test_parse_button_does_not_start_provider_for_an_existing_structure(setup, monkeypatch):
    client, db, _ = setup
    drafted = parse(db, capture(db))

    def forbid(_):
        pytest.fail("provider must not be loaded for a previously parsed draft")

    monkeypatch.setattr(coach, "resolve_provider", forbid)
    response = client.post("/api/coach/swim-import", json=request(drafted, intent="parse"))
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "swim_coach_already_parsed"
    assert drafts.get_draft(db, drafted["import_id"])["revision"] == drafted["revision"]


@pytest.mark.parametrize(
    "environment, pool_length, extra_argument",
    [("pool", None, False), ("open_water", 25, False), ("pool", None, True)],
)
def test_parse_button_clarifies_inconsistent_workout_context(
    setup, monkeypatch, environment, pool_length, extra_argument,
):
    client, db, _ = setup
    empty = capture(db)
    raw = content()
    raw["workouts"][0].update(environment=environment, pool_length_meters=pool_length)
    arguments = {"content": raw}
    if extra_argument:
        arguments["unexpected_argument"] = True

    class RequiredToolProvider(Provider):
        supports_required_tool_choice = True

        def generate_with_tools(self, messages, tools, system_prompt="", *, require_tool=False):
            assert require_tool
            return super().generate_with_tools(messages, tools, system_prompt)

    provider = RequiredToolProvider([call("parse_swim_import", arguments)])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    response = client.post("/api/coach/swim-import", json=request(empty, intent="parse"))
    out = events(response)
    update = next(event for event in out if event["type"] == "swim_import")
    parse_event = next(event for event in out if event["type"] == "tool_call")
    answer = next(event["content"] for event in out if event["type"] == "token")
    assert parse_event["status"] == "error"
    assert update["revision"] == 0 and update["readback_status"] == "current"
    assert drafts.get_draft(db, empty["import_id"]) == empty
    assert len(provider.calls) == 1
    if extra_argument:
        assert (update["status"], update["code"]) == ("error", "swim_coach_parse_schema_error")
        assert "длину дорожки" not in answer
    else:
        assert (update["status"], update["code"]) == ("unparsed", None)
        assert "открытая вода" in answer
        assert "длину дорожки" in answer
        assert "Запрос Коучу" in answer
    assert "pool_length_meters" in provider.calls[0][2]

    if environment == "pool" and not extra_argument:
        raw["workouts"][0]["pool_length_meters"] = 25
        clarified = Provider([call("parse_swim_import", {"content": raw})])
        monkeypatch.setattr(coach, "resolve_provider", lambda _: clarified)
        chat_id = next(event["chat_id"] for event in out if event["type"] == "done")
        reply = request(empty, chat_id=chat_id, message="Бассейн, дорожка 25 метров.")
        follow_up = events(client.post("/api/coach/swim-import", json=reply))
        result = next(event for event in follow_up if event["type"] == "swim_import")
        assert result["status"] == "draft" and result["revision"] == 1
        assert clarified.calls[0][0][-2]["content"] == answer
        current = drafts.get_draft(db, empty["import_id"])
        assert current["document"]["workouts"][0]["pool_length_meters"] == 25


def test_swim_import_requests_cue_scope_and_retries_the_same_draft(setup, monkeypatch):
    from tests.smoke._swim_import_fixtures import CUE_SOURCE, EFFORT_CUE, PACE_CUE, coach_cue_content

    client, db, _ = setup
    empty = capture(db, CUE_SOURCE)
    ambiguous = coach_cue_content()
    first, second, _rest = ambiguous["workouts"][0]["steps"][0]["steps"]
    first["source_spans"] = second["source_spans"]
    provider = Provider([call("parse_swim_import", {"content": ambiguous})])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    rejected = events(client.post("/api/coach/swim-import", json=request(empty, intent="parse")))
    status = next(event for event in rejected if event["type"] == "swim_import")
    assert status["status"] == "unparsed" and status["code"] is None and status["revision"] == 0
    assert "К какой серии или отрезку относится указание" in str(rejected)
    assert PACE_CUE not in str(rejected)
    assert drafts.get_draft(db, empty["import_id"]) == empty
    assert library.list_programs(db) == []

    provider.rounds.append(call("parse_swim_import", {"content": coach_cue_content()}))
    clarified = events(client.post("/api/coach/swim-import", json=request(
        empty, chat_id=rejected[0]["chat_id"], message="Темп относится ко второму отрезку",
    )))
    assert clarified[-1]["revision"] == 1
    draft = drafts.get_draft(db, empty["import_id"])
    series = draft["document"]["workouts"][0]["steps"][0]
    assert series["instructions"].rstrip(".") == EFFORT_CUE
    assert series["steps"][1]["instructions"] == PACE_CUE
    assert series["steps"][0]["instructions"] == ""


# ---------------------------------------------------------------------------
# Truncated parse recovery (issue #890)
# ---------------------------------------------------------------------------


def _assert_three_workout_week(document):
    assert [w["id"] for w in document["workouts"]] == ["week-1", "week-2", "week-3"]
    series = document["workouts"][0]["steps"][0]
    assert series["kind"] == "group"
    assert series["repeat"] == {"kind": "count", "count": {"minimum": 4, "maximum": 4}}
    assert series["steps"][1]["seconds"] == {"minimum": 20, "maximum": 20}
    breaths_rest = document["workouts"][1]["steps"][1]
    assert breaths_rest["mode"] == "open"
    assert breaths_rest["breaths"] == {"minimum": 3, "maximum": 4}
    assert document["workouts"][2]["environment"] == "open_water"


def test_dialogue_recovers_week_after_truncated_parse_arguments(setup, monkeypatch):
    client, db, _ = setup
    empty = capture(db)
    week = three_workout_content()
    missing_context = deepcopy(week)
    missing_context["workouts"][0]["pool_length_meters"] = None
    provider = Provider([call("parse_swim_import", {"content": missing_context})])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    initial = events(client.post("/api/coach/swim-import", json=request(empty, intent="parse")))
    assert len(provider.calls) == 1
    assert "длину дорожки" in str(initial)
    assert drafts.get_draft(db, empty["import_id"]) == empty

    provider.calls.clear()
    provider.rounds.extend([broken_call(), call("parse_swim_import", {"content": week})])
    answer = "Бассейн, дорожка 25 метров."
    reply = client.post(
        "/api/coach/swim-import",
        json=request(empty, chat_id=initial[0]["chat_id"], message=answer),
    )
    out = events(reply)
    update = next(e for e in out if e["type"] == "swim_import")

    assert (update["status"], update["code"], update["revision"]) == ("draft", None, 1)
    assert len(provider.calls) == 2
    assert answer in [m["content"] for m in provider.calls[-1][0]]
    assert [e["status"] for e in out if e["type"] == "tool_call"] == ["error", "done"]
    current = drafts.get_draft(db, empty["import_id"])
    assert current["revision"] == 1
    _assert_three_workout_week(current["document"])
    assert library.list_programs(db) == []


@pytest.mark.parametrize(
    "first_calls, finish_reason",
    [
        (["broken"], "length"),
        (["partial"], "length"),
        (["partial"], "max_tokens"),
        (["partial", "broken"], "length"),
        (["partial", "broken"], "tool_calls"),
        ([], "length"),
    ],
)
def test_parse_button_recovers_from_truncated_deepseek_sdk_arguments(
    setup, monkeypatch, first_calls, finish_reason
):
    from config.settings import Settings

    monkeypatch.setattr(Settings, "SWIM_COACH_RESPONSE_MAX_TOKENS", 4096, raising=False)
    client, db, _ = setup
    empty = capture(db)
    provider = DeepSeekProvider(
        settings=SimpleNamespace(
            DEEPSEEK_API_KEY=None,
            DEEPSEEK_MODEL="offline",
            DEEPSEEK_BASE_URL="https://provider.invalid",
            AI_RESPONSE_MAX_TOKENS=1800,
            AI_TOOLS_TEMPERATURE=0,
            AI_DEEPSEEK_THINKING=True,
        )
    )
    provider.api_key = "offline-only"
    outbound = []
    week = three_workout_content()
    wire = {
        "complete": json.dumps({"content": week}),
        "partial": json.dumps({"content": {**week, "workouts": week["workouts"][:1]}}),
        "broken": '{"content":{"workouts":[',
    }

    def create(**kwargs):
        outbound.append(kwargs)
        assert drafts.get_draft(db, empty["import_id"]) == empty
        first = len(outbound) == 1
        finish = finish_reason if first else "tool_calls"
        message = SimpleNamespace(
            content="",
            tool_calls=[
                SimpleNamespace(
                    id=f"call{i}",
                    function=SimpleNamespace(name="parse_swim_import", arguments=wire[key]),
                )
                for i, key in enumerate(first_calls if first else ["complete"])
            ],
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason=finish)]
        )

    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
    )
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    reply = client.post(
        "/api/coach/swim-import", json=request(empty, intent="parse")
    )
    out = events(reply)
    update = next(e for e in out if e["type"] == "swim_import")

    assert (update["status"], update["code"], update["revision"]) == ("draft", None, 1)
    assert len(outbound) == 2
    assert [kwargs["max_tokens"] for kwargs in outbound] == [4096, 4096]
    assert all(kwargs["tool_choice"] == "required" for kwargs in outbound)
    assert '{"content":{"workouts":[' not in reply.text
    current = drafts.get_draft(db, empty["import_id"])
    assert current["revision"] == 1
    _assert_three_workout_week(current["document"])


@pytest.mark.parametrize(
    "finish_reason, code, claims_limit",
    [
        ("length", "swim_coach_parse_truncated", True),
        ("tool_calls", "swim_coach_parse_invalid_json", False),
        # Codex review round 1: a bare Responses `incomplete` without an
        # explicit max-output-tokens reason is not confirmed exhaustion.
        ("incomplete", "swim_coach_parse_invalid_json", False),
    ],
)
def test_unrecovered_broken_parse_reports_specific_safe_reason(
    setup, monkeypatch, finish_reason, code, claims_limit
):
    client, db, _ = setup
    empty = capture(db)
    provider = Provider(
        [
            broken_call(finish_reason),
            broken_call(finish_reason),
            call("parse_swim_import", {"content": three_workout_content()}),
        ]
    )
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    reply = client.post("/api/coach/swim-import", json=request(empty))
    out = events(reply)
    update = next(e for e in out if e["type"] == "swim_import")
    answer = next(e["content"] for e in out if e["type"] == "token")

    assert (update["status"], update["code"], update["revision"]) == ("error", code, 0)
    assert ("лимит длины ответа" in answer) is claims_limit
    assert "Исходник сохранён" in answer
    assert "в диалоге" in answer
    assert len(provider.calls) == 2
    assert drafts.get_draft(db, empty["import_id"]) == empty


def test_empty_parse_arguments_are_reported_without_a_retry(setup, monkeypatch):
    client, db, _ = setup
    empty = capture(db)
    provider = Provider([call("parse_swim_import", {})])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    reply = client.post(
        "/api/coach/swim-import", json=request(empty, intent="parse")
    )
    out = events(reply)
    update = next(e for e in out if e["type"] == "swim_import")
    answer = next(e["content"] for e in out if e["type"] == "token")

    assert update["code"] == "swim_coach_parse_empty_arguments"
    assert update["revision"] == 0
    assert "не вернул структуру программы" in answer
    assert "Исходник сохранён" in answer
    assert "Разобрать с Коучем" in answer
    assert len(provider.calls) == 1
    assert drafts.get_draft(db, empty["import_id"]) == empty


@pytest.mark.parametrize("second", [
    call("patch_swim_import", {"operation": {"op": "bogus_operation"}}),
    broken_call(name="patch_swim_import"),
])
def test_failed_second_write_keeps_generic_code_after_a_mutation(setup, monkeypatch, second):
    """After a successful parse in the same turn, the truthful text is the
    generic failure plus the already-updated suffix — not "unchanged"."""
    client, db, _ = setup
    empty = capture(db)
    provider = Provider(
        [
            call("parse_swim_import", {"content": content()}),
            second,
        ]
    )
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    reply = client.post("/api/coach/swim-import", json=request(empty))
    out = events(reply)
    update = next(e for e in out if e["type"] == "swim_import")
    answer = next(e["content"] for e in out if e["type"] == "token")

    assert update["code"] == "swim_coach_tool_failed"
    assert len(provider.calls) == 2
    assert update["revision"] == 1
    assert "Черновик уже обновился" in answer
    assert "черновик не изменён" not in answer
    assert drafts.get_draft(db, empty["import_id"])["revision"] == 1


def test_dialogue_recovers_broken_patch_on_an_existing_draft(setup, monkeypatch):
    """Codex review round 1: recovery on a parsed draft must offer patch,
    not force a re-parse that the store rejects as already parsed."""
    client, db, _ = setup
    drafted = parse(db, capture(db))
    assert drafted["revision"] == 1 and drafted["document"] is not None

    class RequiredProvider(Provider):
        supports_required_tool_choice = True

        def __init__(self, rounds=()):
            super().__init__(rounds)
            self.required_flags = []

        def generate_with_tools(self, messages, tools, system_prompt="", *, require_tool=False):
            self.required_flags.append(require_tool)
            return super().generate_with_tools(messages, tools, system_prompt)

    provider = RequiredProvider(
        [
            broken_call(name="patch_swim_import"),
            call(
                "patch_swim_import",
                {
                    "operation": {
                        "op": "set_title",
                        "title": "Recovered title",
                        "workout_id": "one",
                    }
                },
            ),
        ]
    )
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    reply = client.post(
        "/api/coach/swim-import",
        json=request(drafted, message="Переименуй первую тренировку"),
    )
    out = events(reply)
    update = next(e for e in out if e["type"] == "swim_import")

    assert (update["status"], update["code"], update["revision"]) == ("draft", None, 2)
    assert provider.required_flags == [False, True]
    current = drafts.get_draft(db, drafted["import_id"])
    assert current["revision"] == 2
    assert current["document"]["workouts"][0]["title"] == "Recovered title"


def test_recovery_is_skipped_when_the_revision_moved_externally(setup, monkeypatch):
    client, db, _ = setup
    empty = capture(db)

    class BumpingProvider(Provider):
        def generate_with_tools(self, messages, tools, system_prompt=""):
            result = super().generate_with_tools(messages, tools, system_prompt)
            if len(self.calls) == 1:
                parse(db, empty)
            return result

    provider = BumpingProvider([broken_call(), {"text": "", "tool_calls": []}])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)

    reply = client.post("/api/coach/swim-import", json=request(empty))
    out = events(reply)
    update = next(e for e in out if e["type"] == "swim_import")

    assert len(provider.calls) == 1
    assert update["code"] == "swim_import_stale"
    assert update["revision"] == 1
    assert drafts.get_draft(db, empty["import_id"])["revision"] == 1


@pytest.mark.parametrize("first", [broken_call(), {"finish_reason": "length", "tool_calls": []}])
def test_length_without_tool_calls_on_retry_keeps_source_and_specific_code(
    setup, monkeypatch, first,
):
    client, db, _ = setup
    empty = capture(db)
    provider = Provider([first, {"finish_reason": "length", "tool_calls": []}])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    out = events(client.post("/api/coach/swim-import", json=request(empty, intent="parse")))
    update = next(e for e in out if e["type"] == "swim_import")

    assert (update["status"], update["code"], update["revision"]) == (
        "error", "swim_coach_parse_truncated", 0,
    )
    assert "Разобрать с Коучем" in str(out)
    assert len(provider.calls) == 2
    assert len([e for e in out if e["type"] == "tool_call"]) == len(first["tool_calls"])
    assert drafts.get_draft(db, empty["import_id"]) == empty


@pytest.mark.parametrize("broken", [False, True])
def test_dialogue_read_consumes_one_of_two_rounds(setup, monkeypatch, broken):
    client, db, _ = setup
    empty = capture(db)
    complete = call("parse_swim_import", {"content": three_workout_content()})
    provider = Provider([call("get_swim_import", {}), broken_call() if broken else complete, complete])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    out = events(client.post("/api/coach/swim-import", json=request(empty)))
    update = next(e for e in out if e["type"] == "swim_import")

    assert len(provider.calls) == 2
    assert provider.calls[1][0][-1]["role"] == "tool"
    if broken:
        assert update["code"] == "swim_coach_parse_truncated"
        assert drafts.get_draft(db, empty["import_id"]) == empty
    else:
        assert (update["status"], update["code"], update["revision"]) == ("draft", None, 1)
        _assert_three_workout_week(drafts.get_draft(db, empty["import_id"])["document"])


@pytest.mark.parametrize("second", ["other_workouts", "invalid_schema", "duplicate"])
def test_swim_batch_requires_one_distinct_mutation_before_any_write(setup, monkeypatch, second):
    client, db, _ = setup
    empty = capture(db)
    week = three_workout_content()
    first = {**week, "workouts": week["workouts"][:1]}
    other = {
        "other_workouts": {**week, "workouts": week["workouts"][1:]},
        "invalid_schema": {"workouts": []},
        "duplicate": deepcopy(first),
    }[second]
    batch = [
        {"id": str(i), "name": "parse_swim_import", "arguments": {"content": payload}}
        for i, payload in enumerate([first, other])
    ]
    provider = Provider([{"finish_reason": "tool_calls", "tool_calls": batch}])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    out = events(client.post("/api/coach/swim-import", json=request(empty, intent="parse")))
    update = next(e for e in out if e["type"] == "swim_import")
    current = drafts.get_draft(db, empty["import_id"])

    if second == "duplicate":
        assert (update["status"], update["code"], update["revision"]) == ("draft", None, 1)
        assert current["revision"] == 1
        assert [e["status"] for e in out if e["type"] == "tool_call"] == ["done", "done"]
    else:
        assert current == empty
        assert (update["status"], update["code"]) == ("error", "swim_coach_parse_schema_error")
        assert [e["status"] for e in out if e["type"] == "tool_call"] == ["error", "error"]
        assert len(provider.calls) == 1


@pytest.mark.parametrize("answer, first_distance", [
    ("100 м купание один раз после всех четырёх кругов", 2300),
    ("После всех 4 кругов", 2300),
    ("В каждом круге", 2600),
])
def test_series_week_clarifies_before_write_and_restores_nested_series(
    setup, monkeypatch, answer, first_distance,
):
    from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week
    from tests.smoke.test_swim_import_store import prepare

    client, db, _ = setup
    empty = capture(db, SERIES_WEEK)
    wrong = call("parse_swim_import", {"content": flat_series_week()})
    provider = Provider([wrong, wrong])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    url = "/api/coach/swim-import"
    initial = events(client.post(url, json=request(empty, intent="parse")))
    status = next(e for e in initial if e["type"] == "swim_import")
    assert (status["status"], status["code"], status["revision"]) == ("unparsed", None, 0)
    assert "100 м" in str(initial) and "в каждом круге" in str(initial)
    assert "после всех кругов" in str(initial)
    assert "подтвердите сохранение" not in str(initial)
    assert drafts.get_draft(db, empty["import_id"]) == empty
    assert len(provider.calls) == 1

    reply = events(client.post(url, json=request(empty, chat_id=initial[0]["chat_id"], message=answer)))
    updated = next(e for e in reply if e["type"] == "swim_import")
    assert (updated["status"], updated["code"], updated["revision"]) == ("draft", None, 1)
    draft = drafts.get_draft(db, empty["import_id"])
    assert draft["revision"] == 1 and draft["source_text"] == SERIES_WEEK
    assert not draft["acknowledgements"]
    summary = draft["summary"]
    assert summary["source_gaps"] == []
    assert [w["distance_meters"] for w in summary["workouts"]] == [first_distance, 2100, 2400]
    assert summary["distance_meters"] == first_distance + 4500
    assert prepare(db, draft)["document"] == draft["document"]
    assert library.list_programs(db) == []

    def fragments(node):
        return [SERIES_WEEK[s["start"]:s["end"]] for s in node["source_spans"]]

    assert fragments(draft["document"]) == ["## Неделя 86"]
    one, two, three = draft["document"]["workouts"]
    assert [fragments(w) for w in [one, two, three]] == [["### ДЗ 1"], ["### ДЗ 2"], ["### ДЗ 3"]]
    rounds = one["steps"][3]
    assert len(rounds["steps"]) == (2 if first_distance == 2300 else 3)
    nested = rounds["steps"][0]
    assert nested["repeat"]["count"] == {"minimum": 3, "maximum": 3}
    assert nested["steps"][0]["id"] == "n4"
    assert nested["steps"][0]["equipment"] == ["fins"]
    assert fragments(nested) == ["- 3х50м в ластах"]
    breath, approx, fixed = two["steps"][2], three["steps"][1], three["steps"][2]
    assert breath["steps"][0]["equipment"] == ["pull_buoy"]
    for group, mode, amount, unit in [
        (breath, "open", 3, "breaths"), (approx, "approximate", 60, "seconds"),
        (fixed, "fixed", 140, "seconds"),
    ]:
        swim, pause = group["steps"]
        assert swim["kind"] == "swim" and pause["kind"] == "rest" and pause["mode"] == mode
        assert pause[unit] == {"minimum": amount, "maximum": amount}
    assert breath["steps"][1]["seconds"] is None
    assert "держать траекторию" in fixed["steps"][0]["instructions"]
    assert "Нечётные 150м" in fixed["instructions"]
    assert "Чётные 125м + 75м" in fixed["instructions"]
    assert "В конце вытянуться." in breath["instructions"]
    assert breath["instructions"].count("в ровном темпе") == 1
    assert "в ровном темпе" not in breath["steps"][0]["instructions"]


@pytest.mark.parametrize("damage", ["missing", "same_distance_other_workout", "ambiguous_answer"])
def test_series_week_refuses_to_hide_missing_lines_or_guess_scope(setup, monkeypatch, damage):
    from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week

    client, db, _ = setup
    empty = capture(db, SERIES_WEEK)
    raw = flat_series_week()
    one, two, three = raw["workouts"]
    answer = "Один раз после всех кругов"
    if damage == "missing":
        del two["steps"][2]
    elif damage == "same_distance_other_workout":
        one["steps"].insert(0, two["steps"].pop(0))
    else:
        answer = "Не знаю, в каждом круге или после всех кругов?"
    attempt = call("parse_swim_import", {"content": raw})
    provider = Provider([attempt, attempt])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    out = events(client.post("/api/coach/swim-import", json=request(empty, message=answer)))
    assert drafts.get_draft(db, empty["import_id"]) == empty
    assert "подтвердите сохранение" not in str(out)
    assert len(provider.calls) == (1 if damage == "ambiguous_answer" else 2)


def test_series_week_does_not_infer_scope_from_unbound_chat_history(setup, monkeypatch):
    from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week

    client, db, _ = setup
    empty = capture(db, SERIES_WEEK)
    valid = flat_series_week()
    no_pool = deepcopy(valid)
    no_pool["workouts"][0]["pool_length_meters"] = None
    provider = Provider([
        call("parse_swim_import", {"content": data}) for data in [valid, no_pool, valid]
    ])
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    url = "/api/coach/swim-import"
    initial = events(client.post(url, json=request(empty, intent="parse")))
    chat = initial[0]["chat_id"]
    clarify = request(empty, chat_id=chat, message="После всех кругов")
    assert "длину дорожки" in client.post(url, json=clarify).text
    assert drafts.get_draft(db, empty["import_id"]) == empty
    other = capture(db, SERIES_WEEK)
    confirm = request(other, chat_id=chat, message="Бассейн, 25 м")
    again = events(client.post(url, json=confirm))
    assert "после всех кругов" in str(again)
    assert drafts.get_draft(db, other["import_id"]) == other


_SCOPE = "В ДЗ 1, блок «4 круга», строка «100 м купание» — плыть в каждом круге или один раз после всех кругов?"
_REST = "Сколько выдохов между сотнями в ДЗ 2?"


def _series_dialog(setup, monkeypatch, source=None, raw=None):
    from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week

    client, db, _ = setup
    draft = capture(db, source or SERIES_WEEK)
    parse_call = call("parse_swim_import", {"content": raw or flat_series_week()})
    provider = Provider()
    monkeypatch.setattr(coach, "resolve_provider", lambda _: provider)
    chat = None

    def turn(message, *responses, fresh=False, target=draft):
        nonlocal chat
        provider.rounds = list(responses or [parse_call])
        body = request(target, message=message, chat_id=None if fresh else chat)
        previous = len(provider.calls)
        out = events(client.post("/api/coach/swim-import", json=body))
        assert len(provider.calls) - previous <= 2
        chat = out[0]["chat_id"]
        return next(e["content"] for e in out if e["type"] == "token")

    return draft, turn, provider, parse_call


def test_archive_restore_invalidates_scope_even_in_same_chat(setup, monkeypatch):
    _, db, _ = setup
    draft, turn, _, _ = _series_dialog(setup, monkeypatch)
    assert "после всех кругов" in turn("Разобрать")
    assert _REST in turn("После всех кругов", call("ask_swim_import_question", {"question": _REST}))
    for revision, action in enumerate(("archive", "restore")):
        drafts.transition(db, draft["import_id"], drafts.SwimImportLifecycleRequest(
            request_id=uuid4(), expected_revision=revision, action=action,
        ))
    restored = drafts.get_draft(db, draft["import_id"])
    assert restored["revision"] == 2 and restored["source_text"] == draft["source_text"]
    assert "после всех кругов" in turn("Три выдоха в воду.", target=restored)
    assert drafts.get_draft(db, draft["import_id"]) == restored


@pytest.mark.parametrize("answer, distance", [
    ("Один раз после всех кругов.", 6800),
    ("В каждом круге.", 7100),
])
def test_series_scope_survives_intervening_question(setup, monkeypatch, answer, distance):
    _, db, _ = setup
    draft, turn, provider, _ = _series_dialog(setup, monkeypatch)
    assert "после всех кругов" in turn("Разобрать")
    assert _REST in turn(answer, call("ask_swim_import_question", {"question": _REST}))
    assert drafts.get_draft(db, draft["import_id"]) == draft
    turn("Три выдоха в воду.")
    saved = drafts.get_draft(db, draft["import_id"])
    assert saved["revision"] == 1 and saved["source_text"] == draft["source_text"]
    assert saved["summary"]["distance_meters"] == distance
    assert not library.list_programs(db)
    assert "swim_rounds" not in str(provider.calls)


@pytest.mark.parametrize("tool", ["ask_swim_import_question", "parse_swim_import"])
def test_series_duplicate_question_retries_once_then_exits(setup, monkeypatch, tool):
    _, db, _ = setup
    draft, turn, provider, parse_call = _series_dialog(setup, monkeypatch)
    assert "после всех кругов" in turn("Разобрать")
    duplicate = call(tool, {"question": "Уточните, пожалуйста. " + _SCOPE})
    reply = turn("После всех кругов.", duplicate, duplicate, parse_call)
    assert _SCOPE not in reply and "вручную" in reply and len(provider.calls) == 3
    assert drafts.get_draft(db, draft["import_id"]) == draft
    turn("Продолжить", duplicate, parse_call)
    assert len(provider.calls) == 5
    assert drafts.get_draft(db, draft["import_id"])["summary"]["distance_meters"] == 6800


@pytest.mark.parametrize("message, expected", [
    ("Поправка: в каждом круге.", 7100),
    ("Поправка: ДЗ 1, последние 100 м — не знаю, куда включать", None),
    ("Отзываю ответ про 100 м купание.", None),
    ("Три выдоха. Поправка: ДЗ 1, последние 100 м — не знаю, куда включать", None),
    ("ДЗ 1, последние 100 м — не знаю, сколько отдыхать.", 6800),
    ("Поправка: ДЗ 2, последние 100 м — не знаю, куда включать", 6800),
    ("В каждом круге или после всех кругов?", None),
    ("В каждом круге. Один раз после всех кругов.", None),
    ("В каждом круге?", None),
])
def test_series_correct_or_withdraw(setup, monkeypatch, message, expected):
    _, db, _ = setup
    draft, turn, _, _ = _series_dialog(setup, monkeypatch)
    turn("После всех кругов", call("ask_swim_import_question", {"question": _REST}))
    turn(message)
    saved = drafts.get_draft(db, draft["import_id"])
    if expected is None:
        assert saved == draft
    else:
        assert saved["summary"]["distance_meters"] == expected


@pytest.mark.parametrize("fresh", [True, False])
def test_series_scope_is_private_to_one_chat_and_import(setup, monkeypatch, fresh):
    _, db, _ = setup
    draft, turn, _, _ = _series_dialog(setup, monkeypatch)
    turn("После всех кругов", call("ask_swim_import_question", {"question": _REST}))
    target = draft if fresh else capture(db, draft["source_text"])
    assert "в каждом круге" in turn("Три выдоха.", fresh=fresh, target=target)
    assert drafts.get_draft(db, target["import_id"]) == target


def test_series_identical_tails_only_bind_to_the_pending_workout(setup, monkeypatch):
    from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week

    _, db, _ = setup
    first = SERIES_WEEK.split("### ДЗ 2")[0]
    source = first + first[first.index("###"):].replace("ДЗ 1", "ДЗ 2")
    raw = flat_series_week()
    one = raw["workouts"][0]
    two = deepcopy(one)
    two.update(id="w2", title="ДЗ 2")
    for step in [*two["steps"], *two["steps"][-1]["steps"]]:
        step["id"] += ".second"
    raw["workouts"] = [one, two]
    raw["source_spans"][0]["end"] = len(source)
    draft, turn, _, _ = _series_dialog(setup, monkeypatch, source, raw)
    assert "ДЗ 1" in turn("Разобрать")
    assert "ДЗ 2" in turn("После всех кругов")
    assert drafts.get_draft(db, draft["import_id"]) == draft
    turn("В каждом круге")
    saved = drafts.get_draft(db, draft["import_id"])
    assert [w["distance_meters"] for w in saved["summary"]["workouts"]] == [2300, 2600]


@pytest.mark.parametrize("question, duplicate", [
    ("В ДЗ 1 последние 100 м плыть в каждом круге или только один раз в конце?", True),
    ("100м купание в каждом круге?", True),
    ("Отдых в каждом круге или после всех кругов?", False),
    ("50 м без ласт в каждом круге или после всех кругов?", False),
    ("100 м на спине в каждом круге или после всех кругов?", False),
    ("ДЗ 2, 100 м купание в каждом круге или после всех кругов?", False),
])
def test_series_duplicate_needs_same_tail_and_topic(setup, monkeypatch, question, duplicate):
    _, db, _ = setup
    draft, turn, _, parse_call = _series_dialog(setup, monkeypatch)
    assert "после всех кругов" in turn("Разобрать")
    ask = call("ask_swim_import_question", {"question": question})
    reply = turn("Один раз как заминка в конце", ask, parse_call if duplicate else {"tool_calls": []})
    saved = drafts.get_draft(db, draft["import_id"])
    if duplicate:
        assert question not in reply
        assert saved["summary"]["distance_meters"] == 6800
    else:
        assert question in reply and saved == draft


def test_series_short_answer_needs_a_pending_boundary(setup, monkeypatch):
    _, db, _ = setup
    draft, turn, _, _ = _series_dialog(setup, monkeypatch)
    assert "после всех кругов" in turn("Один раз как заминка в конце.")
    assert drafts.get_draft(db, draft["import_id"]) == draft


def test_series_other_use_of_rounds_does_not_reopen_scope(setup, monkeypatch):
    _, db, _ = setup
    draft, turn, _, _ = _series_dialog(setup, monkeypatch)
    turn("После всех кругов", call("ask_swim_import_question", {"question": _REST}))
    turn("Три выдоха в каждом круге.")
    assert drafts.get_draft(db, draft["import_id"])["summary"]["distance_meters"] == 6800


@pytest.mark.parametrize("message, expected", [
    ("Три выдоха в воду.", 6800),
    ("Поправка: ДЗ 1, последние 100 м — не знаю, куда включать", None),
])
def test_series_scope_after_provider_failure(setup, monkeypatch, message, expected):
    _, db, _ = setup
    draft, turn, _, _ = _series_dialog(setup, monkeypatch)
    assert "после всех кругов" in turn("Разобрать")
    assert _REST in turn("После всех кругов", call("ask_swim_import_question", {"question": _REST}))
    failure = {"text": "", "tool_calls": [], "provider_error": "provider_failed"}
    assert "Провайдер ИИ не смог" in turn(message, failure)
    assert drafts.get_draft(db, draft["import_id"]) == draft
    reply = turn("Три выдоха в воду.")
    saved = drafts.get_draft(db, draft["import_id"])
    if expected is None:
        assert saved == draft and "после всех кругов" in reply
    else:
        assert saved["revision"] == 1 and saved["summary"]["distance_meters"] == expected


def test_pending_scope_after_provider_failure(setup, monkeypatch):
    _, db, _ = setup
    draft, turn, _, _ = _series_dialog(setup, monkeypatch)
    assert "после всех кругов" in turn("Разобрать")
    failure = {"text": "", "tool_calls": [], "provider_error": "provider_failed"}
    assert "Провайдер ИИ не смог" in turn("Повтори вопрос.", failure)
    assert drafts.get_draft(db, draft["import_id"]) == draft
    turn("Один раз как заминка в конце.")
    saved = drafts.get_draft(db, draft["import_id"])
    assert saved["revision"] == 1 and saved["summary"]["distance_meters"] == 6800


def test_last_rest_in_a_reply_with_multiple_workouts(setup, monkeypatch):
    draft, turn, _, _ = _series_dialog(setup, monkeypatch)
    assert "после всех кругов" in turn("Разобрать")
    turn("После всех кругов", _ask("Что важно учесть в сериях?"))
    turn(
        "ДЗ 1 — 4 круга по 3×50 м + 50 м. ДЗ 2 — 12×100 м ровно. "
        "Отдых 3 глубоких выдоха в воду после каждой сотни, включая последнюю. "
        "ДЗ 3 — 6×50 м, отдых примерно 60 секунд, затем 4×400 м, отдых 140 секунд."
    )
    saved = drafts.get_draft(setup[1], draft["import_id"])
    assert saved["summary"]["distance_meters"] == 6800
    _, second, third = saved["document"]["workouts"]
    assert second["steps"][2]["last_rest"] == "include"
    assert [s["last_rest"] for s in third["steps"][1:]] == ["unspecified", "unspecified"]


@pytest.mark.parametrize("reset", ["new_chat", "new_revision"])
def test_swim_question_memory_resets_with_context(setup, monkeypatch, reset):
    _, db, _ = setup
    draft, turn, provider, _ = _series_dialog(setup, monkeypatch)
    turn("Начать", _ask(_BREATHING))
    answer = "Внутри серии, оставить инструкцией."
    turn(answer, _ask(_LAST))
    turn("Включая последний.", _ask(_POOL))
    if reset == "new_revision":
        for revision, action in enumerate(("archive", "restore")):
            drafts.transition(db, draft["import_id"], drafts.SwimImportLifecycleRequest(
                request_id=uuid4(), expected_revision=revision, action=action,
            ))
        draft = drafts.get_draft(db, draft["import_id"])
    start = len(provider.calls)
    assert _BREATHING in turn("Продолжить", _ask(_BREATHING), fresh=reset == "new_chat", target=draft)
    assert answer not in str(provider.calls[start:])
    turn("После всех кругов", target=draft)
    saved = drafts.get_draft(db, draft["import_id"])
    assert saved["document"]["workouts"][1]["steps"][2]["last_rest"] == "unspecified"


def _ask(question, name="ask_swim_import_question"):
    return call(name, {"question": question})


_BREATHING = "В ДЗ 3, 4х400 м, как учитывать дыхание?"
_POOL = "Какая длина дорожки?"
_LAST = "В ДЗ 2, 12×100 м, отдых только между повторами или включая последний?"


@pytest.mark.parametrize("tool", ["ask_swim_import_question", "parse_swim_import"])
def test_clarification_memory_recovers_parse_across_topics(setup, monkeypatch, tool):
    _, db, _ = setup
    draft, turn, provider, parse_call = _series_dialog(setup, monkeypatch)
    assert _BREATHING in turn("Разобрать", _ask(_BREATHING))
    assert _POOL in turn("Всё дыхание оставить в инструкциях серии.", _ask(_POOL))
    assert "после всех кругов" in turn("25 м")
    assert _LAST in turn("После всех кругов", _ask(_LAST))
    repeat = _ask("Уточните, пожалуйста: в ДЗ 3, 4 × 400м, как учитывать дыхание?", tool)
    reply = turn("После каждого отрезка, включая последний.", repeat, parse_call)
    assert "обновлён" in reply
    saved = drafts.get_draft(db, draft["import_id"])
    assert saved["revision"] == 1 and saved["summary"]["distance_meters"] == 6800
    _, second, third = saved["document"]["workouts"]
    series = second["steps"][2]
    assert series["last_rest"] == "include" and series["steps"][1]["breaths"]["minimum"] == 3
    assert "Нечётные" in third["steps"][2]["instructions"]
    assert third["steps"][2]["repeat"]["count"]["minimum"] == 4
    assert len(saved["summary"]["warnings"]) == 2
    assert not library.list_programs(db)
    assert "Всё дыхание" not in str([prompt for _, _, prompt in provider.calls])


@pytest.mark.parametrize("answer", ["25 м?", "Не уверен.", "25 или 50 м", "Повтори вопрос.", "Не знаю"])
def test_clarification_memory_does_not_close_unknown_answer(setup, monkeypatch, answer):
    _, turn, _, _ = _series_dialog(setup, monkeypatch)
    turn("Начать", _ask(_POOL))
    assert _POOL in turn(answer, _ask(_POOL))


def test_clarification_memory_mixed_questions_and_failure(setup, monkeypatch):
    draft, turn, provider, _ = _series_dialog(setup, monkeypatch)
    old = "ДЗ 1: нужна ли доска?"
    new = "ДЗ 2: нужна ли доска?"
    turn("Начать", _ask(old))
    failure = {"text": "", "tool_calls": [], "provider_error": "provider_failed"}
    assert "Провайдер" in turn("Да, нужна.", failure)
    both = _ask(old)
    both["tool_calls"].append({**_ask(new)["tool_calls"][0], "id": "second"})
    reply = turn("Продолжить", both)
    assert old not in reply and new in reply
    reply = turn("Нет.", _ask(new), _ask(old))
    assert "вручную" in reply and old not in reply and new not in reply
    assert drafts.get_draft(setup[1], draft["import_id"]) == draft
    other = capture(setup[1], draft["source_text"])
    assert old in turn("Продолжить", _ask(old), target=other)
    assert "Да, нужна." not in str(provider.calls[-2:])


@pytest.mark.parametrize("message, expected", [
    ("ДЗ 2, 12×100 м — отдых 3 выдоха после каждой сотни, включая последнюю.", "include"),
    ("ДЗ 2, 12x100м — отдых 3 выдоха только между повторами.", "omit"),
    ("ДЗ 3: 12х100м, отдых включая последний.", "unspecified"),
    ("ДЗ 2: 12х100м, отдых включая последний?", "unspecified"),
    ("ДЗ 2: 12х100м, отдых только между повторами или включая последний.", "unspecified"),
    ("ДЗ 2: 12х100м, отдых 3 выдоха.", "unspecified"),
    ("ДЗ 2: 12х100м, отдых 30 секунд, включая последний.", "unspecified"),
])
def test_last_rest_choice_is_scoped_to_one_source_line(setup, monkeypatch, message, expected):
    draft, turn, _, _ = _series_dialog(setup, monkeypatch)
    turn("После всех кругов", _ask("Какие ещё уточнения?"))
    turn(message)
    saved = drafts.get_draft(setup[1], draft["import_id"])
    _, second, third = saved["document"]["workouts"]
    assert second["steps"][2]["last_rest"] == expected
    assert [group["last_rest"] for group in third["steps"][1:]] == ["unspecified"] * 2


@pytest.mark.parametrize("correction, expected", [
    ("Поправка: ДЗ 2, 12х100 м, отдых только между повторами.", "omit"),
    ("Отзываю ответ об отдыхе в ДЗ 2, 12х100 м.", "unspecified"),
    ("Для ДЗ 3 и 4х400 м уточнений нет.", "include"),
])
def test_last_rest_choice_correction(setup, monkeypatch, correction, expected):
    draft, turn, _, _ = _series_dialog(setup, monkeypatch)
    turn("После всех кругов", _ask(_LAST))
    turn("Включая последний.", _ask(_POOL))
    turn(correction)
    saved = drafts.get_draft(setup[1], draft["import_id"])
    assert saved["document"]["workouts"][1]["steps"][2]["last_rest"] == expected


@pytest.mark.parametrize("answer", ["Спасибо", "После всех кругов.", "Пока непонятно", "Не могу сказать."])
def test_pool_question_stays_open_without_a_length(setup, monkeypatch, answer):
    _, turn, _, _ = _series_dialog(setup, monkeypatch)
    turn("Начать", _ask(_POOL))
    assert _POOL in turn(answer, _ask(_POOL))


def test_unanswered_part_of_one_tool_question_stays_open(setup, monkeypatch):
    _, turn, _, _ = _series_dialog(setup, monkeypatch)
    question = _POOL + " Нужны ли ласты?"
    turn("Начать", _ask(question))
    assert question in turn("25 м", _ask(question))


def test_pool_answer_can_be_withdrawn_after_a_change_of_topic(setup, monkeypatch):
    _, turn, _, _ = _series_dialog(setup, monkeypatch)
    turn("Начать", _ask(_POOL))
    turn("25 м", _ask(_BREATHING))
    assert _POOL in turn("Отзываю ответ про длину дорожки.", _ask(_POOL))


@pytest.mark.parametrize("answer, expected", [
    ("После последнего отдых не нужен.", "omit"),
    ("Не после последнего, только между повторами.", "omit"),
    ("В ДЗ 2 после последнего повтора отдыхать не надо.", "omit"),
    ("Включая последний?", "unspecified"),
    ("После последнего не знаю.", "unspecified"),
])
def test_final_rest_polarity(setup, monkeypatch, answer, expected):
    draft, turn, _, _ = _series_dialog(setup, monkeypatch)
    turn("После всех кругов", _ask(_LAST))
    turn(answer)
    saved = drafts.get_draft(setup[1], draft["import_id"])
    assert saved["document"]["workouts"][1]["steps"][2]["last_rest"] == expected


@pytest.mark.parametrize("correction, expected", [
    ("Отзываю ответ об отдыхе в ДЗ 2, 12×100 м.", "unspecified"),
    ("Поправка: ДЗ 2, 12×100 м — отдых только между повторами.", "omit"),
    ("ДЗ 2, 12×100 м: отдых включая последний или только между?", "unspecified"),
])
def test_provider_cannot_restore_a_superseded_final_rest(setup, monkeypatch, correction, expected):
    from tests.smoke._swim_import_fixtures import flat_series_week

    raw = flat_series_week()
    steps = raw["workouts"][1]["steps"]
    steps[2] = {
        "kind": "group", "id": "stale", "name": "Сотни",
        "repeat": {"kind": "count", "count": {"minimum": 12, "maximum": 12}},
        "last_rest": "include",
        "steps": [steps[2], {
            "kind": "rest", "mode": "open", "id": "last",
            "breaths": {"minimum": 3, "maximum": 3},
        }],
    }
    draft, turn, _, _ = _series_dialog(setup, monkeypatch, raw=raw)
    turn("После всех кругов", _ask(_LAST))
    turn("Включая последний.", _ask(_POOL))
    turn(correction, _ask(_BREATHING))
    turn("По указаниям в тексте.")
    saved = drafts.get_draft(setup[1], draft["import_id"])
    assert saved["document"]["workouts"][1]["steps"][2]["last_rest"] == expected


@pytest.mark.parametrize("unrelated", ["Длина дорожки 25 м.", "Отдых 60 секунд.", "После всех кругов."])
def test_swim_unrelated_answer_does_not_close_breathing(setup, monkeypatch, unrelated):
    _, turn, _, _ = _series_dialog(setup, monkeypatch)
    turn("Начать", _ask(_BREATHING))
    assert _BREATHING in turn(unrelated, _ask(_BREATHING), _ask(_BREATHING))


@pytest.mark.parametrize("answer, expected", [
    ("Включая последний.", ["include", "unspecified"]),
    ("12×100 м, отдых включая последний.", ["include", "unspecified"]),
    ("ДЗ 4, 12×100 м, отдых только между повторами.", ["unspecified", "omit"]),
    ("ДЗ 4, включая последний.", ["unspecified", "unspecified"]),
])
def test_swim_pending_workout_disambiguates_identical_series(setup, monkeypatch, answer, expected):
    from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week

    second = SERIES_WEEK[SERIES_WEEK.index("### ДЗ 2"):SERIES_WEEK.index("### ДЗ 3")]
    source = SERIES_WEEK + second.replace("ДЗ 2", "ДЗ 4")
    raw = flat_series_week()
    fourth = deepcopy(raw["workouts"][1])
    fourth.update(id="w4", title="ДЗ 4")
    for step in fourth["steps"]:
        step["id"] += ".copy"
    raw["workouts"].append(fourth)
    raw["source_spans"][0]["end"] = len(source)
    draft, turn, _, _ = _series_dialog(setup, monkeypatch, source, raw)
    turn("После всех кругов", _ask(_LAST))
    turn(answer)
    saved = drafts.get_draft(setup[1], draft["import_id"])
    workouts = saved["document"]["workouts"]
    assert [w["steps"][2]["last_rest"] for w in workouts[1::2]] == expected


def test_swim_explicit_breathing_correction_outlives_recent_history(setup, monkeypatch):
    draft, turn, provider, parse = _series_dialog(setup, monkeypatch)
    turn("После всех кругов", _ask(_BREATHING))
    turn("Первый вариант схемы.", _ask(_POOL))
    correction = "Поправка: ДЗ 3, 4×400 м, дыхание оставить в инструкциях."
    turn(correction, _ask("Нужны ли ласты?"))
    for i in range(9):
        turn("Нет.", _ask(f"Дополнение {i}?"))
    turn("Нет.", _ask(_BREATHING), parse)
    messages, _, prompt = provider.calls[-1]
    assert correction not in prompt
    assert any(correction in m["content"] for m in messages if m["role"] == "user")
    assert "Первый вариант схемы." not in str(messages)
    assert drafts.get_draft(setup[1], draft["import_id"])["revision"] == 1
