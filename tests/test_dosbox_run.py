"""Tests for DOSBox-X invocation (contract §6.3).

Uses a fake "dosbox" batch script that mimics the essential behavior:
parse -c commands, run the mounted script, write sentinels via the
rendered batch. Timeout is tested with a real hanging process.
"""
from __future__ import annotations

import sys
import textwrap

import pytest

from dosforge.dosbox import run_dosbox
from dosforge.errors import CrodevError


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

    def test_nonzero_dosbox_exit_returns_for_sentinel_judgment(self, tmp_path):
        # §15: DOSBox exit code is NOT the build verdict. A fake dosbox that
        # exits nonzero (e.g. propagating an inner failure) must still return,
        # so the caller can judge from sentinels; with no sentinels written,
        # §6.4 judges "unfinished".
        from dosforge.sentinel import SentinelSet, judge_sentinels

        bad = tmp_path / "bad_dosbox.bat"
        bad.write_text("@echo off\r\nexit /b 3\r\n", encoding="utf-8", newline="")
        (tmp_path / "x.bat").write_text("@echo off\r\n", encoding="utf-8", newline="")
        result = run_dosbox(
            dosbox_path=bad,
            mounts=[("c", tmp_path)],
            script_path=tmp_path / "x.bat",
            timeout_seconds=5,
        )
        assert result.returncode == 3

        s = SentinelSet(ok=tmp_path / "build.ok", err=tmp_path / "build.err",
                        exitcode=tmp_path / "exitcode.txt")
        verdict = judge_sentinels(s)
        assert verdict.success is False and verdict.reason == "unfinished"

    def test_inner_failure_propagates_through_sentinel(self, fake_dosbox, tmp_path):
        # inner script writes build.err + exitcode 2; dosbox exits 2; the
        # sentinel judge must report failure with exitcode 2
        from dosforge.sentinel import SentinelSet, judge_sentinels

        build = tmp_path / "b"
        build.mkdir()
        inner = build / "fail.bat"
        inner.write_text(
            "@echo off\r\necho 2 > exitcode.txt\r\ntype nul > build.err\r\nexit /b 2\r\n",
            encoding="utf-8", newline="",
        )
        result = run_dosbox(fake_dosbox, [("c", build)], inner, timeout_seconds=10)
        assert result.returncode == 2  # propagated, not interpreted
        s = SentinelSet(ok=build / "build.ok", err=build / "build.err",
                        exitcode=build / "exitcode.txt")
        verdict = judge_sentinels(s)
        assert verdict.success is False and verdict.exitcode == 2

    @pytest.mark.skipif(sys.platform != "win32", reason="batch-file fakes require Windows")
    class _WindowsOnly:
        pass
