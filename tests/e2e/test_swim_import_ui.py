"""Swimming workspace acceptance against an owned API/DB, no paid AI calls."""

import json
import os
from pathlib import Path
import re
import urllib.request
from uuid import uuid4
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

SOURCE = "  🏊 Synthetic trainer source\n100 metres easy\nRest 60–70 seconds\n"


def api_post(web_stack, path, payload):
    request = urllib.request.Request(
        web_stack.api_base + path + ("&" if "?" in path else "?") + "demo=1",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


def _is_source_capture(response) -> bool:
    """The capture POST, never a concurrent list/detail GET on the same path."""
    return response.request.method == "POST" and re.search(
        r"/api/swim-imports(?:\?|$)", response.url
    ) is not None


def seeded_draft(web_stack, document, references=None):
    source = api_post(
        web_stack,
        "/api/swim-imports",
        {"source_text": document["source_text"], "request_id": str(uuid4())},
    )
    content = {key: document[key] for key in ("title", "source_spans", "workouts")}
    content["exercise_references"] = references or []
    return api_post(
        web_stack,
        f"/api/swim-imports/{source['import_id']}/parse",
        {"expected_revision": 0, "request_id": str(uuid4()), "content": content},
    )


def test_source_capture_and_reload_precede_any_ai_work(web_stack):
    page = web_stack.page
    calls = []

    def forbid_ai(route):
        calls.append(route.request.url)
        route.abort()

    page.route("**/api/coach/swim-import*", forbid_ai)
    try:
        page.goto(web_stack.web_base + "/coach")
        page.get_by_role("link", name="Программа тренера", exact=True).click()
        expect(
            page.get_by_role("heading", name="Программы плавания", exact=True)
        ).to_be_visible()
        page.get_by_label("Текст тренера", exact=True).fill(SOURCE)
        with page.expect_response(_is_source_capture) as response:
            page.get_by_role("button", name="Сохранить исходник", exact=True).click()
        assert response.value.status == 200, response.value.text()
        captured = response.value.json()
        assert captured["source_text"] == SOURCE and captured["revision"] == 0
        expect(page).to_have_url(
            re.compile(r"/coach/swim\?draft=" + captured["import_id"])
        )
        expect(page.get_by_label("Исходный текст", exact=True)).to_have_value(SOURCE)
        page.reload()
        expect(page.get_by_label("Исходный текст", exact=True)).to_have_value(SOURCE)
        expect(
            page.get_by_role("button", name="Разобрать с Коучем", exact=True)
        ).to_be_visible()
        expect(
            page.get_by_role("button", name="Создать структуру вручную", exact=True)
        ).to_be_visible()
        assert calls == []
    finally:
        page.unroute("**/api/coach/swim-import*", forbid_ai)


def test_source_capture_wait_ignores_a_delayed_list_response(web_stack):
    """A slower list GET must not satisfy the wait for the source-capture POST."""
    page = web_stack.page
    page.goto(web_stack.web_base + "/coach")
    page.get_by_role("link", name="Программа тренера", exact=True).click()
    expect(
        page.get_by_role("heading", name="Программы плавания", exact=True)
    ).to_be_visible()
    page.get_by_label("Текст тренера", exact=True).fill(SOURCE)
    client = page.context.new_cdp_session(page)
    client.send("Network.enable")
    client.send(
        "Network.emulateNetworkConditions",
        {"offline": False, "latency": 3000, "downloadThroughput": -1, "uploadThroughput": -1},
    )
    try:
        page.evaluate(
            "void fetch('/api/swim-imports?demo=1&probe=' + Date.now(), {cache: 'no-store'})"
        )
        with page.expect_response(_is_source_capture) as response:
            page.get_by_role("button", name="Сохранить исходник", exact=True).click()
        assert response.value.request.method == "POST"
        assert response.value.status == 200, response.value.text()
        captured = response.value.json()
        assert captured["source_text"] == SOURCE and captured["revision"] == 0
    finally:
        client.send(
            "Network.emulateNetworkConditions",
            {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1},
        )
        client.detach()


def test_program_summary_shows_all_workouts_from_server(web_stack):
    from tests.smoke._swim_import_fixtures import exact_program_v2

    document = exact_program_v2()
    draft = seeded_draft(web_stack, document)
    page = web_stack.page
    page.goto(web_stack.web_base + f"/coach/swim?draft={draft['import_id']}")
    summary = page.get_by_role("region", name="Объём программы", exact=True)
    expect(summary).to_contain_text(re.compile(r"6\s?100\s?м"))
    structure = page.get_by_role("region", name="Структура программы", exact=True)
    expect(structure.get_by_role("article")).to_have_count(3)
    for workout, metres in zip(document["workouts"], [2200, 2000, 1900]):
        card = structure.get_by_role("article", name=workout["title"], exact=True)
        expect(card).to_be_visible()
        expect(card).to_contain_text(
            re.compile(str(metres)[0] + r"\s?" + str(metres)[1:] + r"\s?м")
        )
        expect(card).to_contain_text("Бассейн")
    expect(page.get_by_label("Исходный текст", exact=True)).to_have_value(
        document["source_text"]
    )


def test_unknown_time_cycle_is_displayed_without_invented_metres(web_stack):
    from tests.smoke._swim_import_fixtures import rich_program

    draft = seeded_draft(web_stack, rich_program())
    assert draft["summary"]["distance_meters"] is None
    page = web_stack.page
    page.goto(web_stack.web_base + f"/coach/swim?draft={draft['import_id']}")
    summary = page.get_by_role("region", name="Объём программы", exact=True)
    expect(summary).to_contain_text("Полная дистанция неизвестна")
    expect(summary).to_contain_text(re.compile(r"1\s?000\s?м"))
    page.get_by_text("Timed cycle", exact=True).click()
    expect(page.get_by_text("Закончить текущий цикл", exact=True)).to_be_visible()
    expect(page.get_by_role("region", name="Структура программы")).to_contain_text(
        "175 м"
    )
    expect(page.get_by_role("region", name="Структура программы")).to_contain_text(
        "25 м"
    )


def test_lost_confirm_response_retries_exact_preview_once(web_stack):
    from tests.smoke._swim_import_fixtures import exact_program_v2

    draft = seeded_draft(web_stack, exact_program_v2())
    page = web_stack.page
    page.goto(web_stack.web_base + f"/coach/swim?draft={draft['import_id']}")
    page.get_by_role("button", name="Подготовить предпросмотр", exact=True).click()
    expect(page.get_by_role("region", name="Предпросмотр сохранения")).to_be_visible()
    attempts = []

    def lose_first_response(route):
        attempts.append(route.request.post_data_json)
        response = route.fetch()
        assert response.status == 200
        if len(attempts) == 1:
            route.abort()
        else:
            route.fulfill(response=response)

    page.route("**/api/swim-programs/confirm*", lose_first_response)
    try:
        page.get_by_role("button", name="Подтвердить сохранение программы", exact=True).click()
        expect(page.get_by_role("alert").filter(has_text="Результат сохранения")).to_be_visible()
        expect(page.get_by_role("region", name="Предпросмотр сохранения")).to_be_visible()
        page.get_by_role("button", name="Повторить подтверждение", exact=True).click()
        expect(page.get_by_role("status").filter(has_text="Сохранённая версия 1")).to_be_visible()
        assert attempts[0] == attempts[1]
        with urllib.request.urlopen(web_stack.api_base + f"/api/swim-programs/{draft['program_id']}?demo=1", timeout=30) as response:
            assert json.loads(response.read())["revision"] == 1
    finally:
        page.unroute("**/api/swim-programs/confirm*", lose_first_response)


def test_concurrent_draft_change_rejects_preview_and_preserves_source(web_stack):
    from tests.smoke._swim_import_fixtures import exact_program_v2

    draft = seeded_draft(web_stack, exact_program_v2())
    page = web_stack.page
    page.goto(web_stack.web_base + f"/coach/swim?draft={draft['import_id']}")
    page.get_by_role("button", name="Подготовить предпросмотр", exact=True).click()
    expect(page.get_by_role("region", name="Предпросмотр сохранения")).to_be_visible()
    api_post(web_stack, f"/api/swim-imports/{draft['import_id']}/patch", {
        "expected_revision": 1, "request_id": str(uuid4()),
        "operation": {"op": "set_title", "title": "Concurrent human correction"},
    })
    page.get_by_role("button", name="Подтвердить сохранение программы", exact=True).click()
    expect(page.get_by_role("alert").filter(has_text="Черновик изменился")).to_be_visible()
    page.get_by_role("button", name="Вернуться к черновику", exact=True).click()
    page.get_by_role("button", name="Обновить черновик", exact=True).click()
    expect(page.get_by_role("heading", name="Concurrent human correction", exact=True)).to_be_visible()
    expect(page.get_by_label("Исходный текст", exact=True)).to_have_value(draft["source_text"])
    with pytest.raises(urllib.error.HTTPError) as failed:
        urllib.request.urlopen(web_stack.api_base + f"/api/swim-programs/{draft['program_id']}?demo=1", timeout=30)
    assert failed.value.code == 404


def test_missing_native_provider_keeps_source_and_manual_action(web_stack):
    from tests.smoke._swim_import_fixtures import exact_program_v2

    raw = api_post(web_stack, "/api/swim-imports", {
        "source_text": exact_program_v2()["source_text"], "request_id": str(uuid4()),
    })
    page = web_stack.page
    page.goto(web_stack.web_base + f"/coach/swim?draft={raw['import_id']}")
    page.get_by_role("button", name="Разобрать с Коучем", exact=True).click()
    expect(page.get_by_role("alert").filter(has_text="структуру")).to_be_visible()
    expect(page.get_by_label("Исходный текст", exact=True)).to_have_value(raw["source_text"])
    expect(page.get_by_role("button", name="Создать структуру вручную", exact=True)).to_be_enabled()


def test_lost_capture_response_recovers_input_and_replays_same_source(web_stack):
    page = web_stack.page
    page.goto(web_stack.web_base + "/coach/swim")
    page.get_by_label("Текст тренера", exact=True).fill(SOURCE)
    attempts, retained = [], []

    def lose_once(route):
        if route.request.method != "POST":
            route.continue_()
            return
        attempts.append(route.request.post_data_json)
        response = route.fetch()
        retained.append(response.json()["import_id"])
        if len(attempts) == 1:
            route.abort()
        else:
            route.fulfill(response=response)

    page.route(re.compile(r".*/api/swim-imports(?:\?.*)?$"), lose_once)
    try:
        page.get_by_role("button", name="Сохранить исходник", exact=True).click()
        expect(page.get_by_role("alert").filter(has_text="Не удалось получить подтверждение")).to_be_visible()
        page.reload()
        expect(page.get_by_label("Текст тренера", exact=True)).to_have_value(SOURCE)
        page.get_by_role("button", name="Сохранить исходник", exact=True).click()
        expect(page.get_by_label("Исходный текст", exact=True)).to_have_value(SOURCE)
        assert attempts[0] == attempts[1] and retained[0] == retained[1]
        expect(page).to_have_url(re.compile(retained[0]))
    finally:
        page.unroute(re.compile(r".*/api/swim-imports(?:\?.*)?$"), lose_once)


def test_legacy_v1_saved_program_is_readable_without_ai_or_conversion(web_stack):
    from tests.smoke._swim_program_fixtures import example_program

    document = example_program()
    preview = api_post(web_stack, "/api/swim-programs/preview", {"document": document, "base_revision": 0})
    saved = api_post(web_stack, "/api/swim-programs/confirm", {"preview_id": preview["preview_id"], "confirm": True})
    assert saved["document"]["schema_version"] == 1
    page = web_stack.page
    ai_calls = []

    def forbid_ai(route):
        ai_calls.append(route.request.url)
        route.abort()

    page.route("**/api/coach/swim-import*", forbid_ai)
    try:
        page.goto(web_stack.web_base + f"/coach/swim?program={saved['program_id']}&revision=1")
        expect(page.get_by_role("region", name="Объём программы")).to_contain_text(re.compile(r"6\s?100\s?м"))
        expect(page.get_by_label("Исходный текст", exact=True)).to_have_value(document["source_text"])
        expect(page.get_by_role("region", name="Структура программы").get_by_role("article")).to_have_count(3)
        assert ai_calls == []
    finally:
        page.unroute("**/api/coach/swim-import*", forbid_ai)


def test_saved_program_lists_and_opens_versions(web_stack):
    from tests.smoke._swim_program_fixtures import example_program

    document = {**example_program(), "id": str(uuid4())}
    first = api_post(web_stack, "/api/swim-programs/preview", {
        "document": document, "base_revision": 0,
    })
    saved = api_post(web_stack, "/api/swim-programs/confirm", {
        "preview_id": first["preview_id"], "confirm": True,
    })
    program_id = saved["program_id"]
    url = web_stack.web_base + f"/coach/swim?program={program_id}"
    page = web_stack.page

    page.goto(url + "&revision=1")
    versions = page.get_by_role("navigation", name="Версии программы")
    expect(versions.get_by_role("listitem")).to_have_count(1)
    expect(versions.locator("[aria-current='page']")).to_have_text("Версия 1 · последняя · открыта")
    expect(page.get_by_role("spinbutton", name="Версия для открытия")).to_have_count(0)
    expect(page.get_by_role("link", name="Открыть текущий черновик")).to_have_count(0)

    updated = {**document, "title": "Вторая синтетическая версия"}
    second = api_post(web_stack, "/api/swim-programs/preview", {
        "document": updated, "base_revision": 1,
    })
    confirmed = api_post(web_stack, "/api/swim-programs/confirm", {
        "preview_id": second["preview_id"], "confirm": True,
    })
    assert confirmed["revision"] == 2
    page.reload()
    expect(versions.locator("[aria-current='page']")).to_have_text("Версия 1 · открыта")
    latest = versions.get_by_role("link", name="Версия 2 · последняя")
    expect(latest).to_be_visible()
    expect(page.get_by_role("link", name="Назначить даты")).to_have_attribute(
        "href", f"/planning/swim?program={program_id}&revision=1"
    )
    if evidence := os.environ.get("SWIM_VERSIONS_EVIDENCE_DIR"):
        directory = Path(evidence)
        directory.mkdir(parents=True, exist_ok=True)
        page.get_by_role("region", name="Сохранённая версия", exact=True).screenshot(
            path=directory / "version-history.png"
        )

    latest.click()
    expect(versions.locator("[aria-current='page']")).to_have_text("Версия 2 · последняя · открыта")
    expect(page.get_by_role("heading", name=updated["title"])).to_be_visible()
    versions.get_by_role("link", name="Версия 1", exact=True).click()
    expect(page.get_by_role("heading", name=document["title"])).to_be_visible()

    page.goto(url + "&revision=99")
    page.get_by_role("alert").get_by_role("link", name="Последняя версия").click()
    expect(versions.locator("[aria-current='page']")).to_have_text("Версия 2 · последняя · открыта")


def test_saved_program_opens_draft_to_rename_workout(web_stack):
    from tests.smoke._swim_import_fixtures import exact_program_v2

    document = exact_program_v2()
    draft = seeded_draft(web_stack, document)
    page = web_stack.page
    import_id = draft["import_id"]
    page.goto(web_stack.web_base + f"/coach/swim?draft={import_id}")
    prepare = page.get_by_role("button", name="Подготовить предпросмотр", exact=True)
    confirm = page.get_by_role("button", name="Подтвердить сохранение программы", exact=True)
    prepare.click()
    confirm.click()
    expect(page.get_by_role("status").filter(has_text="Сохранённая версия 1")).to_be_visible()

    back_to_draft = page.get_by_role("link", name="Открыть текущий черновик")
    expect(back_to_draft).to_have_attribute("href", f"/coach/swim?draft={import_id}")
    if evidence := os.environ.get("SWIM_VERSIONS_EVIDENCE_DIR"):
        directory = Path(evidence)
        directory.mkdir(parents=True, exist_ok=True)
        page.get_by_role("region", name="Сохранённая версия", exact=True).screenshot(
            path=directory / "saved-program-draft-link.png"
        )
    back_to_draft.click()
    workout = page.get_by_role("article", name=document["workouts"][0]["title"], exact=True)
    workout.get_by_role("button", name="Изменить тренировку").click()
    page.get_by_label("Что изменить", exact=True).select_option("title")
    renamed = "Синтетическая тренировка с новым названием"
    page.get_by_label("Название тренировки", exact=True).fill(renamed)
    page.get_by_role("button", name="Применить правку", exact=True).click()
    expect(page.get_by_role("article", name=renamed, exact=True)).to_be_visible()
    prepare.click()
    confirm.click()
    expect(page.get_by_role("status").filter(has_text="Сохранённая версия 2")).to_be_visible()
    expect(page.get_by_role("heading", name=document["title"], exact=True)).to_be_visible()
    expect(page.get_by_role("article", name=renamed, exact=True)).to_be_visible()
    versions = page.get_by_role("navigation", name="Версии программы")
    expect(versions.locator("[aria-current='page']")).to_have_text("Версия 2 · последняя · открыта")
    versions.get_by_role("link", name="Версия 1", exact=True).click()
    expect(workout).to_be_visible()


def test_background_read_error_retains_ambiguous_reviewed_preview(web_stack):
    from tests.smoke._swim_import_fixtures import exact_program_v2

    draft = seeded_draft(web_stack, exact_program_v2())
    page = web_stack.page
    page.goto(web_stack.web_base + f"/coach/swim?draft={draft['import_id']}")
    page.get_by_role("button", name="Подготовить предпросмотр", exact=True).click()
    preview = page.get_by_role("region", name="Предпросмотр сохранения", exact=True)
    expect(preview).to_be_visible()
    attempts = []

    def lose_once(route):
        attempts.append(route.request.post_data_json)
        response = route.fetch()
        if len(attempts) == 1:
            route.abort()
        else:
            route.fulfill(response=response)

    def unavailable(route):
        route.fulfill(status=503, content_type="application/json", body='{"detail":{"code":"swim_import_storage_unavailable"}}')

    current_path = f"**/api/swim-imports/{draft['import_id']}?*"
    page.route("**/api/swim-programs/confirm*", lose_once)
    try:
        page.get_by_role("button", name="Подтвердить сохранение программы", exact=True).click()
        expect(page.get_by_role("alert").filter(has_text="Результат сохранения")).to_be_visible()
        page.route(current_path, unavailable)
        # SWR's default focus throttle is 5s from mount. Exercise its actual event path.
        page.wait_for_timeout(5100)
        with page.expect_response(lambda response: f"/api/swim-imports/{draft['import_id']}?" in response.url and response.status == 503):
            page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(preview).to_be_visible()
        expect(page.get_by_role("button", name="Повторить подтверждение", exact=True)).to_be_disabled()
        page.unroute(current_path, unavailable)
        page.get_by_role("button", name="Обновить черновик", exact=True).click()
        expect(page.get_by_role("button", name="Повторить подтверждение", exact=True)).to_be_enabled()
        page.get_by_role("button", name="Повторить подтверждение", exact=True).click()
        expect(page.get_by_role("status").filter(has_text="Сохранённая версия 1")).to_be_visible()
        assert attempts[0] == attempts[1]
    finally:
        page.unroute("**/api/swim-programs/confirm*", lose_once)
        page.unroute(current_path, unavailable)


def test_draft_archive_restore_and_delete_do_not_affect_saved_program(web_stack):
    from tests.smoke._swim_import_fixtures import exact_program_v2

    page = web_stack.page
    page.set_viewport_size({"width": 390, "height": 844})
    document = exact_program_v2()
    draft = seeded_draft(web_stack, document)
    other = seeded_draft(web_stack, document)
    base = web_stack.web_base + "/coach/swim"
    path = "/coach/swim?draft=" + draft["import_id"]
    other_path = "/coach/swim?draft=" + other["import_id"]
    page.goto(web_stack.web_base + path)
    page.get_by_role("button", name="Подготовить предпросмотр").click()
    page.get_by_role("button", name="Подтвердить сохранение программы").click()
    expect(page.get_by_role("status").filter(has_text="Сохранённая версия 1")).to_be_visible()
    saved_url = page.url

    page.get_by_role("link", name="Все программы").click()
    drafts = page.get_by_role("region", name="Черновики программ")
    row = drafts.get_by_role("listitem").filter(has=page.locator(f'a[href="{path}"]'))
    sibling = drafts.locator(f'a[href="{other_path}"]')
    expect(sibling).to_be_visible()
    expect(row.get_by_role("button", name="Разобрать заново")).to_be_visible()
    trigger = row.get_by_role("button", name="Удалить черновик")
    trigger.focus()
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text(document["title"])
    expect(dialog).to_contain_text("библиотек")
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    row.get_by_role("button", name="Архивировать").click()
    dialog.get_by_role("button", name="Архивировать", exact=True).click()
    expect(row).to_have_count(0)
    expect(sibling).to_be_visible()
    drafts.get_by_role("link", name="Архив", exact=True).click()
    expect(row).to_be_visible()
    page.reload()
    expect(row).to_be_visible()
    expect(sibling).to_have_count(0)
    row.get_by_role("link").click()
    expect(page).to_have_url(web_stack.web_base + path)
    expect(page.get_by_role("button", name="Подготовить предпросмотр")).to_have_count(0)
    expect(page.get_by_role("button", name="Разобрать заново")).to_have_count(0)
    page.get_by_role("button", name="Восстановить", exact=True).click()
    dialog.get_by_role("button", name="Восстановить", exact=True).click()
    expect(page.get_by_role("button", name="Подготовить предпросмотр")).to_be_enabled()
    page.get_by_text("Исходник тренера", exact=True).click()
    expect(page.get_by_label("Исходный текст", exact=True)).to_have_value(document["source_text"])
    page.get_by_role("button", name="Удалить черновик", exact=True).click()
    expect(dialog).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert dialog.evaluate("node => node.scrollWidth <= node.clientWidth")
    dialog.get_by_role("button", name="Удалить черновик", exact=True).click()
    expect(page.get_by_role("heading", name="Черновик удалён")).to_be_visible()
    page.reload()
    expect(page.get_by_role("heading", name="Черновик удалён")).to_be_visible()
    expect(page.get_by_role("region", name="Структура программы")).to_have_count(0)
    page.get_by_role("link", name="Все программы").click()
    expect(page).to_have_url(base)
    expect(sibling).to_be_visible()
    expect(row).to_have_count(0)
    drafts.get_by_role("link", name="Архив", exact=True).click()
    expect(drafts.get_by_text("Архив пуст.", exact=True)).to_be_visible()
    page.goto(saved_url)
    expect(page.get_by_role("status").filter(has_text="Сохранённая версия 1")).to_be_visible()
    expect(page.get_by_role("link", name="Открыть текущий черновик")).to_have_count(0)


def test_delete_unparsed_draft_and_stale_dialog(web_stack):
    draft = api_post(web_stack, "/api/swim-imports", {
        "source_text": SOURCE, "source_label": "Новое задание", "request_id": str(uuid4()),
    })
    page = web_stack.page
    page.goto(web_stack.web_base + "/coach/swim?draft=" + draft["import_id"])
    trigger = page.get_by_role("button", name="Удалить черновик", exact=True)
    trigger.click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("Новое задание")
    api_post(web_stack, f"/api/swim-imports/{draft['import_id']}/lifecycle", {
        "action": "archive", "expected_revision": draft["revision"], "request_id": str(uuid4()),
    })
    dialog.get_by_role("button", name="Удалить черновик").click()
    expect(page.get_by_role("button", name="Восстановить", exact=True)).to_be_visible()
    expect(page.get_by_role("alert").filter(
        has_text=re.compile("Черновик изменился|Черновик находится в архиве|Состояние черновика изменилось")
    )).to_be_visible()
    trigger.click()
    dialog.get_by_role("button", name="Удалить черновик").click()
    expect(page.get_by_role("heading", name="Черновик удалён")).to_be_visible()
    expect(page.get_by_label("Исходный текст", exact=True)).to_have_count(0)
