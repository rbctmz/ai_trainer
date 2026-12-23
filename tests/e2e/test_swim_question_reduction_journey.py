"""Exercise both Coach paths via the isolated browser and synthetic provider."""

import re
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from tests.e2e import swim_question_scenario as scenario
from tests.e2e.test_swim_coach_journey import api_get
from tests.e2e.test_swim_import_ui import api_post, seeded_draft
from tests.smoke._swim_import_fixtures import flat_series_week

pytestmark = [pytest.mark.e2e, pytest.mark.parametrize("web_stack", ["swim_native"], indirect=True)]


@pytest.mark.parametrize("reparse", [False, True])
def test_two_replies_reach_comparison_or_preview(web_stack, reparse):
    page = web_stack.page
    programs = api_get(web_stack, "/api/swim-programs")
    if reparse:
        original = seeded_draft(web_stack, {**flat_series_week(), "source_text": scenario.SOURCE})
    else:
        original = api_post(web_stack, "/api/swim-imports", {
            "source_text": scenario.SOURCE, "request_id": str(uuid4()),
        })
    path = "/api/swim-imports/" + original["import_id"]
    page.goto(web_stack.web_base + "/coach/swim?draft=" + original["import_id"])
    if reparse:
        page.get_by_role("button", name="Разобрать заново", exact=True).click()
        panel = page.get_by_role("dialog", name="Разобрать заново")
        panel.get_by_role("button", name="Начать разбор").click()
    else:
        panel = page.get_by_role("region", name="Диалог о программе")
        panel.get_by_role("button", name="Разобрать с Коучем").click()

    def reply(answer):
        panel.get_by_label("Ответ Коучу" if reparse else "Запрос Коучу").fill(answer)
        panel.get_by_role("button", name="Отправить ответ" if reparse else "Отправить Коучу").click()

    expect(panel).to_contain_text(scenario.QUESTION)
    expect(panel).not_to_contain_text(scenario.ARITHMETIC)
    reply(scenario.COMPLETE)
    expect(panel).to_contain_text(scenario.ROUND)
    assert api_get(web_stack, path) == original
    if reparse:
        with page.expect_response(re.compile(r"/reparse(?:\?|$)")) as response:
            reply(scenario.DECISIONS)
        expect(panel.get_by_role("region", name="Новый разбор")).to_contain_text(re.compile(r"6\s?800\s?м"))
        result = response.value.json()
        assert api_get(web_stack, path) == original
        panel.get_by_role("button", name="Отмена").click()
        expect(panel).not_to_be_visible()
        assert api_get(web_stack, path) == original
    else:
        reply(scenario.DECISIONS)
        preview = page.get_by_role("button", name="Подготовить предпросмотр")
        expect(preview).to_be_enabled()
        expect(panel.get_by_text(scenario.QUESTION)).to_have_count(1)
        result = api_get(web_stack, path)
        assert result["revision"] == 1
        preview.click()
        expect(page.get_by_role("region", name="Предпросмотр сохранения")).to_be_visible()

    assert result["summary"]["distance_meters"] == 6800
    assert result["summary"]["source_gaps"] == []
    one, two, three = result["document"]["workouts"]
    assert one["steps"][-1]["quantity"]["meters"] == 100
    assert two["steps"][3]["quantity"]["meters"] == 300
    assert two["steps"][2]["last_rest"] == "include"
    assert three["steps"][2]["repeat"]["count"]["minimum"] == 4
    assert api_get(web_stack, "/api/swim-programs") == programs


def test_partial_answer_keeps_the_question_open(web_stack):
    page = web_stack.page
    raw = api_post(web_stack, "/api/swim-imports", {
        "source_text": scenario.SOURCE, "request_id": str(uuid4()),
    })
    page.goto(web_stack.web_base + "/coach/swim?draft=" + raw["import_id"])
    panel = page.get_by_role("region", name="Диалог о программе")
    panel.get_by_role("button", name="Разобрать с Коучем").click()
    expect(panel).to_contain_text(scenario.QUESTION)
    panel.get_by_label("Запрос Коучу").fill(scenario.PARTIAL)
    panel.get_by_role("button", name="Отправить Коучу").click()
    expect(panel.get_by_text(scenario.QUESTION)).to_have_count(2)
    assert api_get(web_stack, "/api/swim-imports/" + raw["import_id"]) == raw
