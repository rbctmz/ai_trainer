"""Drift must fail even when a changed input still accepts the pinned version."""
import json
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("drift", ["range", "missing", "extra", "version"])
def test_check_constraints(tmp_path: Path, drift: str) -> None:
    script = Path(__file__).resolve().parents[2] / "scripts/python_constraints.py"
    for suffix in ("", "-web", "-dev"):
        (tmp_path / f"requirements{suffix}.txt").write_text("Example>=1\n")
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"install": [
        {"metadata": {"name": "Example", "version": "2"}},
        {"metadata": {"name": "Indirect_dep", "version": "1.2"}},
    ]}))

    def run(*options: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(script), str(report), *options],
            cwd=tmp_path, capture_output=True, text=True, check=False,
        )

    generated = run("--write")
    assert generated.returncode == 0, generated.stderr
    assert run().returncode == 0
    lock = tmp_path / "constraints-py311.txt"
    original = lock.read_text()
    assert "indirect-dep==1.2\n" in original
    if drift == "range":
        (tmp_path / "requirements-web.txt").write_text("Example>=1.1\n")
    elif drift == "missing":
        lock.write_text(original.replace("indirect-dep==1.2\n", ""))
    elif drift == "extra":
        lock.write_text(original + "unused==3\n")
    else:
        # A compatible manual pin edit also changes pip's next report.
        lock.write_text(original.replace("example==2", "example==1"))
        report.write_text(report.read_text().replace('"version": "2"', '"version": "1"'))
    before = lock.read_text()
    result = run()
    assert result.returncode == 1
    assert "constraints drift" in result.stderr
    assert lock.read_text() == before
