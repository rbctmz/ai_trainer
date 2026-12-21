"""Real isolated HTTP/SQLite + scripted native provider, never a paid AI call."""

import json
import re
import urllib.request
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from tests.smoke._swim_import_fixtures import SERIES_WEEK, exact_program_v2
from tests.e2e.test_swim_import_ui import api_post, seeded_draft

pytestmark = [pytest.mark.e2e, pytest.mark.parametrize("web_stack", ["swim_native"], indirect=True)]


def api_get(stack, path):
    with urllib.request.urlopen(stack.api_base + path + "?demo=1", timeout=30) as response:
        return json.loads(response.read())


def test_coach_shows_payment_failure_and_retains_source(web_stack):
    page = web_stack.page
    raw = api_post(web_stack, "/api/swim-imports", {
        "source_text": "E2E: 100 м свободно", "request_id": "52762dc5-358e-4d82-a7a2-8fd1c60d3656",
    })
    page.goto(web_stack.web_base + f"/coach/swim?draft={raw['import_id']}")
    with page.expect_request(re.compile(r"/api/coach/swim-import(?:\?|$)")) as parse_request:
        page.get_by_role("button", name="Разобрать с Коучем", exact=True).click()
    assert parse_request.value.post_data_json["intent"] == "parse"
    dialogue = page.get_by_role("region", name="Диалог о программе")
    expect(dialogue.get_by_role("alert")).to_have_text(
        "На балансе провайдера ИИ недостаточно средств. Исходник сохранён."
    )
    expect(dialogue).not_to_contain_text("UNTRUSTED_PROVIDER_CANARY")
    expect(page.get_by_role("button", name="Подготовить предпросмотр", exact=True)).to_be_disabled()
    draft = api_get(web_stack, f"/api/swim-imports/{raw['import_id']}")
    assert draft["revision"] == 0 and draft["source_text"] == raw["source_text"]


def test_coach_whole_program_clarify_preview_confirm_and_no_ai_reopen(web_stack):
    page = web_stack.page
    document = exact_program_v2()
    page.goto(web_stack.web_base + "/coach/swim")
    page.get_by_label("Текст тренера", exact=True).fill(document["source_text"])
    page.get_by_role("button", name="Сохранить исходник", exact=True).click()
    expect(page.get_by_label("Исходный текст", exact=True)).to_have_value(document["source_text"])
    import_id = page.url.split("draft=", 1)[1]
    page.get_by_role("button", name="Разобрать с Коучем", exact=True).click()
    expect(page.get_by_role("region", name="Диалог о программе")).to_contain_text(
        "Оставить бассейн 25 м или выбрать 50 м?"
    )
    expect(page.get_by_role("region", name="Структура программы").get_by_role("article")).to_have_count(3)
    assert api_get(web_stack, "/api/swim-programs")["items"] == []
    page.get_by_label("Запрос Коучу", exact=True).fill("Первую тренировку в бассейне 50 м")
    with page.expect_request(re.compile(r"/api/coach/swim-import(?:\?|$)")) as follow_up_request:
        page.get_by_role("button", name="Отправить Коучу", exact=True).click()
    assert follow_up_request.value.post_data_json["intent"] == "dialogue"
    expect(page.get_by_role("article", name="Example one", exact=True)).to_contain_text("Бассейн · 50 м")
    draft = api_get(web_stack, f"/api/swim-imports/{import_id}")
    assert draft["revision"] == 2 and draft["actor"] == "coach"
    assert draft["source_text"] == document["source_text"]
    page.get_by_role("button", name="Подготовить предпросмотр", exact=True).click()
    preview = page.get_by_role("region", name="Предпросмотр сохранения", exact=True)
    expect(preview).to_be_visible()
    expect(preview.get_by_role("article")).to_have_count(3)
    expect(preview).to_contain_text(re.compile(r"6\s?100\s?м"))
    assert api_get(web_stack, "/api/swim-programs")["items"] == []
    page.get_by_role("button", name="Подтвердить сохранение программы", exact=True).click()
    expect(page.get_by_role("status").filter(has_text="Сохранённая версия 1")).to_be_visible()
    expect(page).to_have_url(re.compile(r"program=.*revision=1"))
    saved = api_get(web_stack, f"/api/swim-programs/{draft['program_id']}/versions/1")
    assert saved["document"] == draft["document"]
    assert saved["summary"]["distance_meters"] == 6100
    ai_calls = []

    def forbid_ai(route):
        ai_calls.append(route.request.url)
        route.abort()

    page.route("**/api/coach/swim-import*", forbid_ai)
    try:
        page.reload()
        expect(page.get_by_role("status").filter(has_text="Сохранённая версия 1")).to_be_visible()
        expect(page.get_by_label("Исходный текст", exact=True)).to_have_value(document["source_text"])
        page.get_by_role("link", name="Все программы", exact=True).click()
        page.get_by_role("region", name="Сохранённые программы").get_by_role("link", name=document["title"], exact=True).click()
        expect(page.get_by_role("status").filter(has_text="Сохранённая версия 1")).to_be_visible()
        assert ai_calls == []
        expect(page.locator("body")).not_to_contain_text("UNTRUSTED_COMPLETION_CANARY")
        assert not [error for error in web_stack.js_errors if error.startswith("pageerror:") or "hydration" in error.lower()]
    finally:
        page.unroute("**/api/coach/swim-import*", forbid_ai)


