"""Calendar delivery through the actual API with an owned Intervals double."""

from datetime import date, timedelta
import os
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect
import pytest

from data.database import Database
from data.swim_program_store import confirm_preview
from models.planning_checkpoints import build_planning_checkpoint
from models.swim_import import CaptureSource, ParseDraft, PrepareDraft
from services import swim_imports
from tests.planning_fixtures import seed_checkpoint
from tests.smoke._planning_cycle_regressions import plan
from tests.smoke._swim_import_fixtures import exact_program_v2

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("web_stack", ["swim_native"], indirect=True)
@pytest.mark.parametrize(("width", "theme"), [(390, "dark"), (1280, "light")])
def test_calendar_preview_confirm_and_receipt_reload(web_stack, width, theme):
    api = web_stack.api_base
    web = web_stack.web_base
    context = web_stack.page.context.browser.new_context(viewport={"width": width, "height": 900})
    context.add_init_script(f"window.localStorage.setItem('theme', '{theme}');")
    page = context.new_page()
    try:
        db = Database(str(web_stack.tmp_dir / "e2e.db"))
        db.clear_all_data()
        today = page.request.get(f"{api}/api/planning/cycles/current").json()["athlete_day"]
        seed_checkpoint(db, build_planning_checkpoint(plan(date.fromisoformat(today))))
        document = exact_program_v2()
        captured = swim_imports.capture_source(
            db, CaptureSource(source_text=document["source_text"], request_id=str(uuid4())),
        )
        import_id = captured["import_id"]
        draft = swim_imports.parse_draft(db, import_id, ParseDraft(
            request_id=str(uuid4()), expected_revision=captured["revision"],
            content={key: document[key] for key in ("title", "source_spans", "workouts")},
        ), actor="user")
        prepared = swim_imports.prepare_preview(db, import_id, PrepareDraft(
            request_id=str(uuid4()), draft_revision=draft["revision"], base_library_revision=0,
        ))
        saved = confirm_preview(db, prepared["preview_id"])
        root = f"{api}/api/planning/swim-calendar"
        result = page.request.post(f"{root}/preview", data={
            "request_id": str(uuid4()),
            "expected_checkpoint_id": db.get_current_planning_checkpoint()["id"],
            "operation": {"kind": "place", "program_id": saved["program_id"],
                          "program_revision": saved["revision"], "dates": {"one": today}},
        })
        assert result.ok, result.text()
        reviewed = result.json()
        result = page.request.post(f"{root}/confirm", data={"preview_id": reviewed["preview_id"], "confirm": True})
        assert result.ok, result.text()
        assignment_id = reviewed["changes"][0]["after"]["assignment_id"]
        starting_count = page.request.get(f"{api}/_e2e/swim-delivery-state").json()["creates"]

        page.goto(f"{web}/planning/swim")
        assert page.evaluate("document.documentElement.classList.contains('dark')") == (theme == "dark")
        open_delivery = page.get_by_role("button", name="Доставка на Garmin: Example one", exact=True)
        open_delivery.click()
        panel = page.get_by_role("region", name="Доставка на Garmin", exact=True)
        expect(panel.get_by_role("heading", name="Доставка на Garmin", exact=True)).to_be_focused()
        panel.get_by_role("button", name="Проверить отправку", exact=True).click()
        expect(panel.get_by_role("heading", name="Предпросмотр отправки", exact=True)).to_be_focused()
        expect(panel).to_contain_text(f"{today} · бассейн 25 м · 2200 м")
        expect(panel.get_by_role("list", name="Шаги для Intervals.icu")).to_contain_text("Отдых 50 с")
        expect(panel.get_by_role("list", name="Шаги для Intervals.icu")).to_contain_text("Отдых по Lap")
        assert page.request.get(f"{api}/_e2e/swim-delivery-state").json()["creates"] == starting_count
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        evidence = os.environ.get("AI_TRAINER_SWIM_DELIVERY_EVIDENCE")
        if evidence:
            evidence_dir = Path(evidence)
            evidence_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=evidence_dir / f"swim-delivery-preview-{theme}-{width}.png", full_page=True)
        panel.get_by_role("button", name="Подтвердить отправку в Intervals.icu", exact=True).click()
        expect(panel).to_contain_text("Тренировка сверена в Intervals.icu")
        expect(panel).to_contain_text("Проверьте получение и шаги на Garmin FR255")
        if evidence:
            page.screenshot(path=evidence_dir / f"swim-delivery-receipt-{theme}-{width}.png", full_page=True)
        panel.get_by_role("button", name="Закрыть доставку", exact=True).click()
        expect(open_delivery).to_be_focused()
        tomorrow = (date.fromisoformat(today) + timedelta(days=1)).isoformat()

        def show_next_day(route):
            response = route.fetch()
            route.fulfill(response=response, json={**response.json(), "athlete_day": tomorrow})

        page.route("**/api/planning/cycles/current", show_next_day)
        page.reload()
        open_delivery.click(timeout=6000)
        expect(panel).to_contain_text("Тренировка сверена в Intervals.icu")
        assert page.request.get(f"{api}/_e2e/swim-delivery-state").json()["creates"] == starting_count + 1
        receipt = page.request.get(f"{root}/delivery", params={"assignment_id": assignment_id}).json()["receipt"]
        assert receipt["device_verified"] is False
    finally:
        context.close()


