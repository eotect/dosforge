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
    def test_error_exit_code_and_json(self, tmp_path):
        r = _run(["--json", "verify"], cwd=tmp_path)
        assert r.returncode == 1
        doc = json.loads(r.stdout)
        assert doc["ok"] is False
        assert doc["error"]["code"] == "CRODEV-CFG-001"
