"""Build-time tool availability diagnostics (user report: bare
"系统找不到指定的路径" when sdk/tools/ is not yet provisioned).

Build must fail with an actionable CRODEV-BUILD error naming the exact
missing executable and how to fix it (contract §12) — never leak a bare
OS error. Tool paths in [tools] resolve against the SDK root first
(sdk/README.md: tool paths are sdk-root-relative), with a project-root
fallback for legacy kits.
"""
from __future__ import annotations

import hashlib
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.builder import run_build  # noqa: E402
from dosforge.errors import CrodevError  # noqa: E402
from dosforge.init import run_init  # noqa: E402


def _sha(b: bytes) -> str:
    return "sha256:" + hashlib.sha256(b).hexdigest()


def _write_crlf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


FAKE_ASM = (
    "@echo off\r\n"
    "if \"%~2\"==\"\" exit /b 2\r\n"
    "type nul > \"%~2\"\r\n"
    "exit /b 0\r\n"
)
FAKE_DOSBOX = (
    "@echo off\r\n"
    ":loop\r\n"
    "if \"%~1\"==\"\" goto done\r\n"
    "if \"%~1\"==\"-c\" (\r\n"
    "  call %~2 || exit /b 1\r\n"
    ")\r\n"
    "shift\r\n"
    "goto loop\r\n"
    ":done\r\n"
    "exit /b 0\r\n"
)


def make_kit(tmp_path: Path, *, provision_asm: bool, provision_dosbox: bool = True) -> Path:
    """Kit with sdk-RELATIVE [tools] paths; tools provisioned or not."""
    kit = tmp_path / "kit"
    if provision_asm:
        _write_crlf(kit / "sdk" / "tools" / "f_asm.bat", FAKE_ASM)
    if provision_dosbox:
        _write_crlf(kit / "sdk" / "tools" / "f_dosbox.bat", FAKE_DOSBOX)
    _write_crlf(kit / "sdk" / "toolchains" / "fakec" / "toolchain.toml", textwrap.dedent(f"""\
        id = "fakec"
        display_name = "Fake C Toolchain"
        config_version = "1.0.0"

        [phases]
        order = ["assemble", "link"]

        [phases.assemble]
        commands = [["asm", "{{#asm_sources}}", "-o", "{{obj_dir}}/{{item_stem}}.obj"]]

        [phases.link]
        commands = [["dosbox", "-c", "copy /b {{start_obj}} {{output}}"]]

        [tools]
        asm_dir = "tools"

        [tools.asm]
        path = "{{asm_dir}}/f_asm.bat"
        type = "windows"

        [tools.dosbox]
        path = "{{asm_dir}}/f_dosbox.bat"
        type = "windows"

        [model_discovery]
        models_dir = "toolchains/fakec/models"

        [build]
        output = "out/app.exe"
        log = "build/build.log"
        timeout_seconds = 60

        [build.sentinels]
        ok = "build.ok"
        err = "build.err"
        exitcode = "exitcode.txt"

        [build.phases]
        assemble = [["asm", "{{#asm_sources}}", "-o", "{{obj_dir}}/{{item_stem}}.obj"]]
        link = [["dosbox", "-c", "copy /b {{kit_root}}/sdk/tools/fakec/lib/start.obj {{output}}"]]

        [sources]
        asm_sources = ["toolchains/fakec/medium/template/asm_main.asm"]
    """))
    start_obj = b"FAKEC-START"
    _write_crlf(kit / "sdk" / "toolchains" / "fakec" / "models" / "medium.toml", textwrap.dedent(f"""\
        id = "medium"
        display_name = "FakeC Medium"
        config_version = "1.0.0"
        toolchain = "fakec"

        [abi]
        pointer_width = 32
        return_instruction = "ret"

        [template]
        path = "toolchains/fakec/medium/template/asm_main.asm"
        model_marker = "MODEL: MEDIUM"

        [assets]
        start_obj = "{(kit / "sdk/tools/fakec/lib/start.obj").as_posix()}"
        hashes = {{ start_obj = "{_sha(start_obj)}" }}

        [phase_overrides]
        c_flags = "-mm"
    """))
    (kit / "sdk" / "tools" / "fakec" / "lib").mkdir(parents=True)
    (kit / "sdk" / "tools" / "fakec" / "lib" / "start.obj").write_bytes(start_obj)
    _write_crlf(kit / "sdk" / "toolchains" / "fakec" / "medium" / "template" / "asm_main.asm",
                "; MODEL: MEDIUM\r\nbits 16\r\n")
    return kit


class TestMissingToolDiagnostics:
    def test_missing_native_tool_gives_actionable_error(self, tmp_path):
        kit = make_kit(tmp_path, provision_asm=False)
        proj = tmp_path / "proj"
        run_init(proj, kit_root=kit, toolchain="fakec", model="medium")
        with pytest.raises(CrodevError) as ei:
            run_build(proj)
        err = ei.value
        assert err.code == "CRODEV-BUILD-005"
        # names the missing executable, not a bare OS error
        assert "f_asm.bat" in err.message
        assert err.file and "f_asm.bat" in err.file
        # actionable: tells the user where to put it / what to fix
        assert err.hint and ("toolchain.toml" in err.hint or "tools/" in err.hint)

    def test_missing_dosbox_gives_actionable_error(self, tmp_path):
        kit = make_kit(tmp_path, provision_asm=True, provision_dosbox=False)
        proj = tmp_path / "proj"
        run_init(proj, kit_root=kit, toolchain="fakec", model="medium")
        with pytest.raises(CrodevError) as ei:
            run_build(proj)
        err = ei.value
        assert err.code == "CRODEV-BUILD-005"
        assert "f_dosbox.bat" in err.message

    def test_sdk_relative_tool_resolves_and_builds(self, tmp_path):
        """[tools] relative paths resolve against the SDK root, so a tool
        provisioned under sdk/tools/ is found even though build runs with
        cwd = project root."""
        kit = make_kit(tmp_path, provision_asm=True)
        proj = tmp_path / "proj"
        run_init(proj, kit_root=kit, toolchain="fakec", model="medium")
        result = run_build(proj)
        assert result["ok"] is True
