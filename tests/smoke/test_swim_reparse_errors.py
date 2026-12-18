"""Swim reparse failures stay honest in the API and in the web copy."""

from pathlib import Path
from uuid import uuid4

import pytest

from api.routers import coach
from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week
from tests.smoke.test_api_swim_coach import Provider, call
from tests.smoke.test_api_swim_imports import client  # noqa: F401

pytestmark = pytest.mark.smoke

ROOT = Path(__file__).resolve().parents[2]
SWIM_API = ROOT / "web" / "lib" / "swim-api.ts"


def test_swim_error_explains_parse_failures():
    source = SWIM_API.read_text(encoding="utf-8")
    for code in (
        "swim_coach_parse_truncated",
        "swim_coach_parse_invalid_json",
        "swim_coach_parse_empty_arguments",
        "swim_coach_parse_schema_error",
        "swim_coach_invalid_arguments",
        "swim_coach_tool_failed",
    ):
        assert f"{code}:" in source, code
    assert "черновик не изменён" in source


def test_rest_schema_explains_breath_and_timed_rests():
    from models.swim_program_v2 import RestStepV2

    mode = RestStepV2.model_json_schema()["properties"]["mode"]
    assert "breaths" in mode["description"] and "seconds" in mode["description"]
    assert "mode=open" in (ROOT / "models" / "swim_coach_tools.py").read_text(encoding="utf-8")


def test_reparse_schema_error_preserves_draft(client, monkeypatch):  # noqa: F811
    captured = client.post(
        "/api/swim-imports",
        json={"source_text": SERIES_WEEK, "request_id": str(uuid4())},
    )
    assert captured.status_code == 200, captured.text
    url = f"/api/swim-imports/{captured.json()['import_id']}"
    parsed = client.post(url + "/parse", json={
        "expected_revision": 0,
        "request_id": str(uuid4()),
        "content": flat_series_week(),
    })
    assert parsed.status_code == 200, parsed.text
    draft = parsed.json()
    monkeypatch.setattr(coach, "resolve_provider", lambda _: Provider([
        call("parse_swim_import", {"content": {}}),
    ]))
    response = client.post(url + "/reparse", json={
        "expected_revision": 1,
        "request_id": str(uuid4()),
        "message": "Разбери исходник заново",
    })
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "swim_coach_parse_schema_error"
    assert client.get(url).json() == draft
