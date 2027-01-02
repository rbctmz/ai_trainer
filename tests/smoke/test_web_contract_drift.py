"""Conformance-сверка наблюдаемых HTTP-ответов с контрактом web/lib/types.ts.

Прогоняет сценарии из tests/contracts/registry.json против FastAPI-приложения
(TestClient + подмена get_database) на подготовленных состояниях данных и
валидирует JSON-ответы спеками из tests/contracts/ts_contract.json.

Сеть запрещена: известные провайдерные точки подменяются заглушками
(planning/events, onboarding-обнаружение гонок), а низкоуровневый egress
Intervals/Garmin закрывается guard'ом (NetworkAccessBlocked) — неожиданное
сетевое обращение роняет тест немедленно, а не уходит в сеть.

Семантика сверки — tests/contracts/conformance.py: FAIL только на отсутствие
обязательного TS-поля, несовместимый тип или литерал вне закрытого множества;
необъявленные API-поля печатаются как INFO (ASR-MOD-3, слияние не блокируют).
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import Query
from fastapi.testclient import TestClient

pytestmark = pytest.mark.smoke

from api.deps import get_database, make_headless_state  # noqa: E402
from api.main import app  # noqa: E402
from api.routers.system import _seed_demo_plan  # noqa: E402
from data.database import Database  # noqa: E402
from services.demo_mode import activate_demo_mode  # noqa: E402
from tests.contracts.conformance import find_extra_fields, validate  # noqa: E402
from tests.smoke._lthr_estimate_fixtures import EXPECTED as ESTIMATES, seed_estimates  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACTS_DIR = REPO_ROOT / "tests" / "contracts"
REGISTRY = json.loads((CONTRACTS_DIR / "registry.json").read_text(encoding="utf-8"))
ARTIFACT = json.loads((CONTRACTS_DIR / "ts_contract.json").read_text(encoding="utf-8"))

KNOWN_STATES = {"empty", "demo", "edge_no_plan", "edge_sparse", "cycle"}


class NetworkAccessBlocked(RuntimeError):
    """Guard: provider-free тест попытался уйти в сеть."""


# Детерминированная замена discover_intervals_events: гонок нет, деградации нет.
STUB_DISCOVERY = {"oldest": "2025-01-01", "newest": "2026-01-01", "count": 0, "events": [], "read_only": True}


@pytest.fixture(scope="module")
def network_guard():
    """Заглушки известных сетевых точек + fail-closed guard на низкоуровневом egress."""
    import api.planning_service as planning_service
    import data.garmin_client as garmin_client
    import data.garth_client as garth_client
    import services.planning_onboarding as planning_onboarding
    from services.intervals_icu import IntervalsICUClient

    def blocked(*args, **kwargs):
        raise NetworkAccessBlocked("provider-free тест: сетевое обращение запрещено")

    monkey = pytest.MonkeyPatch()
    monkey.setattr(planning_service, "discover_intervals_events", lambda **kwargs: json.loads(json.dumps(STUB_DISCOVERY)))
    monkey.setattr(planning_onboarding, "discover_intervals_events", lambda **kwargs: json.loads(json.dumps(STUB_DISCOVERY)))
    monkey.setattr(IntervalsICUClient, "_request_json", blocked)
    monkey.setattr(garmin_client.GarminClient, "__init__", blocked)
    monkey.setattr(garth_client.GarthClient, "__init__", blocked)
    yield monkey
    monkey.undo()


def test_network_guard_blocks_unexpected_egress(network_guard):
    """Доказательство guard'а: незаглушённый вызов падает немедленно, без сети."""
    from services.intervals_icu import IntervalsICUClient

    client = IntervalsICUClient(api_key="test-key", athlete_id="1")
    with pytest.raises(NetworkAccessBlocked):
        client.list_calendars()


_TEMP_DIR = Path(tempfile.mkdtemp(prefix="web-contract-drift-"))
_CURRENT_DB: dict[str, Database | None] = {"db": None}