def test_unparsed_coach_answer_keeps_parse_intent(web_stack):
    page = web_stack.page
    document = exact_program_v2()
    raw = api_post(web_stack, "/api/swim-imports", {
        "source_text": document["source_text"], "request_id": str(uuid4()),
    })
    page.goto(web_stack.web_base + f"/coach/swim?draft={raw['import_id']}")
    page.get_by_label("Запрос Коучу", exact=True).fill("25 метров")
    with page.expect_request(re.compile(r"/api/coach/swim-import(?:\?|$)")) as reply_request:
        page.get_by_role("button", name="Отправить Коучу", exact=True).click()
    assert reply_request.value.post_data_json["intent"] == "parse"
    expect(page.get_by_role("region", name="Структура программы").get_by_role("article")).to_have_count(3)


def test_expired_preview_refuses_then_requires_fresh_human_confirmation(web_stack):
    page = web_stack.page
    draft = seeded_draft(web_stack, exact_program_v2())
    page.goto(web_stack.web_base + f"/coach/swim?draft={draft['import_id']}")
    with page.expect_response(re.compile(r"/api/swim-imports/.*/preview")) as response:
        page.get_by_role("button", name="Подготовить предпросмотр", exact=True).click()
    preview_id = response.value.json()["preview_id"]
    api_post(web_stack, f"/_e2e/swim-previews/{preview_id}/expire", {})
    page.get_by_role("button", name="Подтвердить сохранение программы", exact=True).click()
    expect(page.get_by_role("alert").filter(has_text="Срок предпросмотра истёк")).to_be_visible()
    assert not any(item["program_id"] == draft["program_id"] for item in api_get(web_stack, "/api/swim-programs")["items"])
    page.get_by_role("button", name="Вернуться к черновику", exact=True).click()
    with page.expect_response(re.compile(r"/api/swim-imports/.*/preview")) as response:
        page.get_by_role("button", name="Подготовить предпросмотр", exact=True).click()
    assert response.value.json()["preview_id"] != preview_id
    page.get_by_role("button", name="Подтвердить сохранение программы", exact=True).click()
    expect(page.get_by_role("status").filter(has_text="Сохранённая версия 1")).to_be_visible()


