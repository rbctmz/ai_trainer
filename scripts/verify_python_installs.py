"""Repeat each Python 3.11 install in two disposable venvs on the native OS."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import venv

from python_constraints import platform_pins

PROFILES = {
    "runtime": ["-r", "requirements.txt"],
    "dev": ["-r", "requirements-dev.txt"],
    "web": ["-r", "requirements-web.txt"],
    "combined": ["-r", "requirements-dev.txt", "-r", "requirements-web.txt"],
}


def install(args: list[str]) -> list[str]:
    with tempfile.TemporaryDirectory() as directory:
        venv.create(directory, with_pip=True)
        python = str(Path(directory) / "bin/python")
        pip = [python, "-m", "pip", "--disable-pip-version-check"]
        subprocess.run([*pip, "install", "-q", *args], check=True)
        subprocess.run([*pip, "check"], check=True)
        # pip check cannot detect missing imports absent from distribution metadata.
        subprocess.run([python, "-c", "import fastapi, uvicorn, pyhrv"], check=True)
        packages = json.loads(subprocess.check_output([*pip, "list", "--format=json"]))
        return sorted(
            re.sub(r"[-_.]+", "-", pkg["name"]).lower() + "==" + pkg["version"]
            for pkg in packages
        )


def main() -> None:
    if sys.version_info[:2] != (3, 11) or sys.platform not in {"darwin", "linux"}:
        sys.exit("Run on macOS or Linux using Python 3.11")
    pins, _ = platform_pins(sys.platform)
    for profile, args in PROFILES.items():
        first = install(args)
        second = install(args)
        if first != second:
            sys.exit(f"{profile} mismatch: {sorted(set(first) ^ set(second))}")
        unpinned = {pkg for pkg in first if not pkg.startswith("pip==")} - pins.keys()
        if unpinned:
            sys.exit(f"{profile} unconstrained versions: {sorted(unpinned)}")
        digest = hashlib.sha256("\n".join(first).encode()).hexdigest()
        print(
            f"{profile}: matched {len(first)} packages including pip, sha256={digest}",
            flush=True,
        )


if __name__ == "__main__":
    main()
