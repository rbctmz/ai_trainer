"""Check the first provider turn via real browser, API and temporary SQLite."""

import re
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from tests.e2e.swim_exercise_scenario import INITIAL, REPARSE, content
from tests.e2e.test_swim_coach_journey import api_get
from tests.e2e.test_swim_import_ui import api_post, seeded_draft
from tests.smoke.test_swim_exercise import definition

pytestmark = [pytest.mark.e2e, pytest.mark.parametrize("web_stack", ["swim_native"], indirect=True)]


def _save(stack, document, base=0):
    preview = api_post(stack, "/api/swim-exercises/preview", {"document": document})
    return api_post(stack, "/api/swim-exercises/confirm", {
        **preview, "base_revision": base, "request_id": str(uuid4()), "confirm": True,
    })


def test_parse_recognizes_alias_and_pins_exact_card(web_stack):
    page = web_stack.page
    exercise = _save(web_stack, {
        **definition(), "id": str(uuid4()), "name": "Полярный ориентир",
        "aliases": ["Северный маяк"], "instructions": "Мягкий вход руки",
    })
    raw = api_post(web_stack, "/api/swim-imports", {"source_text": INITIAL, "request_id": str(uuid4())})
    page.goto(web_stack.web_base + f"/coach/swim?draft={raw['import_id']}")
    page.get_by_role("button", name="Разобрать с Коучем", exact=True).click()
    expect(page.get_by_text(re.compile(r"Техника: Полярный ориентир.*версия 1"))).to_be_visible()
    linked = api_get(web_stack, f"/api/swim-imports/{raw['import_id']}")
    assert linked["source_text"] == INITIAL and linked["summary"]["distance_meters"] == 100
    assert linked["document"]["workouts"][0]["steps"][0]["equipment"] == []
    binding, = linked["document"]["exercise_bindings"]
    assert binding["exercise_id"] == exercise["exercise_id"] and binding["revision"] == 1
    assert binding["document"] == exercise["document"] and binding["node_id"] == "drill"


def test_reparse_uses_new_version_only_in_proposal(web_stack):
    page = web_stack.page
    document = {**definition(), "id": str(uuid4()), "name": "Южный маяк", "aliases": []}
    first = _save(web_stack, document)
    program = content(REPARSE, first)
    original = seeded_draft(web_stack, {**program, "source_text": REPARSE}, program["exercise_references"])
    _save(web_stack, {**document, "instructions": "Мягкий вход руки"}, base=1)
    path = f"/api/swim-imports/{original['import_id']}"
    page.goto(web_stack.web_base + f"/coach/swim?draft={original['import_id']}")
    page.get_by_role("button", name="Разобрать заново", exact=True).click()
    dialog = page.get_by_role("dialog", name="Разобрать заново")
    dialog.get_by_role("button", name="Начать разбор").click()
    expect(dialog.get_by_role("region", name="Новый разбор")).to_contain_text(re.compile(r"100\s?м"))
    dialog.get_by_text(re.compile(r"Техника: Южный маяк.*версия 2")).click()
    expect(dialog.get_by_text("Мягкий вход руки", exact=True)).to_be_visible()
    assert api_get(web_stack, path) == original
    dialog.get_by_role("button", name="Отмена").click()
    expect(dialog).not_to_be_visible()
    assert api_get(web_stack, path) == original