def test_unavailable_turn_readback_blocks_preview_until_actual_draft_read(web_stack):
    page = web_stack.page
    raw = api_post(web_stack, "/api/swim-imports", {"source_text": exact_program_v2()["source_text"], "request_id": "45ee288d-fe14-4160-9296-77cfdfddaa41"})
    page.goto(web_stack.web_base + f"/coach/swim?draft={raw['import_id']}")
    expect(page.get_by_label("Исходный текст", exact=True)).to_have_value(raw["source_text"])
    fail_read = {"once": False}

    def unavailable_reply(route):
        response = route.fetch()
        frames = []
        for line in response.text().splitlines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            if event["type"] in ("swim_import", "done"):
                event["readback_status"] = "unavailable"
            if event["type"] == "swim_import":
                event.update(status="error", code="swim_import_storage_unavailable")
            if event["type"] == "token":
                event["content"] = "Не удалось прочитать актуальный черновик."
            frames.append("data: " + json.dumps(event, ensure_ascii=False) + "\n\n")
        fail_read["once"] = True
        route.fulfill(status=200, content_type="text/event-stream", body="".join(frames))

    def fail_current_once(route):
        if route.request.method == "GET" and fail_read["once"]:
            fail_read["once"] = False
            route.abort()
        else:
            route.continue_()

    page.route("**/api/coach/swim-import*", unavailable_reply)
    page.route(f"**/api/swim-imports/{raw['import_id']}?*", fail_current_once)
    try:
        page.get_by_role("button", name="Разобрать с Коучем", exact=True).click()
        expect(page.get_by_role("alert").filter(has_text="Повторите чтение перед продолжением")).to_be_visible()
        expect(page.get_by_role("button", name="Подготовить предпросмотр", exact=True)).to_be_disabled()
        page.get_by_role("button", name="Обновить черновик", exact=True).click()
        expect(page.get_by_role("region", name="Структура программы").get_by_role("article")).to_have_count(3)
        expect(page.get_by_role("button", name="Подготовить предпросмотр", exact=True)).to_be_enabled()
        assert api_get(web_stack, f"/api/swim-imports/{raw['import_id']}")["revision"] == 1
    finally:
        page.unroute("**/api/coach/swim-import*", unavailable_reply)
        page.unroute(f"**/api/swim-imports/{raw['import_id']}?*", fail_current_once)


def test_coach_cues_visible_in_draft_preview_and_saved_version(web_stack):
    from pathlib import Path
    import os
    from uuid import uuid4

    from tests.smoke._swim_import_fixtures import CUE_SOURCE, EFFORT_CUE, PACE_CUE

    page = web_stack.page
    raw = api_post(web_stack, "/api/swim-imports", {
        "source_text": CUE_SOURCE, "request_id": str(uuid4()),
    })
    page.goto(f"{web_stack.web_base}/coach/swim?draft={raw['import_id']}")
    page.get_by_role("button", name="Разобрать с Коучем", exact=True).click()

    def check_cues(region):
        article = region.get_by_role("article", name="Бассейн с серией")
        article.get_by_text("6×75 м", exact=True).click()
        expect(article.get_by_text(EFFORT_CUE)).to_be_visible()
        expect(article.get_by_text(PACE_CUE)).to_be_visible()
        expect(article).to_contain_text("20 с отдыха")
        return article

    check_cues(page.get_by_role("region", name="Структура программы"))
    assert not any(
        item["program_id"] == raw["program_id"]
        for item in api_get(web_stack, "/api/swim-programs")["items"]
    )
    page.get_by_role("button", name="Подготовить предпросмотр").click()
    preview = check_cues(page.get_by_role("region", name="Предпросмотр сохранения"))
    if evidence := os.environ.get("AI_TRAINER_SWIM_CUE_EVIDENCE"):
        preview.screenshot(path=Path(evidence))
    page.get_by_role("button", name="Подтвердить сохранение программы").click()
    expect(page.get_by_role("status").filter(has_text="Сохранённая версия 1")).to_be_visible()
    page.reload()
    check_cues(page.get_by_role("region", name="Структура программы"))
    saved = api_get(web_stack, f"/api/swim-programs/{raw['program_id']}/versions/1")
    assert saved["document"]["source_text"] == CUE_SOURCE
    series = saved["document"]["workouts"][0]["steps"][0]
    assert series["instructions"].rstrip(".") == EFFORT_CUE
    assert series["steps"][1]["instructions"] == PACE_CUE
    assert series["steps"][0]["instructions"] == ""


