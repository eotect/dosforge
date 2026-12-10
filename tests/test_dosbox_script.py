"""Tests for DOS batch script rendering (contract §6.4 protocol).

Every generated DOS-side script must:
  1. delete old sentinels first
  2. redirect all command output to build.log (append mode)
  3. write build.ok + exitcode 0 on success
  4. write build.err + nonzero exitcode on failure
  5. end with exit
"""
from __future__ import annotations

import pytest

from dosforge.dosbox import render_script


class TestRenderScript:
    def test_deletes_old_sentinels_first(self):
        script = render_script(
            commands=["asm.exe foo"],
            sentinels={"ok": "build.ok", "err": "build.err", "exitcode": "exitcode.txt"},
            log="build.log",
        )
        head = script.splitlines()
        assert any("del" in l.lower() and "build.ok" in l for l in head)
        assert any("del" in l.lower() and "build.err" in l for l in head)
        assert any("del" in l.lower() and "exitcode.txt" in l for l in head)
        # deletions must come before the first real command
        first_del = next(i for i, l in enumerate(script.splitlines()) if "del" in l.lower())
        first_cmd = next(i for i, l in enumerate(script.splitlines()) if "asm.exe" in l)
        assert first_del < first_cmd

    def test_commands_append_to_log(self):
        script = render_script(
            commands=["asm.exe foo", "link.exe bar"],
            sentinels={"ok": "build.ok", "err": "build.err", "exitcode": "exitcode.txt"},
            log="build.log",
        )
        lines = script.splitlines()
        assert any("asm.exe foo" in l and "build.log" in l for l in lines)
        assert any("link.exe bar" in l and "build.log" in l for l in lines)

    def test_success_writes_ok_sentinel(self):
        script = render_script(
            commands=["asm.exe foo"],
            sentinels={"ok": "build.ok", "err": "build.err", "exitcode": "exitcode.txt"},
            log="build.log",
        )
        assert "build.ok" in script
        assert "exitcode.txt" in script
        # a zero is written into exitcode.txt on the success path
        assert any("echo 0" in l for l in script.splitlines())

    def test_failure_writes_err_sentinel(self):
        script = render_script(
            commands=["asm.exe foo"],
            sentinels={"ok": "build.ok", "err": "build.err", "exitcode": "exitcode.txt"},
            log="build.log",
        )
        assert "build.err" in script
        assert any("errorlevel" in l.lower() for l in script.splitlines())

    def test_ends_with_exit(self):
        script = render_script(
            commands=["asm.exe foo"],
            sentinels={"ok": "build.ok", "err": "build.err", "exitcode": "exitcode.txt"},
            log="build.log",
        )
        last = [l for l in script.splitlines() if l.strip()][-1]
        assert last.strip().lower().startswith("exit")

    def test_echo_off_and_log_init(self):
        script = render_script(
            commands=["asm.exe foo"],
            sentinels={"ok": "build.ok", "err": "build.err", "exitcode": "exitcode.txt"},
            log="build.log",
        )
        assert "@echo off" in script
        # log is truncated at script start (fresh log per run, then appended to)
        assert any(l.strip().startswith("break") or "> build.log" in l or "type nul" in l.lower()
                   for l in script.splitlines())

    def test_custom_sentinel_names_respected(self):
        script = render_script(
            commands=["cmd1"],
            sentinels={"ok": "OK.flag", "err": "ERR.flag", "exitcode": "CODE.txt"},
            log="LOG.txt",
        )
        assert "OK.flag" in script and "ERR.flag" in script and "CODE.txt" in script
        assert "build.ok" not in script and "build.err" not in script
