"""[tools].dosbox_args: user-defined DOSBox-X launch options (contract §9.1
[tools] extension; user directive: 应该支持自定义dosbox-x.exe启动参数).

The chain (all config-driven, zero hardcode §15):
  kit toolchain.toml [tools].dosbox_args
    -> frozen into crodev.toml [toolchain.tools].dosbox_args (upgrade)
    -> builder splits it and passes run_dosbox(extra_args=...)
    -> build_dosbox_command inserts the options BEFORE the -c sequence.

Also: dosbox_args is an option string, NOT an executable — the
tool-existence precheck must skip it (CRODEV-BUILD-005 regression).
"""
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.builder import TOOL_OPTION_KEYS, _check_tools_available  # noqa: E402
from dosforge.dosbox import build_dosbox_command  # noqa: E402
from dosforge.errors import CrodevError  # noqa: E402


class TestDosboxArgsCommand:
    def test_extra_args_come_after_mounts(self, tmp_path):
        argv = build_dosbox_command(
            Path("dosbox-x.exe"),
            mounts=[("c", tmp_path)],
            script_path=tmp_path / "link.bat",
            dos_script_path="c:\\build\\link.bat",
            extra_args=["-fastlaunch", "-conf", "F:\\vms\\dbx.conf"],
        )
        # mounts precede user options (user -c commands may need the
        # drives); the -c injection sequence stays intact
        assert argv[1] == "-c"
        assert argv[2] == f"mount c {tmp_path}"
        assert argv[3:6] == ["-fastlaunch", "-conf", "F:\\vms\\dbx.conf"]

    def test_no_extra_args_keeps_baseline_shape(self, tmp_path):
        argv = build_dosbox_command(
            Path("dosbox-x.exe"),
            mounts=[("c", tmp_path)],
            script_path=tmp_path / "link.bat",
            dos_script_path="c:\\build\\link.bat",
        )
        assert argv[1] == "-c"

    def test_multi_token_string_is_split(self):
        # builder splits the frozen single string into argv tokens
        args = "-conf F:\\vms\\dosbox-x\\dosbox-x.conf -fastlaunch"
        from dosforge.builder import _split_args
        assert _split_args(args) == ["-conf", "F:\\vms\\dosbox-x\\dosbox-x.conf",
                                     "-fastlaunch"]


class TestDosboxArgsPrecheck:
    def test_option_key_skipped_by_tool_precheck(self, tmp_path):
        # dosbox_args holds OPTIONS not an exe path — precheck must not try
        # to resolve it as a file (user hit CRODEV-BUILD-005 on this)
        assert "dosbox_args" in TOOL_OPTION_KEYS
        tools = {
            "dosbox": "tools/dosbox-x/dosbox-x.exe",
            "dosbox_args": "-conf nowhere.conf",  # intentionally bogus path
        }
        # missing dosbox -> reported; dosbox_args never inspected
        with pytest.raises(CrodevError) as ei:
            _check_tools_available(tmp_path, tmp_path, tools)
        assert "dosbox_args" not in str(ei.value)
        assert "dosbox-x.exe" in str(ei.value)


class TestDosboxArgsEndToEnd:
    def test_frozen_args_reach_the_dosbox_argv(self, mock_project, mock_kit):
        # freeze custom options into the project and build with a fake
        # dosbox .bat that records its own argv — proves the whole chain
        # (toml -> freeze -> builder -> run) carries user options through
        toml = (mock_project / "crodev.toml").read_text(encoding="utf-8")
        marker = mock_kit / "tools" / "args_probe.txt"
        toml = toml.replace(
            'dosbox = "',
            f'dosbox_args = "-probe {marker.as_posix()}"\ndosbox = "',
            1,
        )
        (mock_project / "crodev.toml").write_text(toml, encoding="utf-8",
                                                  newline="")
        from dosforge.builder import run_build
        run_build(mock_project)
        # the fake dosbox .bat records its full argv next to itself; the
        # user option must appear there (frozen toml -> builder -> argv)
        argv_file = mock_kit / "tools" / "dosbox_argv.txt"
        assert argv_file.is_file(), "fake dosbox never recorded its argv"
        assert marker.as_posix() in argv_file.read_text(encoding="utf-8")
