"""Exercise populated lifecycle payloads against the web types on an isolated store."""

from pathlib import Path
from uuid import uuid4

import pytest

from api.routers import coach
from tests.contracts.conformance import validate
from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week
from tests.smoke.test_api_swim_coach import Provider, call
from tests.smoke.test_api_swim_imports import client  # noqa: F401
from tests.smoke.test_contract_extractor import _run_extractor

pytestmark = pytest.mark.smoke


def test_populated_swim_lifecycle_contract(client, monkeypatch):  # noqa: F811
    names = [
        "SwimImportLifecycleRequest", "SwimImportLifecycleResponse",
        "SwimImportReparseRequest", "SwimImportReparseResponse",
        "SwimImportReparseConfirmRequest", "SwimImportDraftResponse",
        "SwimImportListResponse",
    ]
    types = _run_extractor(
        Path(__file__).resolve().parents[2] / "web/lib/types.ts", names
    )["types"]

    def check(name, value):
        errors = validate(value, types[name], types)
        assert not errors, (name, errors)
        return value

    def post(path, payload, response_type):
        result = client.post(path, json={"request_id": str(uuid4()), **payload})
        assert result.status_code == 200, result.text
        return check(response_type, result.json())

    root = "/api/swim-imports"
    draft = post(root, {"source_text": SERIES_WEEK}, "SwimImportDraftResponse")
    url = f"{root}/{draft['import_id']}"
    draft = post(url + "/parse", {
        "expected_revision": 0, "content": flat_series_week(),
    }, "SwimImportDraftResponse")
    assert draft["summary"]["distance_meters"] == 4150

    def command(path, request_type, response_type, **kwargs):
        payload = check(request_type, {
            "expected_revision": draft["revision"], "request_id": str(uuid4()), **kwargs,
        })
        return post(url + path, payload, response_type)

    for action in ("archive", "restore"):
        receipt = command("/lifecycle", names[0], names[1], action=action)
        listing = client.get(root, params={"archived": action == "archive"})
        draft, = check("SwimImportListResponse", listing.json())["items"]
        assert draft["archived"] == (action == "archive")
        assert receipt["revision"] == draft["revision"]

    monkeypatch.setattr(coach, "resolve_provider", lambda _: Provider([
        call("parse_swim_import", {"content": flat_series_week()}),
    ]))
    question = command("/reparse", names[2], names[3], message="Разбери исходник заново")
    assert question["candidate_id"] is None
    proposal = command("/reparse", names[2], names[3],
                       message="Один раз после всех кругов", chat_id=question["chat_id"])
    assert proposal["summary"]["distance_meters"] == 6800
    assert client.get(url).json() == draft
    accepted = command("/reparse/confirm", names[4], names[5], candidate_id=proposal["candidate_id"])
    assert accepted["document"] == proposal["document"]
    assert client.get(url).json() == accepted
    assert validate({**accepted, "archived": "false"}, types["SwimImportDraftResponse"], types)
