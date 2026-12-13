"""Version consistency: one source, three consumers.

``dosforge.__version__`` is the single source of truth. It feeds:

1. the package metadata (pyproject reads it via ``dynamic = ["version"]``)
2. ``dosforge --version`` / ``-V``
3. the ``tool_version`` seeded into every new project by ``init``

These tests pin that wiring down so a version bump can't silently leave
one of the three behind (which is exactly what happened when the value was
hardcoded in three separate places).
"""
from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import dosforge  # noqa: E402
from dosforge.init import run_init  # noqa: E402


class TestVersionSingleSource:
    def test_version_is_valid_pep440(self):
        # coarse but sufficient: X.Y.Z with optional pre/post/dev suffix
        pattern = r"^\d+\.\d+\.\d+([.-]?(a|b|rc|dev|post)\d+)?$"
        assert re.match(pattern, dosforge.__version__), (
            f"not a PEP 440 version: {dosforge.__version__!r}")

    def test_pyproject_reads_version_dynamically(self):
        """pyproject must not hardcode a version — it would drift."""
        data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
        project = data["project"]
        assert "version" not in project, (
            "pyproject hardcodes a version; use dynamic = [\"version\"]")
        assert project.get("dynamic") == ["version"], (
            "pyproject must declare dynamic = [\"version\"]")
        attr = data["tool"]["setuptools"]["dynamic"]["version"]["attr"]
        assert attr == "dosforge.__version__", (
            f"version must come from dosforge.__version__, got {attr!r}")

    @pytest.mark.parametrize("flag", ["--version", "-V"])
    def test_cli_reports_the_same_version(self, flag):
        r = subprocess.run([sys.executable, "-m", "dosforge", flag],
                           cwd=REPO, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        assert dosforge.__version__ in r.stdout, (
            f"{flag} printed {r.stdout.strip()!r}, "
            f"expected to contain {dosforge.__version__!r}")

    def test_init_seeds_the_current_version(self, tmp_path):
        proj = tmp_path / "vtest"
        run_init(proj, toolchain="tc201", model="small")
        data = tomllib.loads((proj / "crodev.toml").read_text(encoding="utf-8"))
        assert data["project"]["tool_version"] == dosforge.__version__, (
            "init must seed tool_version from __version__, not a literal")
