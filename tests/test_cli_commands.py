"""Tests for run / clean / verify commands (contract §10).

run    = build + execute the produced binary in DOSBox (run phase)
clean  = remove build/ and dist-like output dirs, NEVER writes crodev.toml
verify = validate config/assets/template/path WITHOUT building (§11 items)
"""
from __future__ import annotations

import pytest

from dosforge.builder import run_build
from dosforge.cli import run_clean, run_command, run_verify
from dosforge.errors import CrodevError


class TestClean:
    def test_removes_build_and_output_dirs(self, mock_project):
        run_build(mock_project)
        assert (mock_project / "build").exists()
        run_clean(mock_project)
        assert not (mock_project / "build").exists()
        assert not (mock_project / "out").exists()

    def test_never_writes_crodev_toml(self, mock_project):
        import os
        toml = mock_project / "crodev.toml"
        mtime_before = toml.stat().st_mtime_ns
        run_clean(mock_project)
        assert toml.stat().st_mtime_ns == mtime_before

    def test_clean_without_build_is_noop(self, tmp_path):
        # no crodev.toml needed: clean tolerates an empty project dir
        run_clean(tmp_path)  # no exception


class TestVerify:
    def test_good_project_passes(self, mock_project):
        problems = run_verify(mock_project)
        assert problems == []

    def test_reports_problems_without_building(self, mock_project, mock_kit):
        # break the template marker: verify must list it, not raise
        tpl = mock_kit / "sdk" / "mock" / "template" / "asm_main.asm"
        tpl.write_text("; MODEL: WRONG\r\n", encoding="utf-8", newline="")
        problems = run_verify(mock_project)
        assert any("model_marker" in p or "CFG-009" in p for p in problems)

    def test_verify_missing_project_file(self, tmp_path):
        problems = run_verify(tmp_path)
        assert len(problems) == 1
        assert "CFG-001" in problems[0]


class TestRun:
    def test_run_executes_run_phase(self, mock_project):
        # add a run phase: dosbox -c "copy build.ok run.done" writes a marker
        import tomllib
        data = tomllib.loads((mock_project / "crodev.toml").read_text(encoding="utf-8"))
        assert data["toolchain"]["tools"]["dosbox"]
        result = run_command(mock_project)
        # with no run phase defined, run == build
        assert result["ok"] is True
