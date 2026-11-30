"""Synthetic live components: responsive geometry, primary contrast and focus."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from datetime import datetime, timezone

import pytest
from playwright.sync_api import expect

from tests.e2e.test_swim_import_ui import seeded_draft
from tests.smoke._swim_import_fixtures import exact_program_v2

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]


def contrast(foreground, background):
    def luminance(value):
        channels = [int(x) / 255 for x in re.findall(r"\d+", value)[:3]]
        linear = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in channels]
        return sum(x * weight for x, weight in zip(linear, (0.2126, 0.7152, 0.0722)))
    light, dark = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_program_geometry_primary_contrast_and_optional_synthetic_evidence(web_stack):
    page = web_stack.page
    draft = seeded_draft(web_stack, exact_program_v2())
    page.goto(web_stack.web_base + f"/coach/swim?draft={draft['import_id']}")
    expect(page.get_by_role("region", name="Структура программы")).to_be_visible()
    action = page.get_by_role("button", name="Подготовить предпросмотр", exact=True)
    expect(action).to_be_enabled()
    capture = os.environ.get("AI_TRAINER_CAPTURE_SWIM_EVIDENCE") == "1"
    records = []
    try:
        for theme in ("light", "dark"):
            page.evaluate("theme => { localStorage.setItem('theme', theme); document.documentElement.classList.toggle('dark', theme === 'dark'); }", theme)
            for width in (1280, 390, 320):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), (theme, width)
                colors = action.evaluate("element => {const css=getComputedStyle(element); return {fg: css.color, bg: css.backgroundColor, height: element.getBoundingClientRect().height};}")
                assert contrast(colors["fg"], colors["bg"]) >= 4.5, (theme, width, colors)
                assert colors["height"] >= 44
                warning = page.get_by_role("region", name="Объём программы").locator("li").first
                warning_colors = warning.evaluate("element => ({fg: getComputedStyle(element).color, bg: getComputedStyle(element.closest('section')).backgroundColor})")
                assert contrast(warning_colors["fg"], warning_colors["bg"]) >= 4.5, (theme, warning_colors)
                if width < 1024:
                    expect(page.get_by_role("region", name="Объём программы").get_by_text(re.compile(r"6\s?100\s?м"), exact=True), f"Program volume must be in first viewport: {theme}/{width}px").to_be_in_viewport()
                if capture and width != 320:
                    folder = ROOT / "docs/design/evidence/issue-772"
                    folder.mkdir(parents=True, exist_ok=True)
                    filename = f"program-{theme}-{width}.png"
                    page.screenshot(path=str(folder / filename), full_page=True)
                    page.screenshot(path=str(folder / filename.replace(".png", "-first-screen.png")), full_page=False)
                    records.append({"file": filename, "theme": theme, "viewport": {"width": width, "height": 900}, "colors": colors, "primary_contrast": round(contrast(colors["fg"], colors["bg"]), 3), "warning_contrast": round(contrast(warning_colors["fg"], warning_colors["bg"]), 3)})
        if capture:
            files = sorted((ROOT / "web/components/swim").glob("*.tsx")) + [ROOT / "web/components/swim/styles.ts", ROOT / "web/app/coach/swim/page.tsx", ROOT / "web/lib/swim-api.ts"]
            hashes = [{"path": str(path.relative_to(ROOT)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for path in files]
            metadata = {"fixture": "exact_program_v2 anonymous synthetic", "captured_at": datetime.now(timezone.utc).isoformat(), "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(), "source_sha256": hashes, "screenshots": records, "limitations": "Real components/API/temp DB; no owner acceptance, screen-reader certification or live AI quality inference."}
            (ROOT / "docs/design/evidence/issue-772/metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
    finally:
        page.set_viewport_size({"width": 1280, "height": 900})
        page.evaluate("localStorage.setItem('theme', 'light'); document.documentElement.classList.remove('dark');")


def test_inline_editor_keyboard_focus_returns_to_origin(web_stack):
    page = web_stack.page
    draft = seeded_draft(web_stack, exact_program_v2())
    page.goto(web_stack.web_base + f"/coach/swim?draft={draft['import_id']}")
    trigger = page.get_by_role("article", name="Example one", exact=True).get_by_role("button", name="Изменить тренировку", exact=True)
    trigger.click()
    editor = page.get_by_role("region", name="Правка тренировки", exact=True)
    expect(editor).to_be_focused()
    page.keyboard.press("Tab")
    expect(editor.get_by_label("Что изменить", exact=True)).to_be_focused()
    editor.get_by_role("button", name="Отменить правку", exact=True).click()
    expect(trigger).to_be_focused()


def test_parsed_draft_reviews_source_before_structure(web_stack):
    raw = exact_program_v2()
    source = "🏊 Синтетическая заметка о технике.\n"
    gap = "нике"
    start = source.index(gap)
    raw["source_text"] = source
    raw["source_spans"] = [
        {"start": 0, "end": start},
        {"start": start + len(gap), "end": len(source)},
    ]
    draft = seeded_draft(web_stack, raw)
    page = web_stack.page
    evidence = os.environ.get("SWIM_DRAFT_EVIDENCE_DIR")

    try:
        for width, theme in ((390, "dark"), (1280, "light")):
            page.set_viewport_size({"width": width, "height": 900})
            page.goto(web_stack.web_base + f"/coach/swim?draft={draft['import_id']}")
            page.evaluate(
                "(theme) => { localStorage.setItem('theme', theme); "
                "document.documentElement.classList.toggle('dark', theme === 'dark'); }",
                theme,
            )
            gaps = page.get_by_role("region", name="Несопоставленные фрагменты")
            structure = page.get_by_role("region", name="Структура программы")
            dialogue = page.get_by_role("region", name="Диалог о программе")
            original = page.get_by_label("Исходный текст", exact=True)
            expect(gaps.locator("blockquote")).to_have_text(source.strip())
            expect(gaps.locator("mark")).to_have_text(gap)
            assert gaps.bounding_box()["y"] < structure.bounding_box()["y"]
            expect(dialogue).to_be_hidden()
            expect(original).to_be_hidden()
            assert page.evaluate("document.documentElement.scrollWidth") <= width
            if evidence:
                folder = Path(evidence)
                folder.mkdir(parents=True, exist_ok=True)
                page.get_by_role("region", name="Программа тренера").evaluate(
                    "(element) => element.scrollIntoView({block: 'start'})"
                )
                page.screenshot(path=folder / f"draft-review-{width}-{theme}.png")

            page.get_by_role("button", name="К диалогу в черновике").click()
            expect(dialogue).to_be_visible()
            coach_toggle = page.locator("summary").filter(has_text=re.compile("^Диалог с Коучем$"))
            expect(coach_toggle).to_be_focused()
            page.keyboard.press("Enter")
            expect(dialogue).to_be_hidden()
            page.locator("summary").filter(has_text=re.compile("^Исходник тренера$")).click()
            expect(original).to_be_visible()
            expect(original).to_have_value(source)

        complete = seeded_draft(web_stack, exact_program_v2())
        page.goto(web_stack.web_base + f"/coach/swim?draft={complete['import_id']}")
        prepare = page.get_by_role("button", name="Подготовить предпросмотр", exact=True)
        prepare.click()
        expect(page.get_by_role("heading", name="Проверьте всю программу")).to_be_focused()
        page.get_by_role("button", name="Вернуться к правкам").click()
        expect(prepare).to_be_focused()
    finally:
        page.set_viewport_size({"width": 1280, "height": 900})
        page.evaluate("localStorage.setItem('theme', 'light'); document.documentElement.classList.remove('dark');")
