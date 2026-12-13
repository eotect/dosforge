"""A phase command that names a plain PATH program must be allowed.

``[tools]`` is the place to declare paths and types for the compilers and
DOS tools a project uses, but not every command in a phase is a toolchain
binary. ``ntvdm32 -c out/app.com`` runs a DOS COM in the Windows NT
virtual DOS machine; it lives on PATH and needs no [tools.X] entry.

Refusing such a phase up front (CFG-003 "tool ... is not defined") is
wrong: the OS already reports a clear error if the program is genuinely
missing, so the build should just try to run it.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.builder import load_expanded  # noqa: E402
from dosforge.config import default_sdk_dir  # noqa: E402
from dosforge.errors import CrodevError  # noqa: E402


class TestUndeclaredPhaseCommandIsAPathCommand:
    def _project(self, tmp_path: Path, phase_cmd: str) -> Path:
        proj = tmp_path / "pathcmd"
        proj.mkdir()
        (proj / "crodev.toml").write_text(
            'schema_version = "2.0"\n'
            '\n[project]\nname = "pathcmd"\ntool_version = "0.1.0"\n'
            '\n[toolchain]\nid = "nasm"\nconfig_version = "1.0.0"\n'
            '\n[model]\nid = "dos"\nconfig_version = "1.0.0"\n'
            '\n[path]\ndos_sdk_drive = "d"\ndos_sdk_path = "{dos_sdk_drive}:/"\n'
            'dos_work_drive = "c"\n'
            '\n[tools]\nnasm_dir = "{sdk_tools_dir}/nasm"\n'
            '\n[tools.nasm]\npath = "{nasm_dir}/nasm.exe"\ntype = "windows"\n'
            '\n[sources]\nasm_sources = ["main.asm"]\n'
            '\n[build]\nobj_dir = "build"\noutput = "out/app.com"\n'
            '\n[build.sentinels]\nok = "build.ok"\nerr = "build.err"\n'
            'exitcode = "exitcode.txt"\n'
            '\n[build.phases]\n'
            f'run = [[{phase_cmd}]]\n',
            encoding="utf-8",
        )
        (proj / "main.asm").write_text("org 100h\nmov ax,4c00h\nint 21h\n",
                                       encoding="utf-8")
        return proj

    def test_path_command_does_not_raise_cfg_003(self, tmp_path):
        proj = self._project(tmp_path, '"ntvdm32", "-c", "{output}"')
        # must not raise — the command is a PATH program, not a [tools.X]
        exp = load_expanded(proj, sdk_dir=default_sdk_dir())
        run_cmd = exp["phases"]["run"][0]
        assert run_cmd[0] == "ntvdm32", (
            f"the PATH command must survive untouched, got {run_cmd}")

    def test_declared_tool_still_resolves_to_its_path(self, tmp_path):
        """The relaxed rule must not stop [tools.X] expansion working."""
        proj = self._project(tmp_path, '"nasm", "-v"')
        exp = load_expanded(proj, sdk_dir=default_sdk_dir())
        run_cmd = exp["phases"]["run"][0]
        assert run_cmd[0].endswith("nasm.exe"), (
            f"a declared tool must expand to its path, got {run_cmd}")
