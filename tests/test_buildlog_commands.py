"""Every command executed during a build must be logged to build.log
(user directive: log every command execute in build.log).

Native phases append "[<phase>] cmd: <full command line>" before running;
DOS phases get the same header inside the generated batch (echo into the
log) plus the native-level header. This makes build.log a complete
replay script for debugging.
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
    "echo fake-asm-ran >> \"%~2.log\"\r\n"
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


def make_kit(tmp_path: Path) -> Path:
    kit = tmp_path / "kit"
    _write_crlf(kit / "sdk" / "tools" / "f_asm.bat", FAKE_ASM)
    _write_crlf(kit / "sdk" / "tools" / "f_dosbox.bat", FAKE_DOSBOX)
    _write_crlf(kit / "sdk" / "toolchains" / "fakec" / "toolchain.toml", textwrap.dedent(f"""\
        id = "fakec"
        display_name = "Fake C Toolchain"
        config_version = "2.0.0"

        [phases]
        order = ["assemble", "link"]

        [phases.assemble]
        commands = [["asm", "{{#asm_sources}}", "-o", "{{obj_dir}}/{{item_stem}}.obj"]]

        [phases.link]
        commands = [["dosbox", "-c", "copy /b {{start_obj}}+{{+asm_objects}} {{output}}"]]

        [tools]
        asm = "tools/f_asm.bat"
        dosbox = "tools/f_dosbox.bat"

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

        [build.defines]
        asm_objects = "$BUILD({{asm_sources}},+,{{obj_dir}},/\\\\.asm$/,.obj)"

        [build.phases]
        assemble = [["asm", "{{#asm_sources}}", "-o", "{{obj_dir}}/{{item_stem}}.obj"]]
        link = [["dosbox", "-c", "copy /b {{kit_root}}/sdk/tools/fakec/lib/start.obj+{{+asm_objects}} {{output}}"]]

        [sources]
        asm_sources = ["toolchains/fakec/medium/template/asm_main.asm"]
    """))
    start_obj = b"FAKEC-START"
    _write_crlf(kit / "sdk" / "toolchains" / "fakec" / "models" / "medium.toml", textwrap.dedent(f"""\
        id = "medium"
        display_name = "FakeC Medium"
        config_version = "2.0.0"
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


class TestBuildLogCommands:
    def test_native_phase_logs_command_line(self, tmp_path):
        kit = make_kit(tmp_path)
        proj = tmp_path / "proj"
        run_init(proj, kit_root=kit, toolchain="fakec", model="medium")
        run_build(proj)
        log = (proj / "build" / "build.log").read_text(encoding="utf-8", errors="replace")
        assert "[assemble] cmd:" in log, "native command line missing from build.log"
        # the logged command must include the actual executable + rendered args
        assert "f_asm.bat" in log
        assert "{entry}" not in log, "unrendered placeholder leaked into log"

    def test_dos_phase_logs_command_line(self, tmp_path):
        kit = make_kit(tmp_path)
        proj = tmp_path / "proj"
        run_init(proj, kit_root=kit, toolchain="fakec", model="medium")
        run_build(proj)
        log = (proj / "build" / "build.log").read_text(encoding="utf-8", errors="replace")
        assert "[link] cmd:" in log, "DOS command line missing from build.log"
        assert "tlink" in log or "copy" in log

    def test_log_is_full_replay_in_order(self, tmp_path):
        kit = make_kit(tmp_path)
        proj = tmp_path / "proj"
        run_init(proj, kit_root=kit, toolchain="fakec", model="medium")
        run_build(proj)
        log = (proj / "build" / "build.log").read_text(encoding="utf-8", errors="replace")
        i_asm = log.index("[assemble] cmd:")
        i_link = log.index("[link] cmd:")
        assert i_asm < i_link, "commands must appear in phase execution order"

    def test_failed_native_phase_still_logs_command(self, tmp_path):
        """Diagnostics value is highest on failure: the failing command line
        must already be in the log before the error."""
        kit = make_kit(tmp_path)
        # sabotage the asm tool to fail
        (kit / "sdk" / "tools" / "f_asm.bat").write_text(
            "@echo off\r\nexit /b 3\r\n", encoding="utf-8", newline="")
        proj = tmp_path / "proj"
        run_init(proj, kit_root=kit, toolchain="fakec", model="medium")
        from dosforge.errors import CrodevError
        with pytest.raises(CrodevError):
            run_build(proj)
        log = (proj / "build" / "build.log").read_text(encoding="utf-8", errors="replace")
        assert "[assemble] cmd:" in log