def _get_database_override(demo: bool = Query(False)) -> Database:
    """Подмена зависимости: возвращает БД активного состояния сценария."""
    assert _CURRENT_DB["db"] is not None, "состояние не инициализировано"
    return _CURRENT_DB["db"]


@pytest.fixture(scope="module")
def app_override():
    """Подмена get_database на время модуля; обязательное восстановление после."""
    app.dependency_overrides[get_database] = _get_database_override
    yield app
    app.dependency_overrides.pop(get_database, None)
    _CURRENT_DB["db"] = None


def _sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_artifact_is_fresh() -> None:
    """Артефакт соответствует своим источникам — без Node (sha256 types.ts и registry).

    Ловит забытую регенерацию после правки types.ts/реестра: именно это уронило бы
    CI job web-contract (contract:extract --check).
    """
    meta = ARTIFACT["meta"]
    assert meta["source_sha256"] == _sha256(REPO_ROOT / "web" / "lib" / "types.ts"), (
        "web/lib/types.ts изменён без регенерации tests/contracts/ts_contract.json; "
        "выполните npm --prefix web run contract:extract"
    )
    assert meta["registry_sha256"] == _sha256(CONTRACTS_DIR / "registry.json"), (
        "tests/contracts/registry.json изменён без регенерации артефакта; "
        "выполните npm --prefix web run contract:extract"
    )


