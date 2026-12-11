"""Shared fixtures: a mock crodev-kit with a fake toolchain that runs on
bare Windows (no DOSBox, no real assembler). The fake "dosbox" batch
executes the generated DOS script directly (cmd call), so the full
build pipeline can be exercised end-to-end in tests (T-10 contract:
mock toolchain must be build-executable).

Tool mapping follows §9.1: tools map NAME -> executable PATH only;
flags live in phase args.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

FAKE_DOSBOX = (
    "@echo off\r\n"
    'echo %* > "%~dp0dosbox_argv.txt"\r\n'
    ":loop\r\n"
    'if "%~1"=="" goto done\r\n'
    'if not "%~1"=="-c" goto shift_on\r\n'
    "  call %~2 || exit /b 1\r\n"
    '  type nul > "%~dp0build.ok"\r\n'
    ":shift_on\r\n"
    "shift\r\n"
    "goto loop\r\n"
    ":done\r\n"
    "exit /b 0\r\n"
)

FAKE_ASM = (
    "@echo off\r\n"
    "rem fake assembler: usage fake_asm.bat <input> <output>\r\n"
    'if "%~2"=="" exit /b 2\r\n'
    'type nul > "%~f2"\r\n'
    "exit /b 0\r\n"
)


def sha(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def write_crlf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def write_toml(path: Path, lines: list[str]) -> None:
    write_crlf(path, "\r\n".join(lines))


@pytest.fixture()
def mock_kit(tmp_path):
    """Build a complete mock kit: toolchain + model + assets + fake tools.

    Layout follows contract §5.1 (crodev-kit):
      sdk/toolchains/mock/toolchain.toml
      sdk/toolchains/mock/models/default.toml
      sdk/mock/{lib,template}/          (assets + template)
      tools/fake_{dosbox,asm}.bat       (stand-ins)
    """
    kit = tmp_path / "kit"

    start_obj = b"START-OBJ-BYTES"
    rt_lib = b"RUNTIME-LIB-BYTES"
    main_obj = b"MAIN-OBJ-BYTES"

    write_crlf(kit / "tools" / "fake_dosbox.bat", FAKE_DOSBOX)
    write_crlf(kit / "tools" / "fake_asm.bat", FAKE_ASM)
    dosbox = (kit / "tools" / "fake_dosbox.bat").as_posix()
    asm = (kit / "tools" / "fake_asm.bat").as_posix()

    write_toml(kit / "sdk" / "toolchains" / "mock" / "toolchain.toml", [
        'id = "mock"',
        'display_name = "Mock Toolchain"',
        'config_version = "1.0.0"',
        '',
        '[phases]',
        'order = ["assemble", "link"]',
        '',
        '[phases.assemble]',
        'commands = [["asm", "{#asm_sources}", "-o", "{obj_dir}/{item_stem}.obj"]]',
        '',
        '[phases.link]',
        'commands = [["linker", "-c", "copy /b {start_obj}+{+asm_objects} {output}"]]',
        '',
        '[tools]',
        f'tools_dir = "{(kit / "tools").as_posix()}"',
        '',
        '[tools.asm]',
        'path = "{tools_dir}/fake_asm.bat"',
        'type = "windows"',
        '',
        '[tools.linker]',
        'path = "{tools_dir}/fake_dosbox.bat"',
        'type = "windows"',
        '',
        '[tools.dosbox]',
        'path = "{tools_dir}/fake_dosbox.bat"',
        'type = "windows"',
        '',
        '[model_discovery]',
        'models_dir = "toolchains/mock/models"',
        '',
        '[build]',
        'output = "out/app.exe"',
        'log = "build/build.log"',
        'timeout_seconds = 60',
        '',
        '[build.sentinels]',
        'ok = "build.ok"',
        'err = "build.err"',
        'exitcode = "exitcode.txt"',
        '',
        '[build.phases]',
        'assemble = [["asm", "{#asm_sources}", "-o", "{obj_dir}/{item_stem}.obj"]]',
        'link = [["linker", "-c", "copy /b {start_obj}+{+asm_objects} {output}"]]',
        '',
        '[sources]',
        'asm_main = ["../../mock/template/asm_main.asm"]',
    ])

    write_toml(kit / "sdk" / "toolchains" / "mock" / "models" / "default.toml", [
        'id = "default"',
        'display_name = "Mock Default"',
        'config_version = "1.0.0"',
        'toolchain = "mock"',
        '',
        '[abi]',
        'pointer_width = 16',
        'return_instruction = "ret"',
        'stack_cleanup_unit = 2',
        'notes = "mock model for tests"',
        '',
        '[template]',
        'path = "mock/template/asm_main.asm"',
        'model_marker = "MODEL: MOCK"',
        '',
        '[assets]',
        'start_obj = "sdk/mock/lib/start.obj"',
        'main_obj = "sdk/mock/lib/main.obj"',
        'runtime_lib = "sdk/mock/lib/rt.lib"',
        f'hashes = {{ start_obj = "{sha(start_obj)}", main_obj = "{sha(main_obj)}", runtime_lib = "{sha(rt_lib)}" }}',
        '',
        '[phase_overrides.link]',
        'tool = "dosbox"',
        'args = ["-c", "copy /b {start_obj}+{main_obj}+{runtime_lib} {obj} && copy /y {obj} {output}"]',
    ])

    (kit / "sdk" / "mock" / "lib").mkdir(parents=True)
    (kit / "sdk" / "mock" / "lib" / "start.obj").write_bytes(start_obj)
    (kit / "sdk" / "mock" / "lib" / "main.obj").write_bytes(main_obj)
    (kit / "sdk" / "mock" / "lib" / "rt.lib").write_bytes(rt_lib)
    write_crlf(kit / "sdk" / "mock" / "template" / "asm_main.asm",
               "; MODEL: MOCK\r\nbits 16\r\norg 100h\r\n")

    return kit


@pytest.fixture()
def mock_project(tmp_path, mock_kit):
    """A user project wired to the mock kit.

    [model.phases] is the init-style FROZEN expansion: tool alias resolved
    through [toolchain.tools], tool path + args as the executable argv
    (contract §4.2: 由 init 合并 toolchain + model 后固化).
    """
    proj = tmp_path / "proj"
    (proj / "build").mkdir(parents=True)
    (proj / "out").mkdir(parents=True)

    tc_cfg = (mock_kit / "sdk" / "toolchains" / "mock" / "toolchain.toml").read_bytes()
    m_cfg = (mock_kit / "sdk" / "toolchains" / "mock" / "models" / "default.toml").read_bytes()

    (proj / "asm_main.asm").write_text("bits 16\r\n", encoding="utf-8", newline="")

    dosbox = (mock_kit / "tools" / "fake_dosbox.bat").as_posix()
    asm = (mock_kit / "tools" / "fake_asm.bat").as_posix()

    write_toml(proj / "crodev.toml", [
        'schema_version = "2.0"',
        '',
        f'kit_root = "{mock_kit.as_posix()}"',
        '',
        '[project]',
        'name = "mockproj"',
        'description = "test project"',
        'created_at = "2026-12-02T00:00:00Z"',
        'tool_version = "0.1.0"',
        '',
        '[toolchain]',
        'id = "mock"',
        'config_version = "1.0.0"',
        f'config_hash = "{sha(tc_cfg)}"',
        '',
        '[model]',
        'id = "default"',
        'config_version = "1.0.0"',
        f'config_hash = "{sha(m_cfg)}"',
        '',
        '[build]',
        'entry = "asm_main.asm"',
        'obj = "build/asm_main.obj"',
        'output = "out/app.exe"',
        'map = "out/app.map"',
        'log = "build/build.log"',
        'timeout_seconds = 60',
        'sentinels = { ok = "build.ok", err = "build.err", exitcode = "exitcode.txt" }',
        '',
        '[path]',
        'require_ascii = true',
        'require_short = false',
        'forbid_spaces = true',
        '',
        '[toolchain.tools]',
        f'asm = "{asm}"',
        f'linker = "{dosbox}"',
        f'dosbox = "{dosbox}"',
        '',
        '[model.assets]',
        f'start_obj = "{(mock_kit / "sdk/mock/lib/start.obj").as_posix()}"',
        f'main_obj = "{(mock_kit / "sdk/mock/lib/main.obj").as_posix()}"',
        f'runtime_lib = "{(mock_kit / "sdk/mock/lib/rt.lib").as_posix()}"',
        '',
        '[model.phases]',
        f'assemble = [["{asm}", "{{entry}}", "{{obj}}"]]',
        f'link = [["{dosbox}", "-c", "copy /b {{start_obj}}+{{main_obj}}+{{runtime_lib}} {{obj}} && copy /y {{obj}} {{output}}"]]',
        '',
        '[hooks]',
        'pre_build = ""',
        'post_build = ""',
    ])
    return proj