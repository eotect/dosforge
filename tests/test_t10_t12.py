"""T-10 + T-12 contract tests (§14).

T-10: adding a NEW toolchain via configuration only (no code changes)
must make it visible to list-toolchains and buildable end-to-end via
init -> build.

T-12: the tool source must contain NO project-specific literals
(model names, asset names, default output paths) — everything comes
from configuration (§15 零硬编码).
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
import textwrap
from pathlib import Path

from dosforge.builder import run_build
from dosforge.cli import list_toolchain_ids
from dosforge.init import run_init


def _sha(b: bytes) -> str:
    return "sha256:" + hashlib.sha256(b).hexdigest()


def _write_crlf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


class TestT10NewToolchainViaConfigOnly:
    def test_new_toolchain_discoverable_and_buildable(self, tmp_path):
        """Add a 'fakec' toolchain purely as config+assets, then use it."""
        kit = tmp_path / "kit"
        # stand-alone tools (fake assembler + fake dosbox)
        _write_crlf(kit / "tools" / "f_dosbox.bat",
                    "@echo off\r\n:loop\r\nif \"%~1\"==\"\" goto done\r\n"
                    "if \"%~1\"==\"-c\" (\r\n"
                    "  call %~2 || exit /b 1\r\n"
                    ")\r\nshift\r\ngoto loop\r\n"
                    ":done\r\n"
                    'if exist out\\app.exe type nul > build\\build.ok\r\n'
                    "exit /b 0\r\n")
        _write_crlf(kit / "tools" / "f_asm.bat",
                    "@echo off\r\nif \"%~2\"==\"\" exit /b 2\r\n"
                    "type nul > \"%~2\"\r\nexit /b 0\r\n")
        dos = (kit / "tools" / "f_dosbox.bat").as_posix()
        asm = (kit / "tools" / "f_asm.bat").as_posix()

        # NEW toolchain "fakec" — configuration only
        _write_crlf(kit / "sdk" / "toolchains" / "fakec" / "toolchain.toml", textwrap.dedent(f"""\
            id = "fakec"
            display_name = "Fake C Toolchain"
            config_version = "1.0.0"

            [phases]
            order = ["assemble", "link"]

            [phases.assemble]
            commands = [["asm", "{{#asm_sources}}", "{{obj_dir}}/{{item_stem}}.obj"]]

            [phases.link]
            commands = [["linker", "-c", "copy /b {{start_obj}} {{output}}"]]

            [tools]
            asm = "{asm}"
            linker = "{dos}"
            dosbox = "{dos}"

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
            assemble = [["asm", "{{#asm_sources}}", "{{obj_dir}}/{{item_stem}}.obj"]]
            link = [["linker", "-c", "copy /b {{kit_root}}/sdk/fakec/medium/lib/start.obj {{output}}"]]

            [sources]
            asm_sources = ["fakec/medium/template/asm_main.asm"]
        """))
        # its model
        _write_crlf(kit / "sdk" / "toolchains" / "fakec" / "models" / "medium.toml", textwrap.dedent(f"""\
            id = "medium"
            display_name = "FakeC Medium"
            config_version = "1.0.0"
            toolchain = "fakec"

            [abi]
            pointer_width = 32
            return_instruction = "ret"

            [template]
            path = "fakec/medium/template/asm_main.asm"
            model_marker = "MODEL: MEDIUM"

            [assets]
            start_obj = "{(kit / "sdk/fakec/medium/lib/start.obj").as_posix()}"
            hashes = {{ start_obj = "{_sha(b'FAKEC-START')}" }}
        """))
        # its assets + template
        (kit / "sdk" / "fakec" / "medium" / "lib").mkdir(parents=True)
        (kit / "sdk" / "fakec" / "medium" / "lib" / "start.obj").write_bytes(b"FAKEC-START")
        _write_crlf(kit / "sdk" / "fakec" / "medium" / "template" / "asm_main.asm",
                    "; MODEL: MEDIUM\r\nbits 16\r\n")

        # discovery sees it WITHOUT any code change
        assert "fakec" in list_toolchain_ids(kit)

        # init + build end-to-end
        proj = tmp_path / "fakec-proj"
        run_init(proj, kit_root=kit, toolchain="fakec", model="medium")
        result = run_build(proj)
        assert result["ok"] is True


class TestT12NoHardcodedLiterals:
    TOOL_SOURCE = [Path("dosforge")]  # directory: scan recursively

    BANNED = [
        "tc201", "openwatcom", "c0l.obj", "main_l.obj", "cl.lib",
        "dist/app.exe", '"small"', '"large"', '"huge"', '"flat"',
    ]

    def _source_files(self):
        repo = Path(__file__).resolve().parent.parent
        checker = (repo / "scripts" / "check_no_hardcode.py").resolve()
        files = []
        d = repo / "dosforge"
        if d.is_dir():
            files.extend(d.rglob("*.py"))
        main = repo / "dosforge"
        if main.is_file():
            files.append(main)
        # the checker itself necessarily contains the banned patterns (they
        # ARE its data); it is not tool behavior — exclude it
        return [f for f in files if f.resolve() != checker]

    def test_t12_no_project_literals_in_tool_source(self):
        violations = []
        for f in self._source_files():
            text = f.read_text(encoding="utf-8")
            for lit in self.BANNED:
                if lit in text:
                    violations.append(f"{f.name}: {lit!r}")
        assert violations == [], "hardcoded project literals found: " + "; ".join(violations)

    def test_t12_grep_script_exists_and_passes(self, tmp_path):
        """The standalone grep check (scripts/check_no_hardcode.py) exits 0."""
        repo = Path(__file__).resolve().parent.parent
        script = repo / "scripts" / "check_no_hardcode.py"
        assert script.is_file(), "scripts/check_no_hardcode.py must exist (§16)"
        r = subprocess.run([sys.executable, str(script)], cwd=repo, capture_output=True, text=True)
        assert r.returncode == 0, f"grep check failed:\n{r.stdout}\n{r.stderr}"
