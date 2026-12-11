"""Регрессия #739: диагностика сценария сохраняется до очистки времянок.

``WebStack.capture_failure`` обязан оставлять URL и статус упавшего HTTP-запроса
(``http-errors.txt``), копии api/next логов и текст ошибки; сбой самого снимка
экрана не должен терять остальные материалы и маскировать исходное падение.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e import conftest as e2e_conftest

pytestmark = pytest.mark.smoke


class _FakePage:
    url = "http://127.0.0.1:3000/dashboard"

    def __init__(self, *, fail_screenshot: bool = False) -> None:
        self.fail_screenshot = fail_screenshot

    def screenshot(self, path: str, full_page: bool = False) -> None:
        if self.fail_screenshot:
            raise RuntimeError("screenshot boom")
        Path(path).write_bytes(b"fake-png")


def _make_stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, fail_screenshot: bool = False):
    artifacts_root = tmp_path / "logs" / "e2e"
    monkeypatch.setattr(e2e_conftest, "ARTIFACTS_ROOT", artifacts_root)
    api_log = tmp_path / "api.log"
    next_log = tmp_path / "next.log"
    api_log.write_text("api line\n", encoding="utf-8")
    next_log.write_text("next line\n", encoding="utf-8")
    stack = e2e_conftest.WebStack(
        api_base="http://127.0.0.1:8000",
        web_base="http://127.0.0.1:3000",
        tmp_dir=tmp_path,
        api_log=api_log,
        next_log=next_log,
        page=_FakePage(fail_screenshot=fail_screenshot),
        js_errors=["console[error]: Failed to load resource @ http://127.0.0.1:3000/api/x"],
        http_errors=["GET 500 http://127.0.0.1:8000/api/dashboard/summary?demo=1"],
    )
    return stack, artifacts_root


def _only_run_dir(artifacts_root: Path) -> Path:
    runs = [p for p in artifacts_root.iterdir() if p.is_dir()]
    assert len(runs) == 1, runs
    return runs[0]


def test_capture_failure_preserves_http_error_url_and_logs(tmp_path, monkeypatch):
    stack, artifacts_root = _make_stack(tmp_path, monkeypatch)

    stack.capture_failure(error_text="AssertionError: boom")

    run_dir = _only_run_dir(artifacts_root)
    http_errors = (run_dir / "http-errors.txt").read_text(encoding="utf-8")
    assert "GET 500 http://127.0.0.1:8000/api/dashboard/summary?demo=1" in http_errors
    assert "AssertionError: boom" in (run_dir / "error.txt").read_text(encoding="utf-8")
    assert (run_dir / "stage.txt").read_text(encoding="utf-8") == "сценарий"
    assert (run_dir / "api.log").read_text(encoding="utf-8") == "api line\n"
    assert (run_dir / "next.log").read_text(encoding="utf-8") == "next line\n"
    assert "console[error]" in (run_dir / "js-errors.txt").read_text(encoding="utf-8")
    assert (run_dir / "screenshot.png").exists()
    assert (run_dir / "url.txt").read_text(encoding="utf-8") == "http://127.0.0.1:3000/dashboard"


def test_capture_failure_survives_screenshot_error(tmp_path, monkeypatch):
    """Сбой снимка не теряет остальные артефакты и не маскирует падение."""
    stack, artifacts_root = _make_stack(tmp_path, monkeypatch, fail_screenshot=True)

    stack.capture_failure(error_text="AssertionError: boom")

    run_dir = _only_run_dir(artifacts_root)
    assert (run_dir / "screenshot-error.txt").exists()
    assert "GET 500" in (run_dir / "http-errors.txt").read_text(encoding="utf-8")
    assert (run_dir / "api.log").exists()