@pytest.mark.parametrize("web_stack", ["swim_native"], indirect=True)
@pytest.mark.parametrize("open_rests", [False, True], ids=["timed", "lap"])
def test_garmin_direct_shows_groups_and_retains_calendar_receipt(web_stack, open_rests):
    from data.swim_program_store import create_preview
    from services.activity_ingest import normalize_provider_activity
    from tests.swim_delivery_fixtures import garmin_repeat_program

    api = web_stack.api_base
    context = web_stack.page.context.browser.new_context(viewport={"width": 390, "height": 900})
    page = context.new_page()
    try:
        db = Database(str(web_stack.tmp_dir / "e2e.db"))
        db.clear_all_data()
        today = page.request.get(f"{api}/api/planning/cycles/current").json()["athlete_day"]
        seed_checkpoint(db, build_planning_checkpoint(plan(date.fromisoformat(today))))
        draft = create_preview(db, garmin_repeat_program(open_rests=open_rests), base_revision=0)
        program = confirm_preview(db, draft["preview_id"])
        root = f"{api}/api/planning/swim-calendar"
        response = page.request.post(f"{root}/preview", data={
            "request_id": str(uuid4()), "expected_checkpoint_id": db.get_current_planning_checkpoint()["id"],
            "operation": {"kind": "place", "program_id": program["program_id"],
                          "program_revision": program["revision"], "dates": {"one": today}},
        })
        assert response.ok, response.text()
        reviewed = response.json()
        response = page.request.post(f"{root}/confirm", data={"preview_id": reviewed["preview_id"], "confirm": True})
        assert response.ok, response.text()
        state = f"{api}/_e2e/garmin-swim-delivery-state"
        start = page.request.get(state).json()["creates"]
        page.goto(f"{web_stack.web_base}/planning/swim")
        panel = page.get_by_role("region", name="Прямая отправка в Garmin", exact=True)
        open_delivery = page.get_by_role("button", name="Доставка на Garmin: Example one", exact=True)
        open_delivery.click()
        panel.get_by_role("button", name="Предпросмотр прямой отправки").click()
        expect(panel.get_by_role("heading", name="Предпросмотр Garmin")).to_be_focused()
        expect(panel).to_contain_text(f"{today} · бассейн 25 м · 75 м · версия 1")
        expect(panel.get_by_role("list", name="Группы и шаги Garmin")).to_contain_text("2 × · после последнего повтора отдыха не будет")
        expect(panel).to_contain_text("25 м · упражнение · ласты")
        expect(panel).to_contain_text("Отдых 30 с")
        if open_rests:
            expect(panel.get_by_text("Отдых по LAP", exact=True)).to_have_count(2)
            expect(panel).to_contain_text("Паузы по LAP · 2")
            expect(panel).to_contain_text("Паузы по таймеру · 1 · всего 30 с")
            expect(panel).to_contain_text("Выдохи 3")
        assert page.request.get(state).json()["creates"] == start
        evidence = os.environ.get("AI_TRAINER_SWIM_DELIVERY_EVIDENCE")
        if evidence:
            evidence_dir = Path(evidence)
            evidence_dir.mkdir(parents=True, exist_ok=True)
            if open_rests:
                panel.screenshot(path=evidence_dir / "garmin-direct-lap-preview.png")
            else:
                page.screenshot(path=evidence_dir / "garmin-direct-preview.png", full_page=True)
        panel.get_by_role("button", name="Подтвердить отправку в Garmin").click()
        expect(panel).to_contain_text("Назначение в календаре Garmin не подтверждено")
        panel.get_by_role("button", name="Сверить результат Garmin").click()
        expect(panel).to_contain_text(f"Назначение в календаре Garmin сверено на {today}")
        expect(panel).to_contain_text("Синхронизация с часами проверяется отдельно")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.reload()
        open_delivery.click()
        expect(panel.get_by_role("link", name="Открыть тренировку в Garmin")).to_have_attribute(
            "href", "https://connect.garmin.com/app/workout/123?workoutType=swimming",
        )
        assert page.request.get(state).json()["creates"] == start + 1
        if open_rests:
            target_day = (date.fromisoformat(today) + timedelta(days=1)).isoformat()
            move = page.get_by_role("button", name="Перенести: Example one", exact=True)
            review = page.get_by_role("region", name="Предпросмотр календаря", exact=True)

            def preview_move():
                move.click()
                page.get_by_label("Новая дата", exact=True).fill(target_day)
                page.get_by_role("button", name="Проверить перенос", exact=True).click()

            preview_move()
            expect(review).to_contain_text("Автоматический перенос в Garmin Connect недоступен.")
            expect(review).to_contain_text(today)
            expect(review).to_contain_text(target_day)
            expect(review.get_by_role("link", name="Открыть календарь Garmin Connect")).to_have_attribute(
                "href", "https://connect.garmin.com/modern/calendar",
            )
            if screenshot := os.environ.get("AI_TRAINER_GARMIN_MOVE_SCREENSHOT"):
                review.screenshot(path=screenshot)
            review.get_by_role("button", name="Вернуться к правкам").click()
            assert page.request.get(root).json()["assignments"][0]["date"] == today
            assert page.request.get(state).json()["creates"] == start + 1

            preview_move()
            review.get_by_role("button", name="Перенести только в плане").click()
            expect(page.get_by_role("status").filter(has_text="Календарь обновлён")).to_be_visible()
            page.reload()
            open_delivery.click()
            expect(panel).to_contain_text(f"Текущее назначение: Example one · версия 1 · {target_day}")
            expect(panel).to_contain_text(f"Ранее отправлено: Example one · версия 1 · {today}")
            expect(panel.get_by_role("link", name="Открыть календарь Garmin Connect")).to_be_visible()
            expect(panel).to_contain_text("Дата в Garmin ещё не сверена")
            manual = f"{api}/_e2e/garmin-swim-manual-date"
            assert page.request.post(manual, params={"day": today}).ok
            assert page.request.get(state).json()["date_reads"] == 0
            panel.get_by_role("button", name="Сверить с Garmin").click()
            expect(panel).to_contain_text(f"Назначение в Garmin Connect осталось на {today}")
            assert page.request.get(state).json()["date_reads"] == 2
            assert page.request.post(manual, params={"day": target_day}).ok
            panel.get_by_role("button", name="Сверить с Garmin").click()
            expect(panel).to_contain_text(f"Дата подтверждена в Garmin Connect: {target_day}")
            assert page.request.get(state).json()["date_reads"] == 2
            if screenshot := os.environ.get("AI_TRAINER_GARMIN_VERIFY_DATE_SCREENSHOT"):
                panel.screenshot(path=screenshot)
            page.reload()
            open_delivery.click()
            expect(panel).to_contain_text("Дата в Garmin ещё не сверена")
            assert page.request.get(state).json() == {"creates": start + 1, "date_reads": 2}
            return

        replacement = garmin_repeat_program()
        replacement["workouts"][0]["steps"][-1]["distance_meters"] = 50
        version = confirm_preview(db, create_preview(db, replacement, base_revision=1)["preview_id"])
        assignment_id = reviewed["changes"][0]["after"]["assignment_id"]
        response = page.request.post(f"{root}/preview", data={
            "request_id": str(uuid4()), "expected_checkpoint_id": db.get_current_planning_checkpoint()["id"],
            "operation": {"kind": "substitute", "assignment_id": assignment_id,
                          "program_id": version["program_id"], "program_revision": 2, "workout_id": "one"},
        })
        assert response.ok, response.text()
        response = page.request.post(f"{root}/confirm", data={
            "preview_id": response.json()["preview_id"], "confirm": True,
        })
        assert response.ok, response.text()
        status = page.request.get(f"{root}/garmin-delivery", params={"assignment_id": assignment_id})
        assert status.ok, status.text()
        assert status.json()["previous_delivery"] == {"program_revision": 1, "name": "Example one"}
        for _ in range(2):
            page.reload()
            open_delivery.click()
            expect(panel).to_contain_text(f"Текущее назначение: Example one · версия 2 · {today}")
            expect(panel).to_contain_text(f"Ранее отправлено: Example one · версия 1 · {today}")
            expect(panel).to_contain_text("Текущее назначение ещё не отправлено в Garmin")
            expect(panel.get_by_role("link", name="Открыть предыдущую тренировку в Garmin")).to_have_attribute(
                "href", "https://connect.garmin.com/app/workout/123?workoutType=swimming",
            )
            expect(panel.get_by_role("button", name="Предпросмотр прямой отправки")).to_have_count(0)
        if evidence:
            panel.screenshot(path=evidence_dir / "garmin-previous-delivery.png")
        assert page.request.get(state).json()["creates"] == start + 1

        activity = normalize_provider_activity({
            "activity_id": "987654", "date": today, "sport": "lap_swimming",
            "duration_minutes": 2.5, "distance_km": 0.1, "tss": 71,
        }, "garmin")
        db.write_provider_activity(activity.canonical, activity.link(), primary_source="garmin")
        held_series = []
        page.route("**/api/activities/987654/swim-series*", lambda route: held_series.append(route))
        page.goto(f"{web_stack.web_base}/activities")
        page.get_by_role("row").filter(has=page.get_by_text("71", exact=True)).click()
        sync_status = page.get_by_role("status").filter(has_text="Сверяем серии с Garmin")
        expect(sync_status).to_be_visible()
        expect(page.get_by_text("Загружаем интервалы…", exact=True)).to_have_count(0)
        expect(page.get_by_text("Структура тренировки", exact=True)).to_be_visible()
        assert len(held_series) == 1
        if screenshot := os.environ.get("AI_TRAINER_GARMIN_SERIES_LOADING_SCREENSHOT"):
            page.screenshot(path=screenshot)
        held_series[0].continue_()
        fact = page.get_by_role("region", name="Серии по заданию тренера")
        expect(fact).to_contain_text("Круги Garmin")
        expect(fact).to_contain_text("Сопоставлено 2 из 3 отрезков")
        fact.get_by_text("Темп, отрезки и отдых", exact=True).click()
        partial = fact.get_by_text("Записано 50 м · план 25 м", exact=True)
        expect(partial).to_be_visible()
        expect(partial.locator("..")).not_to_contain_text("Темп")
        if screenshot := os.environ.get("AI_TRAINER_GARMIN_FACT_SCREENSHOT"):
            partial.scroll_into_view_if_needed()
            page.screenshot(path=screenshot)
    finally:
        context.close()


