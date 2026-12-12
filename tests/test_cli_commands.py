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
    def test_clean_without_build_is_noop(self, tmp_path):
        # no crodev.toml needed: clean tolerates an empty project dir
        run_clean(tmp_path)  # no exception


class TestVerify:
    def test_verify_missing_project_file(self, tmp_path):
        problems = run_verify(tmp_path)
        assert len(problems) == 1
        assert "CFG-001" in problems[0]


class TestRun:
    pass