@pytest.mark.parametrize("answer, total", [
    ("Один раз после всех кругов.", 6800),
    ("Один раз как заминка в конце", 6800),
    ("В каждом круге.", 7100),
])
def test_round_answer_survives_repeat_or_change_of_topic(web_stack, answer, total):
    page = web_stack.page
    programs = api_get(web_stack, "/api/swim-programs")["items"]
    original = api_post(web_stack, "/api/swim-imports", {
        "source_text": SERIES_WEEK, "request_id": str(uuid4()),
    })
    path = "/api/swim-imports/" + original["import_id"]
    page.goto(web_stack.web_base + "/coach/swim?draft=" + original["import_id"])
    dialogue = page.get_by_role("region", name="Диалог о программе")
    dialogue.get_by_role("button", name="Разобрать с Коучем").click()
    question = dialogue.get_by_text("в каждом круге или один раз после всех кругов?")
    expect(question).to_have_count(1)

    def send(message):
        dialogue.get_by_label("Запрос Коучу").fill(message)
        dialogue.get_by_role("button", name="Отправить Коучу").click()

    send(answer)
    if answer != "Один раз после всех кругов.":
        expect(dialogue).to_contain_text("Сколько выдохов между сотнями")
        assert api_get(web_stack, path) == original
        send("Три выдоха в воду.")
    preview = page.get_by_role("button", name="Подготовить предпросмотр")
    expect(preview).to_be_enabled()
    expect(question).to_have_count(1)
    current = api_get(web_stack, path)
    assert current["revision"] == 1 and current["source_text"] == SERIES_WEEK
    assert current["summary"]["distance_meters"] == total
    assert current["summary"]["source_gaps"] == []
    preview.click()
    expect(page.get_by_role("region", name="Предпросмотр сохранения")).to_be_visible()
    assert api_get(web_stack, "/api/swim-programs")["items"] == programs


@pytest.mark.parametrize("reparse", [False, True])
def test_clarifications_reach_the_correct_series(web_stack, reparse):
    from tests.e2e import swim_clarification_scenario as scenario
    from tests.smoke._swim_import_fixtures import flat_series_week

    page = web_stack.page
    programs = api_get(web_stack, "/api/swim-programs")["items"]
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

    expect(panel).to_contain_text(scenario.BREATHING)
    reply(scenario.INSTRUCTION)
    expect(panel).to_contain_text(scenario.ROUNDS)
    reply(scenario.COOLDOWN)
    expect(panel).to_contain_text(scenario.REST)
    if reparse:
        with page.expect_response(re.compile(r"/reparse(?:\?|$)")) as response:
            reply(scenario.OMIT)
        expect(panel.get_by_role("region", name="Новый разбор")).to_contain_text(re.compile(r"6\s?800\s?м"))
        result = response.value.json()
        panel.get_by_role("button", name="Отмена").click()
        expect(panel).not_to_be_visible()
        assert api_get(web_stack, path) == original
    else:
        reply(scenario.INCLUDE)
        preview = page.get_by_role("button", name="Подготовить предпросмотр")
        expect(preview).to_be_enabled()
        expect(panel.get_by_text(scenario.BREATHING)).to_have_count(1)
        result = api_get(web_stack, path)
        assert result["revision"] == 1
        preview.click()
        expect(page.get_by_role("region", name="Предпросмотр сохранения")).to_be_visible()

    assert result["summary"]["distance_meters"] == 6800
    assert result["summary"]["source_gaps"] == []
    one, two, three = result["document"]["workouts"]
    assert one["steps"][-1]["quantity"]["meters"] == 100
    series = two["steps"][2]
    assert series["repeat"]["count"]["minimum"] == 12
    assert series["last_rest"] == ("omit" if reparse else "include")
    assert series["steps"][-1]["breaths"]["minimum"] == 3
    assert not any(w["node_id"] == series["id"] for w in result["summary"]["warnings"])
    long_set = three["steps"][-1]
    assert long_set["last_rest"] == "unspecified"
    assert long_set["repeat"]["count"]["minimum"] == 4
    assert long_set["steps"][0]["quantity"]["meters"] == 400
    assert "Нечётные 150м" in long_set["instructions"] and "Чётные 125м" in long_set["instructions"]
    assert api_get(web_stack, "/api/swim-programs")["items"] == programs
