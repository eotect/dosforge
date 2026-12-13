"""Regression: a bare DOS-tool command that carries a ``-c`` argument must
stay ONE command.

``-c`` is dosbox's "run this DOS command" switch, but it is also an
ordinary flag for other tools — tcc/wcc take ``-c`` as "compile only",
ntvdm32 takes ``-c`` as its own argument. Routing used to treat any
command containing ``-c`` as a dosbox argv, which shredded a bare
``[tcc, -ms, -c, -nbuild, main.c]`` into three separate DOS commands
(``-ms``, ``-nbuild``, ``main.c``) and dropped the executable itself.

The fix: dosbox form is recognised by the FIRST token only (resolved
against [tools.X] paths), never by the presence of ``-c``.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.builder import load_expanded  # noqa: E402
from dosforge.config import default_sdk_dir  # noqa: E402


def _is_dosbox_container(raw: list, tool_tables: dict) -> bool:
    """Mirror of builder._is_dosbox_container — first token decides."""
    if not isinstance(raw, list) or not raw:
        return False
    tok = str(raw[0])
    for name, tbl in tool_tables.items():
        if not isinstance(tbl, dict):
            continue
        p = str(tbl.get("path", ""))
        if not p:
            continue
        if tok == p or Path(tok).name.lower() == Path(p).name.lower():
            return name == "dosbox"
    return Path(tok).name.lower() in ("dosbox", "dosbox.exe", "dosbox-x.exe")


class TestBareToolCommandKeepsItsDashC:
    """A ``-c`` flag on a non-dosbox tool must not fragment the command."""

    def _project(self, tmp_path: Path) -> Path:
        """Write a minimal project whose compile phase is a bare tcc call."""
        sdk = default_sdk_dir()
        proj = tmp_path / "dashc"
        proj.mkdir()
        (proj / "crodev.toml").write_text(
            'schema_version = "2.0"\n'
            '\n[project]\nname = "dashc"\n'
            '\n[toolchain]\nid = "tc201"\nconfig_version = "2.0.0"\n'
            '\n[model]\nid = "small"\nconfig_version = "2.0.0"\n'
            '\n[path]\ndos_sdk_drive = "d"\ndos_sdk_path = "{dos_sdk_drive}:/"\n'
            'dos_work_drive = "c"\n'
            '\n[tools]\ntcc_dir = "{dos_sdk_path}/tc201"\n'
            '\n[tools.tcc]\npath = "{tcc_dir}/tcc.exe"\ntype = "dos"\n'
            '\n[sources]\nc_sources = ["main.c"]\n'
            '\n[build]\nobj_dir = "build"\noutput = "out/app.exe"\n'
            '\n[build.sentinels]\nok = "build.ok"\nerr = "build.err"\n'
            'exitcode = "exitcode.txt"\n'
            '\n[build.phases]\n'
            'compile = [["tcc", "-ms", "-c", "-n{obj_dir}", "{#c_sources}"]]\n',
            encoding="utf-8",
        )
        (proj / "main.c").write_text("int main(void){return 0;}\n",
                                     encoding="utf-8")
        return proj

    def test_bare_tcc_command_survives_evaluation(self, tmp_path):
        proj = self._project(tmp_path)
        exp = load_expanded(proj, sdk_dir=default_sdk_dir())
        compile_cmds = exp["phases"]["compile"]

        assert len(compile_cmds) == 1, (
            f"compile must stay ONE command, got {compile_cmds}")
        cmd = compile_cmds[0]
        assert Path(str(cmd[0])).name.lower() == "tcc.exe", (
            f"the executable must be the first token, got {cmd}")
        assert "-c" in cmd, "the -c flag itself must survive"
        assert "main.c" in cmd, "the source must survive"
        # and the router must NOT classify it as a dosbox container
        assert not _is_dosbox_container(cmd, exp["tools"]), (
            "a bare tcc call is not a dosbox container")

    def test_dosbox_wrapped_command_is_still_a_container(self, tmp_path):
        """The fix must not break genuine dosbox argv (mount + -c chain)."""
        sdk = default_sdk_dir()
        proj = tmp_path / "wrapped"
        proj.mkdir()
        (proj / "crodev.toml").write_text(
            'schema_version = "2.0"\n'
            '\n[project]\nname = "wrapped"\n'
            '\n[toolchain]\nid = "tc201"\nconfig_version = "2.0.0"\n'
            '\n[model]\nid = "small"\nconfig_version = "2.0.0"\n'
            '\n[path]\ndos_sdk_drive = "d"\ndos_sdk_path = "{dos_sdk_drive}:/"\n'
            'dos_work_drive = "c"\n'
            '\n[tools]\ntcc_dir = "{dos_sdk_path}/tc201"\n'
            '\n[tools.dosbox]\npath = "{sdk_tools_dir}/dosbox-x/dosbox-x.exe"\n'
            'type = "windows"\n'
            '\n[tools.tcc]\npath = "{tcc_dir}/tcc.exe"\ntype = "dos"\n'
            '\n[sources]\nc_sources = ["main.c"]\n'
            '\n[build]\nobj_dir = "build"\noutput = "out/app.exe"\n'
            '\n[build.sentinels]\nok = "build.ok"\nerr = "build.err"\n'
            'exitcode = "exitcode.txt"\n'
            '\n[build.phases]\n'
            'compile = [["dosbox", "-c", "{tcc} -ms -c -n{obj_dir} main.c"]]\n',
            encoding="utf-8",
        )
        (proj / "main.c").write_text("int main(void){return 0;}\n",
                                     encoding="utf-8")
        exp = load_expanded(proj, sdk_dir=sdk)
        cmd = exp["phases"]["compile"][0]
        assert _is_dosbox_container(cmd, exp["tools"]), (
            f"dosbox argv must still be recognised, got {cmd}")