@pytest.mark.parametrize("web_stack", ["swim_native"], indirect=True)
def test_garmin_card_keeps_blocks_and_shows_skipped_round(web_stack):
    from data.swim_program_store import create_preview
    from services.activity_ingest import normalize_provider_activity
    from tests.swim_delivery_fixtures import garmin_flat_rounds_program

    page = web_stack.page.context.browser.new_page()
    root = f"{web_stack.api_base}/api/planning/swim-calendar"
    today = page.request.get(f"{web_stack.api_base}/api/planning/cycles/current").json()["athlete_day"]
    db = Database(str(web_stack.tmp_dir / "e2e.db"))
    db.clear_all_data()
    seed_checkpoint(db, build_planning_checkpoint(plan(date.fromisoformat(today))))
    program = confirm_preview(db, create_preview(db, garmin_flat_rounds_program(), base_revision=0)["preview_id"])

    def post(path, payload):
        response = page.request.post(f"{root}/{path}", data=payload)
        assert response.ok, response.text()
        return response.json()

    placement = post("preview", {
        "request_id": str(uuid4()), "expected_checkpoint_id": db.get_current_planning_checkpoint()["id"],
        "operation": {"kind": "place", "program_id": program["program_id"],
                      "program_revision": program["revision"], "dates": {"one": today}},
    })
    post("confirm", {"preview_id": placement["preview_id"], "confirm": True})
    delivery = post("garmin-delivery/preview", {
        "request_id": str(uuid4()), "expected_checkpoint_id": db.get_current_planning_checkpoint()["id"],
        "assignment_id": placement["changes"][0]["after"]["assignment_id"],
    })
    assert post("garmin-delivery/confirm", {
        "preview_id": delivery["preview_id"], "confirm": True,
    })["workout_verified"] is True

    activity = normalize_provider_activity({
        "activity_id": "987655", "date": today, "sport": "lap_swimming",
        "duration_minutes": 21, "distance_km": 1.05, "tss": 32,
    }, "garmin")
    db.write_provider_activity(activity.canonical, activity.link(), primary_source="garmin")
    page.goto(f"{web_stack.web_base}/activities/987655")

    fact = page.get_by_role("region", name="Серии по заданию тренера")
    expect(fact).to_contain_text("3 блока выполнены полностью, 1 — частично")
    expect(fact).not_to_contain_text("Сопоставлено 3 из 4 отрезков")
    expect(fact.get_by_text("Основной блок · 2 из 3 кругов выполнено, третий пропущен")).to_be_visible()
    expect(fact).not_to_contain_text("Для части тренировки данных не хватило")
    fact.get_by_text("Темп, отрезки и отдых", exact=True).click()
    expect(fact).to_contain_text("Записано 500 м · план 750 м")
    for title in ("Разминка · 400 м", "Свободно · 50 м", "Заминка · 100 м"):
        block = fact.get_by_text(title, exact=True).locator("..")
        expect(block).to_contain_text("Плавание")
        expect(block).not_to_contain_text("Факт недоступен")
    rounds = fact.get_by_role("list", name="Записанные круги")
    expect(rounds.get_by_role("list", name="Отрезки круга")).to_have_count(2)
    for round_ in rounds.get_by_role("list", name="Отрезки круга").all():
        for distance in (150, 75, 25):
            expect(round_).to_contain_text(f"{distance} м")
    expect(rounds.get_by_text("Круг 3 · Пропущен", exact=True)).to_be_visible()
    if screenshot := os.environ.get("AI_TRAINER_GARMIN_PARTIAL_ROUNDS_SCREENSHOT"):
        fact.screenshot(path=screenshot)

    series_url = f"{web_stack.api_base}/api/activities/987655/swim-series"
    unknown = page.request.get(series_url).json()
    unknown["swim_series_fact"]["steps"][2]["recorded_series"]["rounds"][2]["status"] = "unknown"
    page.route("**/api/activities/987655/swim-series*", lambda route: route.fulfill(json=unknown))
    page.reload()
    expect(fact).to_contain_text("Сопоставлено 3 из 4 отрезков")
    expect(fact).not_to_contain_text("1 — частично")
    expect(fact).to_contain_text("Для части тренировки данных не хватило")
    page.close()