def _build_state(state_name: str, *, suffix: str = "") -> Database:
    path = _TEMP_DIR / f"{state_name}{suffix}.db"
    if state_name == "cycle":
        # Import a real old checkpoint BEFORE cycle migration; never fabricate
        # an active selection via a raw post-migration checkpoint write.
        from models.planning_checkpoints import build_planning_checkpoint
        from tests.athlete_clock import athlete_today
        from tests.smoke._planning_cycle_regressions import plan

        with sqlite3.connect(path) as conn:
            conn.execute("""CREATE TABLE planning_checkpoints (
                id INTEGER PRIMARY KEY AUTOINCREMENT, goal_type TEXT, distance TEXT,
                weeks_to_race INTEGER, checkpoint_data TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
            conn.execute("INSERT INTO planning_checkpoints(checkpoint_data) VALUES(?)",
                         (json.dumps(build_planning_checkpoint(plan(athlete_today() - timedelta(days=14)))),))
    db = Database(str(path))
    if state_name == "cycle":
        from tests.athlete_clock import athlete_today
        db.save_coach_constraint(date=athlete_today().isoformat(), kind="manual_delete")
    if state_name in {"demo", "edge_no_plan"}:
        activate_demo_mode(make_headless_state(db))
    if state_name == "demo":
        _seed_demo_plan(db)
    if state_name == "edge_sparse":
        recent = (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d")
        db.save_activities(
            [
                {
                    "activity_id": "sparse-1",
                    "date": recent,
                    "sport": "cycling",
                    "duration_minutes": 60,
                    "distance_km": 30.0,
                    "tss": 55.0,
                }
            ]
        )
    return db


_CLIENTS: dict[str, tuple[Database, TestClient]] = {}


def _state(state_name: str) -> tuple[Database, TestClient]:
    assert state_name in KNOWN_STATES, f"неизвестное состояние: {state_name}"
    if state_name not in _CLIENTS:
        _CLIENTS[state_name] = (_build_state(state_name), TestClient(app))
    return _CLIENTS[state_name]


def _resolve_param(db: Database, client: TestClient, source: str) -> str:
    """Декларативные источники параметров пути из реестра."""
    if source in {"bike", "run", "swim"}:
        return source
    if source == "current_cycle_id":
        response = client.get("/api/planning/cycles/current")
        assert response.status_code == 200, response.text
        return response.json()["cycle_id"]
    if source == "first_activity_id":
        rows = db.get_activities(days=90)
        assert rows, "first_activity_id: в состоянии нет активностей"
        return str(rows[0]["activity_id"])
    if source == "first_swim_activity_id":
        response = client.get("/api/activities?days=90")
        assert response.status_code == 200, response.text
        swim = next(row for row in response.json()["items"] if row["sport"] == "swim")
        return str(swim["activity_id"])
    if source == "first_feedback_session_id":
        response = client.get("/api/session-feedback/prompts")
        prompts = response.json().get("prompts") if response.status_code == 200 else None
        if prompts:
            return str(prompts[0]["session_id"])
        return "no-feedback-session"  # история пуста, но кон тракт 200
    if source == "first_planned_session_id":
        response = client.get("/api/planning/plan")
        days = response.json().get("days") if response.status_code == 200 else None
        assert days, "first_planned_session_id: в состоянии нет дней плана"
        for day in days:
            sessions = day.get("sessions") or []
            if sessions:
                return str(sessions[0]["session_id"])
        raise AssertionError("first_planned_session_id: в днях нет исполняемых сессий")
    raise AssertionError(f"неизвестный источник параметра пути: {source}")


def _prepare_swim_delivery_body(db, client, action, monkeypatch):
    from data.swim_program_store import confirm_preview, create_preview
    from models.planning_checkpoints import build_planning_checkpoint
    from config.settings import Settings
    from services import garmin_swim_mcp, swim_delivery
    from tests.planning_fixtures import seed_checkpoint
    from tests.smoke._planning_cycle_regressions import plan
    from tests.smoke._swim_program_fixtures import example_program
    from tests.swim_delivery_fixtures import GarminSandbox, IntervalsSandbox, garmin_repeat_program

    root = "/api/planning/swim-calendar"
    observed = client.get("/api/planning/cycles/current").json()["athlete_day"]
    start = datetime.fromisoformat(observed).date()
    seed_checkpoint(db, build_planning_checkpoint(plan(start)))
    checkpoint = db.get_current_planning_checkpoint()["id"]
    direct = action.startswith("garmin_")
    program = garmin_repeat_program() if direct else example_program()
    if action == "garmin_last_rest_preview":
        program["workouts"][0]["steps"][0]["last_rest"] = "unspecified"
    version = confirm_preview(db, create_preview(db, program, base_revision=0)["preview_id"])
    result = client.post(f"{root}/preview", json={
        "request_id": str(uuid4()),
        "expected_checkpoint_id": checkpoint,
        "operation": {"kind": "place", "program_id": version["program_id"],
                      "program_revision": version["revision"], "dates": {"one": observed}},
    })
    assert result.status_code == 200, result.text
    ready = result.json()
    committed = client.post(f"{root}/confirm", json={"preview_id": ready["preview_id"], "confirm": True})
    assert committed.status_code == 200, committed.text
    body = {
        "request_id": str(uuid4()),
        "assignment_id": ready["changes"][0]["after"]["assignment_id"],
        "expected_checkpoint_id": committed.json()["checkpoint_id"],
    }
    if direct:
        garmin = GarminSandbox()
        monkeypatch.setattr(Settings, "ACCEPTANCE_MODE", False)
        monkeypatch.setattr(garmin_swim_mcp, "configured_script", lambda: Path("fake"))
        monkeypatch.setattr(garmin_swim_mcp, "call", garmin.call)
    if action.endswith("preview"):
        return body
    route = "garmin-delivery" if direct else "delivery"
    shown = client.post(f"{root}/{route}/preview", json=body)
    assert shown.status_code == 200, shown.text
    monkeypatch.setattr(swim_delivery, "get_client", lambda: IntervalsSandbox())
    return {"preview_id": shown.json()["preview_id"], "confirm": True}


def _prepare_run(client: TestClient, path: str, stage: str) -> tuple[str, dict | None]:
    from tests.smoke._run_prescription_fixture import document

    body = {"document": document(270), "base_revision": 0}
    if stage == "preview":
        return path, body
    preview = client.post("/api/run-prescriptions/preview", json=body)
    assert preview.status_code == 200, preview.text
    command = {"preview_id": preview.json()["preview_id"], "confirm": True}
    if stage == "confirm":
        return path, command
    assert stage == "version"
    saved = client.post("/api/run-prescriptions/confirm", json=command)
    assert saved.status_code == 200, saved.text
    return path.format(**saved.json()), None


def _cases():
    cases = []
    for path, entry in sorted(REGISTRY["endpoints"].items()):
        for scenario in entry["scenarios"]:
            interface = scenario.get("interface", entry["interface"])
            cases.append(pytest.param(path, interface, scenario, id=f"{scenario['state']}-{path}"))
    return cases


@pytest.mark.parametrize(("path", "interface", "scenario"), _cases())
def test_endpoint_scenario(path: str, interface: str, scenario: dict, network_guard, app_override, monkeypatch) -> None:
    method = REGISTRY["endpoints"][path].get("method", "GET")
    threshold_fixture = scenario.get("threshold_fixture")
    if sport_lthr := scenario.get("sport_lthr"):
        from services.intervals_icu import normalize_athlete_profile

        db = _build_state(scenario["state"], suffix=f"-lthr-{uuid4()}")
        settings = [
            {"types": ["Ride"], "eFTPSupported": True, "lthr": 155},
            {"types": ["Run"], "lthr": 175},
            {"types": ["Swim"], "lthr": 145},
        ]
        if sport_lthr == "gaps":
            settings = [settings[0], settings[0], {"types": ["Run"], "lthr": True}]
        profile = normalize_athlete_profile({"sportSettings": settings})
        db.save_athlete_profile({**profile, "source": "intervals_icu"})
        if sport_lthr == "manual" or method == "POST":
            db.record_manual_threshold("lthr", scenario.get("path_params", {}).get("sport", "run"), 185)
        client = TestClient(app)
    elif scenario.get("lthr_history"):
        db = _build_state(scenario["state"], suffix=f"-history-{uuid4()}")
        seed_estimates(db)
        client = TestClient(app)
    elif threshold_fixture:
        from config.settings import Settings

        assert threshold_fixture in {"env", "builtin", "profile"}
        monkeypatch.setattr(Settings, "USER_FTP", 220 if threshold_fixture == "env" else 250)
        monkeypatch.setattr(Settings, "USER_FTP_EXPLICIT", threshold_fixture == "env")
        db = _build_state(scenario["state"], suffix=f"-{threshold_fixture}-{uuid4()}")
        if threshold_fixture == "profile":
            db.save_athlete_profile({"ftp": 245, "source": "intervals_icu"})
        manual_value = 250 if method == "PUT" else 255
        db.record_manual_threshold("ftp", "bike", manual_value)
        client = TestClient(app)
    elif method != "GET" or scenario.get("prepare_run"):
        # A contract write must not turn the cached "empty" read fixture into a plan.
        db = _build_state(scenario["state"], suffix=f"-{interface}-{uuid4()}")
        client = TestClient(app)
    else:
        db, client = _state(scenario["state"])
    _CURRENT_DB["db"] = db

    url = path
    for name, source in (scenario.get("path_params") or {}).items():
        url = url.replace(f"{{{name}}}", _resolve_param(db, client, source))

    body = scenario.get("json")
    if scenario.get("lthr_history") and method == "POST":
        preview = client.get("/api/settings/thresholds/lthr/estimates")
        assert preview.status_code == 200
        body = {"token": preview.json()[scenario["path_params"]["sport"]]["token"]}
    if scenario.get("prepare_run"):
        url, body = _prepare_run(client, path, scenario["prepare_run"])

    def cycle_build_body(value):
        context = client.get("/api/planning/cycles/current").json()
        return {**value, "action": "start_new", "start_date": context["athlete_day"],
                "base_cycle_id": context["cycle_id"], "base_cycle_revision": context["cycle_revision"],
                "base_selection_revision": context["selection_revision"],
                "base_checkpoint_id": context["checkpoint_id"] or 0,
                "replace_current_cycle": context["cycle_id"] is not None}

    if scenario.get("prepare_cycle_build"):
        body = cycle_build_body(body)
    if scenario.get("prepare_cycle_command"):
        context = client.get("/api/planning/cycles/current").json()
        body = {"command_id": str(uuid4()), "confirm": True}
        if scenario["prepare_cycle_command"] == "close":
            body.update(expected_selection_revision=context["selection_revision"],
                        expected_cycle_revision=context["cycle_revision"],
                        expected_checkpoint_id=context["checkpoint_id"])
        elif scenario["prepare_cycle_command"] == "event-outcome":
            body.update(expected_cycle_revision=context["cycle_revision"],
                        event_key=context["events"][0]["event_key"], outcome="did_not_participate")
        else:
            constraint = client.get("/api/planning/constraints").json()["constraints"][0]
            body.update(constraint_id=constraint["id"],
                        expected_constraint_fingerprint=constraint["constraint_fingerprint"], scope="athlete")
    if scenario.get("prepare_preview"):
        prepared = client.post("/api/planning/build", json=cycle_build_body(scenario["prepare_preview"]))
        assert prepared.status_code == 200, prepared.text
        body = {**body, "preview_id": prepared.json()["confirmation"]["preview_id"]}
    if scenario.get("prepare_swim_delivery"):
        body = _prepare_swim_delivery_body(db, client, scenario["prepare_swim_delivery"], network_guard)
    response = client.request(method, url,
                              params=scenario.get("query_params"), json=body)
    assert response.status_code == scenario["expect"], (
        f"{method} {url} -> {response.status_code}: {response.text[:300]}"
    )

    payload = response.json()
    if path == "/api/settings/thresholds/ftp":
        assert payload["manual_value"] == 255
        assert payload["tss"] == payload["planning"] == {"value": 255, "source": "manual"}
    elif path == "/api/settings/thresholds/ftp/reset":
        assert payload["manual_value"] is None
        if threshold_fixture:
            assert {"tss": payload["tss"], "planning": payload["planning"]} == scenario["after_reset"]
    elif threshold_fixture:
        ftp = payload["effective_thresholds"]["ftp"]
        assert ftp["tss"] == ftp["planning"] == {"value": 255, "source": "manual"}
        assert ftp["after_reset"] == scenario["after_reset"]
    if interface == "LthrEstimatesResponse":
        for key, value in ESTIMATES.items():
            assert payload[key]["value"] == (value if scenario.get("lthr_history") else None)
    elif interface == "EffectiveLthrThreshold":
        sport = scenario["path_params"]["sport"]
        slots = client.get("/api/athlete-profile").json()["effective_thresholds"]["lthr_by_sport"]
        assert payload == slots[sport]
        if scenario.get("lthr_history"):
            assert payload["manual_value"] == ESTIMATES[sport]
        elif method == "PUT":
            assert payload["tss"] == payload["planning"] == {"value": body["value"], "source": "manual"}
        else:
            assert payload["manual_value"] is None
            assert payload["after_reset"] == {k: payload[k] for k in ("tss", "planning")}
    elif sport_lthr:
        slots = payload["profile"]["lthr_by_sport"]
        if sport_lthr == "manual":
            run = payload["effective_thresholds"]["lthr_by_sport"]["run"]
            assert run["tss"] == run["planning"] == {"value": 185, "source": "manual"}
            assert run["after_reset"]["planning"] == {"value": 175, "source": "profile"}
            assert slots["run"]["bpm"] == 175
        elif sport_lthr == "valid":
            assert {k: v["bpm"] for k, v in slots.items()} == {"bike": 155, "run": 175, "swim": 145}
        else:
            assert {k: v["status"] for k, v in slots.items()} == {
                "bike": "ambiguous", "run": "invalid", "swim": "missing",
            }
            assert all(slot["bpm"] is None for slot in slots.values())
    spec = ARTIFACT["types"][interface]
    violations = validate(payload, spec, ARTIFACT["types"])
    assert not violations, f"{method} {url}: дрейф контракта\n" + "\n".join(violations)

    for line in find_extra_fields(payload, spec, ARTIFACT["types"]):
        print(f"INFO {url}: {line}")
