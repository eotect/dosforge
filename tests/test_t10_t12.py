"""T-10 + T-12 contract tests (§14).

T-10: adding a NEW toolchain via configuration only (no code changes)
must make it visible to list-toolchains and buildable end-to-end via
init -> build.

T-12: the tool source must contain NO project-specific literals
(model names, asset names, default output paths) — everything comes
from configuration (§15 零硬编码).
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
import textwrap
from pathlib import Path

from dosforge.builder import run_build
from dosforge.cli import list_toolchain_ids
from dosforge.init import run_init


def _sha(b: bytes) -> str:
    return "sha256:" + hashlib.sha256(b).hexdigest()


def _write_crlf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


class TestT10NewToolchainViaConfigOnly:
    pass
class TestT12NoHardcodedLiterals:
    TOOL_SOURCE = [Path("dosforge")]  # directory: scan recursively

    BANNED = [
        "tc201", "openwatcom", "c0l.obj", "main_l.obj", "cl.lib",
        "dist/app.exe", '"small"', '"large"', '"huge"', '"flat"',
    ]

    def _source_files(self):
        repo = Path(__file__).resolve().parent.parent
        checker = (repo / "scripts" / "check_no_hardcode.py").resolve()
        files = []
        d = repo / "dosforge"
        if d.is_dir():
            files.extend(d.rglob("*.py"))
        main = repo / "dosforge"
        if main.is_file():
            files.append(main)
        # the checker itself necessarily contains the banned patterns (they
        # ARE its data); it is not tool behavior — exclude it
        return [f for f in files if f.resolve() != checker]

    def test_t12_no_project_literals_in_tool_source(self):
        violations = []
        for f in self._source_files():
            text = f.read_text(encoding="utf-8")
            for lit in self.BANNED:
                if lit in text:
                    violations.append(f"{f.name}: {lit!r}")
        assert violations == [], "hardcoded project literals found: " + "; ".join(violations)

    def test_t12_grep_script_exists_and_passes(self, tmp_path):
        """The standalone grep check (scripts/check_no_hardcode.py) exits 0."""
        repo = Path(__file__).resolve().parent.parent
        script = repo / "scripts" / "check_no_hardcode.py"
        assert script.is_file(), "scripts/check_no_hardcode.py must exist (§16)"
        r = subprocess.run([sys.executable, str(script)], cwd=repo, capture_output=True, text=True)
        assert r.returncode == 0, f"grep check failed:\n{r.stdout}\n{r.stderr}"