@pytest.mark.parametrize("web_stack", ["swim_native"], indirect=True)
@pytest.mark.parametrize("policy", ["omit", "include", "stale"])
def test_garmin_last_rest_opens_exact_series_and_previews_choice(web_stack, policy, request):
    from copy import deepcopy
    from tests.smoke._swim_import_fixtures import meters

    api, web = web_stack.api_base, web_stack.web_base
    context = web_stack.page.context.browser.new_context()
    request.addfinalizer(context.close)
    page = context.new_page()

    def post(path, payload):
        response = page.request.post(f"{api}{path}", data=payload)
        assert response.ok, response.text()
        return response.json()

    db = Database(str(web_stack.tmp_dir / "e2e.db"))
    db.clear_all_data()
    today = page.request.get(f"{api}/api/planning/cycles/current").json()["athlete_day"]
    seed_checkpoint(db, build_planning_checkpoint(plan(date.fromisoformat(today))))
    source = "Синтетика. Две серии 20×50 м, во второй после отрезков три выдоха."
    captured = post("/api/swim-imports", {"source_text": source, "request_id": str(uuid4())})
    draft_path = f"/api/swim-imports/{captured['import_id']}"
    target = {
        "kind": "group", "id": "second-repeat", "name": "20×50 м",
        "repeat": {"kind": "count", "count": {"minimum": 20, "maximum": 20}},
        "steps": [
            meters("work-second", 50),
            {"kind": "rest", "id": "rest-second", "mode": "open",
             "breaths": {"minimum": 3, "maximum": 3}, "instructions": "Спокойно"},
        ],
    }
    other = deepcopy(target)
    other.update(id="first-repeat", last_rest="include")
    other["steps"] = [meters("work-first", 50), {
        "kind": "rest", "id": "rest-first", "mode": "fixed",
        "seconds": {"minimum": 10, "maximum": 10},
    }]
    draft = post(f"{draft_path}/parse", {
        "request_id": str(uuid4()), "expected_revision": captured["revision"],
        "content": {
            "title": "Синтетическая неделя", "source_spans": [{"start": 0, "end": len(source)}],
            "workouts": [{"id": "one", "title": "Задание 1", "environment": "pool",
                          "pool_length_meters": 25, "steps": [other, target]}],
        },
    })
    library = post(f"{draft_path}/preview", {
        "request_id": str(uuid4()), "draft_revision": draft["revision"], "base_library_revision": 0,
    })
    saved = post("/api/swim-programs/confirm", {"preview_id": library["preview_id"], "confirm": True})
    root = "/api/planning/swim-calendar"
    place = post(f"{root}/preview", {
        "request_id": str(uuid4()), "expected_checkpoint_id": db.get_current_planning_checkpoint()["id"],
        "operation": {"kind": "place", "program_id": saved["program_id"],
                      "program_revision": 1, "dates": {"one": today}},
    })
    checkpoint = post(f"{root}/confirm", {"preview_id": place["preview_id"], "confirm": True})["checkpoint_id"]
    assignment = place["changes"][0]["after"]["assignment_id"]
    state_url = f"{api}/_e2e/garmin-swim-delivery-state"
    sent = page.request.get(state_url).json()["creates"]

    page.goto(f"{web}/planning/swim")
    page.get_by_role("button", name="Доставка на Garmin: Задание 1").click()
    panel = page.get_by_role("region", name="Прямая отправка в Garmin")
    panel.get_by_role("button", name="Предпросмотр прямой отправки").click()
    warning = panel.get_by_role("alert")
    expect(warning).to_contain_text("20×50 м")
    expect(warning).to_contain_text("серия 2")
    expect(warning).not_to_contain_text("second-repeat")
    settings = panel.get_by_role("link", name="Открыть настройки серии")
    if policy == "stale":
        post(f"{draft_path}/patch", {
            "request_id": str(uuid4()), "expected_revision": draft["revision"],
            "operation": {"op": "remove_node", "node_id": "second-repeat"},
        })
        settings.click()
        expect(page.get_by_role("alert").filter(has_text="Черновик изменился")).to_be_visible()
        expect(page.get_by_label("Отдых после последнего повтора", exact=True)).to_have_count(0)
        page.get_by_role("link", name="Открыть сохранённую версию 1").click()
        expect(page.get_by_role("region", name="Сохранённая версия")).to_contain_text("Сохранённая версия 1")
        page.goto(f"{web}/planning/swim")
        page.get_by_role("button", name="Доставка на Garmin: Задание 1").click()
        panel.get_by_role("button", name="Предпросмотр прямой отправки").click()
        expect(panel.get_by_role("link", name="Открыть сохранённую версию 1")).to_be_visible()
        expect(settings).to_have_count(0)
    else:
        evidence = os.environ.get("AI_TRAINER_SWIM_DELIVERY_EVIDENCE")
        if evidence and policy == "omit":
            Path(evidence).mkdir(parents=True, exist_ok=True)
            panel.screenshot(path=Path(evidence) / "garmin-last-rest-warning.png")
        settings.click()
        editor = page.get_by_role("region", name="Настройки серии", exact=True)
        expect(editor).to_contain_text("20×50 м")
        choice = editor.get_by_label("Отдых после последнего повтора", exact=True)
        expect(choice).to_be_focused()
        expect(choice).to_have_value("unspecified")
        expect(choice.locator("option")).to_have_text([
            "Не уточнён", "Также после последнего повтора", "Только между повторами",
        ])
        if evidence and policy == "omit":
            editor.screenshot(path=Path(evidence) / "garmin-last-rest-settings.png")
        assert page.request.get(f"{api}{draft_path}").json() == draft
        assert db.get_current_planning_checkpoint()["id"] == checkpoint

        choice.select_option(policy)
        editor.get_by_role("button", name="Применить правку").click()
        expect(editor).not_to_be_visible()
        changed = page.request.get(f"{api}{draft_path}").json()
        expected = deepcopy(draft["document"])
        expected["workouts"][0]["steps"][1]["last_rest"] = policy
        assert changed["document"] == expected
        page.get_by_role("button", name="Подготовить предпросмотр").click()
        page.get_by_role("button", name="Подтвердить сохранение программы").click()
        expect(page.get_by_role("region", name="Сохранённая версия")).to_contain_text("Сохранённая версия 2")

        substitute = post(f"{root}/preview", {
            "request_id": str(uuid4()), "expected_checkpoint_id": checkpoint,
            "operation": {"kind": "substitute", "assignment_id": assignment,
                          "program_id": saved["program_id"], "program_revision": 2, "workout_id": "one"},
        })
        post(f"{root}/confirm", {"preview_id": substitute["preview_id"], "confirm": True})
        page.goto(f"{web}/planning/swim")
        page.get_by_role("button", name="Доставка на Garmin: Задание 1").click()
        panel.get_by_role("button", name="Предпросмотр прямой отправки").click()
        groups = panel.get_by_role("list", name="Группы и шаги Garmin")
        expect(groups).to_contain_text("после последнего повтора будет отдых")
        if policy == "omit":
            expect(groups).to_contain_text("после последнего повтора отдыха не будет")
        else:
            expect(groups.get_by_text("после последнего повтора будет отдых", exact=True)).to_have_count(2)
        expect(panel).to_contain_text(f"Паузы по LAP · {19 if policy == 'omit' else 20}")
        expect(panel).to_contain_text("Спокойно")
        if evidence:
            panel.screenshot(path=Path(evidence) / f"garmin-last-rest-preview-{policy}.png")
    assert page.request.get(state_url).json()["creates"] == sent
