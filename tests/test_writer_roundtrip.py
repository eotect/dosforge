"""Regression: the TOML writer must round-trip every string byte-exact.

User-reported: a DOS command line with backslashes ("d:\\tools\\tc201\\tcc.exe ...")
was rewritten to forward slashes by _render_value's backslash->slash
conversion, so upgrade-model-config froze a DIFFERENT string than
merge_configs expands -> permanent CRODEV-CFG-007 drift.
"""
from __future__ import annotations

import sys
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.writer import write_project  # noqa: E402


MINIMAL = {
    "schema_version": "2.0",
    "project": {"name": "rt", "description": "", "tool_version": "0.1.0"},
    "toolchain": {"id": "t", "config_version": "1.0.0",
                  "config_hash": "sha256:" + "0" * 64},
    "model": {"id": "m", "config_version": "1.0.0",
              "config_hash": "sha256:" + "0" * 64},
    "build": {"entry": "a.asm", "obj": "build/a.obj", "output": "out/x.exe",
              "log": "build/build.log", "timeout_seconds": 60,
              "sentinels": {"ok": "ok", "err": "err", "exitcode": "ec"}},
    "path": {"require_ascii": True, "require_short": False, "forbid_spaces": True},
}


def make_project(tmp_path: Path, extra: dict) -> Path:
    (tmp_path / ".crodev").mkdir(parents=True, exist_ok=True)
    (tmp_path / "crodev.toml").write_text('schema_version = "2.0"\n', encoding="utf-8")
    import copy
    data = copy.deepcopy(MINIMAL)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(data.get(k), dict):
            data[k].update(v)
        else:
            data[k] = v
    write_project(tmp_path, data, backup=False)
    return tmp_path / "crodev.toml"


class TestRoundTrip:
    def test_backslash_command_line_round_trips(self, tmp_path):
        dos_cmd = "d:\\tools\\tc201\\tcc.exe -ms -c -nd main.c"
        extra = {"model": {"phases": {"compile": [["tools/dosbox-x/dosbox-x.exe",
                                                   "-c", dos_cmd]]}}}
        path = make_project(tmp_path, extra)
        with open(path, "rb") as f:
            parsed = tomllib.load(f)
        frozen_cmd = parsed["model"]["phases"]["compile"][0][2]
        assert frozen_cmd == dos_cmd, (
            f"writer corrupted the command: {frozen_cmd!r} != {dos_cmd!r}")

    def test_upgrade_refreeze_is_stable(self, tmp_path):
        """freeze -> write -> read -> freeze again must be idempotent."""
        from dosforge.writer import write_project
        argv = [["tools/dosbox-x/dosbox-x.exe", "-c",
                 "d:\\tools\\tc201\\tcc.exe -ms -c -nd main.c"],
                ["tools/dosbox-x/dosbox-x.exe", "-c",
                 "copy /y main.obj main_s.obj >nul"]]
        extra = {"model": {"phases": {"compile": argv}}}
        p1 = make_project(tmp_path / "a", extra)
        with open(p1, "rb") as f:
            parsed1 = tomllib.load(f)
        write_project(tmp_path / "a", parsed1, backup=False)
        with open(p1, "rb") as f:
            parsed2 = tomllib.load(f)
        assert parsed1["model"]["phases"] == parsed2["model"]["phases"], (
            "second freeze changed values: TOML writer not byte-exact")
