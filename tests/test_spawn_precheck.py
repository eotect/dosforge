"""Every local-tool spawn site must precheck the executable path BEFORE
launching (contract §11/§12 — user directive: 运行之前检测路径，不存在提示用户).

Audit of spawn sites in the codebase:
  1. builder.py native phase: subprocess.run(argv)  — argv[0] must exist
  2. builder.py DOS phase: run_dosbox(dosbox_path)  — guarded inside
  3. dosbox.py run_dosbox: subprocess.Popen          — has its own guard
  4. cli.py run_command run-phase re-execution: same _run_phase path

These tests force each site with a MISSING executable and assert the
failure is a named-file CRODEV error, never a bare OS error.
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
from dosforge.cli import run_command  # noqa: E402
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


def make_kit(tmp_path: Path, *, with_run_phase: bool = False) -> Path:
    """Full fake kit with everything EXCEPT the native asm tool."""
    kit = tmp_path / "kit"
    _write_crlf(kit / "sdk" / "tools" / "f_dosbox.bat", FAKE_DOSBOX)
    run_extra = ""
    if with_run_phase:
        run_extra = textwrap.dedent("""\

            [phases.run]
            commands = [["dosbox", "-c", "copy /y {output} {output}.run"]]
        """)
    _write_crlf(kit / "sdk" / "toolchains" / "fakec" / "toolchain.toml", textwrap.dedent(f"""\
        id = "fakec"
        display_name = "Fake C Toolchain"
        config_version = "1.0.0"

        [phases]
        order = ["assemble", "link"{', "run"' if with_run_phase else ''}]

        [phases.assemble]
        commands = [["asm", "{{#asm_sources}}", "-o", "{{obj_dir}}/{{item_stem}}.obj"]]

        [phases.link]
        commands = [["dosbox", "-c", "copy /y {{output}} {{output}}.run"]]
{run_extra}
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
        link = [["dosbox", "-c", "copy /y {{output}} {{output}}.run"]]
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

        [phase_overrides.link]
        tool = "dosbox"
        args = ["-c", "copy /b {{start_obj}} {{obj}} && copy /y {{obj}} {{output}}"]
    """))
    (kit / "sdk" / "tools" / "fakec" / "lib").mkdir(parents=True)
    (kit / "sdk" / "tools" / "fakec" / "lib" / "start.obj").write_bytes(start_obj)
    _write_crlf(kit / "sdk" / "toolchains" / "fakec" / "medium" / "template" / "asm_main.asm",
                "; MODEL: MEDIUM\r\nbits 16\r\n")
    return kit


class TestNativePhasePrecheck:
    def test_native_spawn_site_names_missing_tool(self, tmp_path):
        """Site 1: builder native subprocess.run — precheck fires first."""
        kit = make_kit(tmp_path)
        proj = tmp_path / "proj"
        run_init(proj, kit_root=kit, toolchain="fakec", model="medium")
        with pytest.raises(CrodevError) as ei:
            run_build(proj)
        err = ei.value
        assert err.code == "CRODEV-BUILD-005"
        assert "f_asm.bat" in err.message
        assert err.hint  # actionable, §12

    def test_no_bare_os_error_leaks(self, tmp_path):
        """The failure must never be FileNotFoundError from subprocess."""
        kit = make_kit(tmp_path)
        proj = tmp_path / "proj"
        run_init(proj, kit_root=kit, toolchain="fakec", model="medium")
        try:
            run_build(proj)
            pytest.fail("expected CrodevError")
        except CrodevError:
            pass  # the ONLY acceptable failure type
        except FileNotFoundError as exc:
            pytest.fail(f"bare OS error leaked from a spawn site: {exc}")


class TestDosboxSpawnPrecheck:
    def test_dosbox_guard_names_missing_path(self, tmp_path):
        """Site 3: dosbox.py Popen — run_dosbox's own guard fires with a
        named-file CRODEV error when the executable is absent."""
        from dosforge.dosbox import run_dosbox
        script = tmp_path / "s.bat"
        script.write_text("@echo off\r\nexit 0\r\n", encoding="utf-8", newline="")
        with pytest.raises(CrodevError) as ei:
            run_dosbox(tmp_path / "nope" / "ghost.exe", [("c", tmp_path)],
                       script, timeout_seconds=5)
        assert ei.value.code == "CRODEV-DOSBOX-002"
        assert "ghost.exe" in ei.value.message


class TestRunPhasePrecheck:
    def test_run_command_missing_tool_same_diagnosis(self, tmp_path):
        """Site 4: dosforge run (run-phase re-execution) inherits the same
        precheck — no bare OS error when tools are absent."""
        kit = make_kit(tmp_path, with_run_phase=True)
        proj = tmp_path / "proj"
        run_init(proj, kit_root=kit, toolchain="fakec", model="medium")
        try:
            run_command(proj)
            pytest.fail("expected CrodevError")
        except CrodevError as exc:
            assert exc.code == "CRODEV-BUILD-005"
            assert "f_asm.bat" in exc.message
        except FileNotFoundError as exc:
            pytest.fail(f"bare OS error leaked from run_command: {exc}")
