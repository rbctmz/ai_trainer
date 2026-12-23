"""Browser acceptance for server-side repair, with no technical user prompt."""

import re
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from tests.e2e import swim_series_repair_scenario as scenario
from tests.e2e.test_swim_coach_journey import api_get
from tests.e2e.test_swim_import_ui import api_post, seeded_draft
from tests.smoke._swim_import_fixtures import flat_series_week

pytestmark = [pytest.mark.e2e, pytest.mark.parametrize("web_stack", ["swim_native"], indirect=True)]


@pytest.mark.parametrize("reparse", [False, True])
@pytest.mark.parametrize("persistent_error", [False, True])
def test_series_repair_after_one_reply(web_stack, reparse, persistent_error):
    page = web_stack.page
    library = api_get(web_stack, "/api/swim-programs")
    source = scenario.SOURCES[int(persistent_error)]
    if reparse:
        before = seeded_draft(web_stack, {**flat_series_week(), "source_text": source})
    else:
        before = api_post(web_stack, "/api/swim-imports", {"request_id": str(uuid4()), "source_text": source})
    path = "/api/swim-imports/" + before["import_id"]
    page.goto(web_stack.web_base + "/coach/swim?draft=" + before["import_id"])
    if reparse:
        page.get_by_role("button", name="Разобрать заново", exact=True).click()
        panel = page.get_by_role("dialog", name="Разобрать заново")
        panel.get_by_role("button", name="Начать разбор").click()
    else:
        panel = page.get_by_role("region", name="Диалог о программе")
        panel.get_by_role("button", name="Разобрать с Коучем").click()

    expect(panel).to_contain_text(scenario.QUESTION)
    assert api_get(web_stack, path) == before
    panel.get_by_label("Ответ Коучу" if reparse else "Запрос Коучу").fill(scenario.ANSWER)
    endpoint = r"/reparse" if reparse else r"/coach/swim-import"
    with page.expect_response(re.compile(endpoint + r"(?:\?|$)")) as response:
        panel.get_by_role("button", name="Отправить ответ" if reparse else "Отправить Коучу").click()
    assert response.value.ok
    if persistent_error:
        expect(panel).to_contain_text("Коуч не смог восстановить серии по исходнику.")
        expect(panel).not_to_contain_text("Уточните отрезки и повторы")
        expect(panel).not_to_contain_text("SWIM_SERIES_FLAT_RETRY")
        expect(page.get_by_role("button", name="Заменить структуру")).to_have_count(0)
        assert api_get(web_stack, path) == before
    else:
        if reparse:
            comparison = panel.get_by_role("region", name="Новый разбор")
            expect(comparison).to_contain_text(re.compile(r"6\s?800\s?м"))
            result = response.value.json()
            assert api_get(web_stack, path) == before
            panel.get_by_role("button", name="Отмена").click()
            expect(panel).not_to_be_visible()
            assert api_get(web_stack, path) == before
        else:
            expect(panel).to_contain_text("Черновик обновлён")
            expect(page.get_by_role("button", name="Подготовить предпросмотр")).to_be_enabled()
            result = api_get(web_stack, path)
            assert result["revision"] == before["revision"] + 1
        assert result["summary"]["distance_meters"] == 6800
        assert result["summary"]["source_gaps"] == []
        one, two, three = [w["steps"] for w in result["document"]["workouts"]]
        assert set(one[1]["equipment"]) == {"kickboard", "fins"}
        assert one[-2]["repeat"]["count"]["minimum"] == 4
        assert one[-1]["quantity"]["meters"] == 100
        assert two[2]["repeat"]["count"]["minimum"] == 12
        assert two[2]["steps"][0]["quantity"]["meters"] == 100
        assert two[2]["steps"][1]["breaths"]["minimum"] == 3
        assert two[2]["last_rest"] == "include"
        assert three[1]["steps"][1]["seconds"]["minimum"] == 60
        assert three[2]["steps"][1]["seconds"]["minimum"] == 140
        assert "Чётные 125м + 75м" in three[2]["instructions"]
    assert api_get(web_stack, "/api/swim-programs") == library
