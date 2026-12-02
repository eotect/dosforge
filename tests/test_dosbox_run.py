"""Tests for DOSBox-X invocation (contract §6.3).

Uses a fake "dosbox" batch script that mimics the essential behavior:
parse -c commands, run the mounted script, write sentinels via the
rendered batch. Timeout is tested with a real hanging process.
"""
from __future__ import annotations

import sys
import textwrap

import pytest

from crodev.dosbox import run_dosbox
from crodev.errors import CrodevError


FAKE_DOSBOX_BAT = (
    "@echo off\r\n"
    ":loop\r\n"
    'if "%~1"=="" goto done\r\n'
    'if "%~1"=="-c" call %~2\r\n'
    "shift\r\n"
    "goto loop\r\n"
    ":done\r\n"
    "exit /b 0\r\n"
)


@pytest.fixture()
def fake_dosbox(tmp_path):
    """Create a fake dosbox executable; returns its path.

    cmd.exe requires CRLF line endings for goto/label parsing, so the
    fixture writes newline='' with explicit \\r\\n.
    """
    p = tmp_path / "fake_dosbox.bat"
    p.write_text(FAKE_DOSBOX_BAT, encoding="utf-8", newline="")
    return p


@pytest.fixture()
def workspace(tmp_path):
    """A fake mounted workspace with a DOS-side script that succeeds."""
    ws = tmp_path / "ws"
    ws.mkdir()
    script = ws / "link.bat"
    script.write_text(
        "@echo off\r\ntype nul > done.flag\r\nexit /b 0\r\n",
        encoding="utf-8",
        newline="",
    )
    return ws, script


class TestRunDosbox:
    def test_success_runs_script_and_passes_c_flags(self, fake_dosbox, workspace):
        ws, script = workspace
        result = run_dosbox(
            dosbox_path=fake_dosbox,
            mounts=[("c", ws)],
            script_path=script,
            timeout_seconds=30,
        )
        assert result.returncode == 0
        assert (ws / "done.flag").exists()

    def test_timeout_kills_process_and_raises(self, tmp_path):
        # a fake dosbox that hangs far longer than the timeout
        hang = tmp_path / "hang_dosbox.bat"
        hang.write_text("@echo off\r\nping -n 60 127.0.0.1 > nul\r\n", encoding="utf-8", newline="")
        script = tmp_path / "hang_inner.bat"
        script.write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8", newline="")
        with pytest.raises(CrodevError) as ei:
            run_dosbox(
                dosbox_path=hang,
                mounts=[("c", tmp_path)],
                script_path=script,
                timeout_seconds=1,
            )
        assert ei.value.code == "CRODEV-DOSBOX-001"
        assert "1" in str(ei.value)  # mentions the timeout value

    def test_missing_dosbox_raises(self, tmp_path):
        with pytest.raises(CrodevError) as ei:
            run_dosbox(
                dosbox_path=tmp_path / "nope.bat",
                mounts=[("c", tmp_path)],
                script_path=tmp_path / "x.bat",
                timeout_seconds=5,
            )
        assert ei.value.code == "CRODEV-DOSBOX-002"

    def test_dosbox_process_error_raises(self, tmp_path):
        # fake dosbox exits nonzero before doing anything
        bad = tmp_path / "bad_dosbox.bat"
        bad.write_text("@echo off\r\nexit /b 3\r\n", encoding="utf-8", newline="")
        (tmp_path / "x.bat").write_text("@echo off\r\n", encoding="utf-8", newline="")
        with pytest.raises(CrodevError) as ei:
            run_dosbox(
                dosbox_path=bad,
                mounts=[("c", tmp_path)],
                script_path=tmp_path / "x.bat",
                timeout_seconds=5,
            )
        assert ei.value.code == "CRODEV-DOSBOX-003"

    @pytest.mark.skipif(sys.platform != "win32", reason="batch-file fakes require Windows")
    class _WindowsOnly:
        pass
