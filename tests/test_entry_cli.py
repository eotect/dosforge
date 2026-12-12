"""Tests for the dosforge CLI entry point (§10 argv surface).

Exercises the real argparse dispatch end-to-end against the mock kit:
init/build/verify/list/set, --json output, and error exit codes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def _run(argv, cwd):
    import subprocess
    return subprocess.run([sys.executable, str(REPO / "dosforge"), *argv],
                          cwd=cwd, capture_output=True, text=True, timeout=120)


class TestEntryCli:
    def test_init_creates_project(self, mock_kit, tmp_path):
        proj = tmp_path / "p1"
        r = _run(["--kit-root", str(mock_kit),
                  "init", str(proj), "--toolchain", "mock", "--model", "default"],
                 cwd=tmp_path)
        assert r.returncode == 0, r.stderr
        assert (proj / "crodev.toml").is_file()

    def test_verify_json_ok(self, mock_project):
        r = _run(["--json", "verify"], cwd=mock_project)
        assert r.returncode == 0, r.stdout + r.stderr
        doc = json.loads(r.stdout)
        assert doc["ok"] is True and doc["problems"] == []

    def test_build_then_clean(self, mock_project):
        r = _run(["build"], cwd=mock_project)
        assert r.returncode == 0, r.stdout + r.stderr
        assert (mock_project / "build" / "build.ok").exists()
        r2 = _run(["clean"], cwd=mock_project)
        assert r2.returncode == 0
        assert not (mock_project / "build").exists()

    def test_list_toolchains_json(self, tmp_path, mock_kit):
        r = _run(["--kit-root", str(mock_kit), "list-toolchains"], cwd=tmp_path)
        assert r.returncode == 0
        doc = json.loads(r.stdout)
        assert doc["ok"] is True and "mock" in doc["toolchains"]

    def test_set_updates_field(self, mock_project):
        r = _run(["set", "build.timeout_seconds", "45"], cwd=mock_project)
        assert r.returncode == 0, r.stderr
        import tomllib
        data = tomllib.loads((mock_project / "crodev.toml").read_text(encoding="utf-8"))
        assert data["build"]["timeout_seconds"] == 45

    def test_error_exit_code_and_json(self, tmp_path):
        r = _run(["--json", "verify"], cwd=tmp_path)
        assert r.returncode == 1
        doc = json.loads(r.stdout)
        assert doc["ok"] is False
        assert doc["error"]["code"] == "CRODEV-CFG-001"
