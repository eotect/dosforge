"""End-to-end build tests against the mock kit (contract §10.1; covers
T-03, T-04, T-05, T-06, T-07, T-08 from §14).

The mock chain: assemble runs a native fake tool (python), link goes
through the fake dosbox batch which executes the generated DOS script.
"""
from __future__ import annotations

import hashlib
import re

import pytest

from dosforge.builder import run_build
from dosforge.errors import CrodevError


def _sha(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def _write_crlf(path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def _kit_path(mock_project):
    """Read kit_root from the project's crodev.toml (single config source)."""
    import tomllib
    data = tomllib.loads((mock_project / "crodev.toml").read_text(encoding="utf-8"))
    return __import__("pathlib").Path(data["kit_root"])


class TestBuildSuccess:
    def test_full_build_produces_output(self, mock_project):
        result = run_build(mock_project)
        assert result["ok"] is True
        # assemble produced its artifact
        print(f"Build dir: {mock_project / 'build'}")
        print(f"Build dir exists: {(mock_project / 'build').exists()}")
        print(f"Build dir contents: {list((mock_project / 'build').iterdir()) if (mock_project / 'build').exists() else 'N/A'}")
        print(f"asm_main.obj path: {mock_project / 'build' / 'asm_main.obj'}")
        print(f"asm_main.obj exists: {(mock_project / 'build' / 'asm_main.obj').exists()}")
        print(f"asm_main.obj absolute: {(mock_project / 'build' / 'asm_main.obj').absolute()}")
        print(f"asm_main.obj absolute exists: {(mock_project / 'build' / 'asm_main.obj').absolute().exists()}")
        assert (mock_project / "build" / "asm_main.obj").exists()
        # sentinel judged success
        assert (mock_project / "build" / "build.ok").exists()

    def test_build_is_repeatable(self, mock_project):
        run_build(mock_project)
        result = run_build(mock_project)  # second run over stale sentinels
        assert result["ok"] is True


class TestBuildValidationFailures:
    def test_t03_template_tamper_does_not_block_build(self, mock_project, mock_kit):
        # T-03 (revised): template is NOT a special section — builder does
        # not read template.path/marker at all; tampering the kit template
        # does NOT fail the build (identity lives in the model config and
        # the copied project sources, not a build-time gate)
        tpl = mock_kit / "sdk" / "mock" / "template" / "asm_main.asm"
        tpl.write_text("; MODEL: TAMPERED\r\nbits 16\r\n", encoding="utf-8", newline="")
        result = run_build(mock_project)
        assert result["ok"] is True

    def test_t04_missing_asset_fails(self, mock_project, mock_kit):
        # T-04: delete c0l.obj-equivalent -> ASSET-001
        (mock_kit / "sdk" / "mock" / "lib" / "start.obj").unlink()
        with pytest.raises(CrodevError) as ei:
            run_build(mock_project)
        assert ei.value.code == "CRODEV-ASSET-001"

    def test_t05_space_in_path_fails(self, tmp_path, mock_kit):
        # T-05: path with space -> PATH-001
        import shutil
        proj = tmp_path / "space project"
        src = tmp_path / "plain"
        # build a project under a spaced directory
        (tmp_path / "plain").mkdir()
        result_src = None
        from dosforge.builder import run_build as rb
        # create project via init-less manual copy of fixture logic: simplest
        # is to build the mock_project fixture at a clean path then rename
        # minimal manual project (same content as fixture but under spaced dir)
        tc_cfg = (mock_kit / "sdk" / "toolchains" / "mock" / "toolchain.toml").read_bytes()
        m_cfg = (mock_kit / "sdk" / "toolchains" / "mock" / "models" / "default.toml").read_bytes()
        proj.mkdir(parents=True)
        (proj / "build").mkdir()
        (proj / "out").mkdir()
        (proj / "asm_main.asm").write_text("asm\n", encoding="utf-8")
        _write_crlf(proj / "crodev.toml", f'''
schema_version = "2.0"
kit_root = "{mock_kit.as_posix()}"
[project]
name = "spaced"
[toolchain]
id = "mock"
config_version = "1.0.0"
config_hash = "{_sha(tc_cfg)}"
[model]
id = "default"
config_version = "1.0.0"
config_hash = "{_sha(m_cfg)}"
[build]
entry = "asm_main.asm"
obj = "build/asm_main.obj"
output = "out/app.exe"
log = "build/build.log"
timeout_seconds = 60
sentinels = {{ ok = "build.ok", err = "build.err", exitcode = "exitcode.txt" }}
[path]
require_ascii = true
require_short = false
forbid_spaces = true
[toolchain.tools]
asm = "{(mock_kit / 'tools' / 'fake_asm.bat').as_posix()}"
linker = "{(mock_kit / 'tools' / 'fake_dosbox.bat').as_posix()}"
dosbox = "{(mock_kit / 'tools' / 'fake_dosbox.bat').as_posix()}"
[model.assets]
start_obj = "{(mock_kit / 'sdk/mock/lib/start.obj').as_posix()}"
main_obj = "{(mock_kit / 'sdk/mock/lib/main.obj').as_posix()}"
runtime_lib = "{(mock_kit / 'sdk/mock/lib/rt.lib').as_posix()}"
[model.phases]
assemble = [["{(mock_kit / 'tools' / 'fake_asm.bat').as_posix()}", "{{entry}}", "{{obj}}"]]
link = [["{(mock_kit / 'tools' / 'fake_dosbox.bat').as_posix()}", "-c", "copy /b {{start_obj}}+{{main_obj}}+{{runtime_lib}} {{obj}} && copy /y {{obj}} {{output}}"]]
[hooks]
pre_build = ""
post_build = ""
''')
        with pytest.raises(CrodevError) as ei:
            rb(proj)
        assert ei.value.code == "CRODEV-PATH-001"

    def test_t06_dos_script_failure_reads_err(self, mock_project, mock_kit):
        # T-06: DOS-side script fails -> build fails, build.log surfaced
        # Modify the model's phase_overrides to make the DOS copy command fail
        # with a nonexistent source file
        model_toml = mock_kit / "sdk" / "toolchains" / "mock" / "models" / "default.toml"
        toml_text = model_toml.read_text(encoding="utf-8")
        toml_text = toml_text.replace("copy /b ", "copy /b nonexistent.obj+")
        model_toml.write_text(toml_text, encoding="utf-8", newline="")

        # Also update the frozen phases in project's crodev.toml to match
        proj_toml = mock_project / "crodev.toml"
        proj_text = proj_toml.read_text(encoding="utf-8")
        proj_text = proj_text.replace("copy /b ", "copy /b nonexistent.obj+")
        proj_toml.write_text(proj_text, encoding="utf-8", newline="")

        # Update model config_hash in project's crodev.toml to match the new model.toml
        import hashlib
        new_model_hash = "sha256:" + hashlib.sha256(model_toml.read_bytes()).hexdigest()
        proj_text = proj_toml.read_text(encoding="utf-8")
        import re as _re
        config_hashes = list(_re.finditer(r'(?m)^config_hash = "sha256:([0-9a-f]{63})([0-9a-f])"$', proj_text))
        if len(config_hashes) >= 2:
            m = config_hashes[1]  # Second one is model config_hash
            proj_text = proj_text[:m.start(1)] + new_model_hash[7:] + proj_text[m.end(2):]
        elif len(config_hashes) == 1:
            m = config_hashes[0]
            proj_text = proj_text[:m.start(1)] + new_model_hash[7:] + proj_text[m.end(2):]
        proj_toml.write_text(proj_text, encoding="utf-8", newline="")

        with pytest.raises(CrodevError) as ei:
            run_build(mock_project)
        # failure must reference the build log path (§12: 构建失败必须打印 build.log)
        assert "build.log" in str(ei.value)


class TestBuildTimeout:
    def test_t07_timeout_surfaces_as_failure(self, mock_project, mock_kit):
        # T-07: dosbox timeout -> DOSBOX-001 (through build)
        toml = (mock_project / "crodev.toml").read_text(encoding="utf-8")
        # replace fake dosbox with a hanging one
        hang = mock_project / "hang.bat"
        hang.write_text("@echo off\r\nping -n 30 127.0.0.1 > nul\r\n", encoding="utf-8", newline="")

        # Replace the dosbox tool in [toolchain.tools] AND the frozen phase
        # First update [toolchain.tools] dosbox entry
        toml = re.sub(r'(?m)^dosbox = ".*"$', f'dosbox = "{hang.as_posix()}"', toml)
        # Also update the frozen phases link entry
        old_dosbox = mock_kit.as_posix() + "/tools/fake_dosbox.bat"
        toml = toml.replace(old_dosbox, hang.as_posix())
        toml = re.sub(r"timeout_seconds = 60", "timeout_seconds = 1", toml)
        (mock_project / "crodev.toml").write_text(toml, encoding="utf-8", newline="")

        # Also update the kit's model.toml phase_overrides to match
        model_toml = mock_kit / "sdk" / "toolchains" / "mock" / "models" / "default.toml"
        model_bytes = model_toml.read_bytes()
        model_text = model_bytes.decode("utf-8")
        model_text = model_text.replace(old_dosbox, hang.as_posix())
        model_toml.write_bytes(model_text.encode("utf-8"))  # CRLF preserved by decode/encode round-trip

        # Update the model config_hash in project's crodev.toml to match the new model.toml
        import hashlib
        new_model_hash = "sha256:" + hashlib.sha256(model_toml.read_bytes()).hexdigest()
        toml = (mock_project / "crodev.toml").read_text(encoding="utf-8")
        import re as _re
        config_hashes = list(_re.finditer(r'(?m)^config_hash = "sha256:([0-9a-f]{63})([0-9a-f])"$', toml))
        if len(config_hashes) >= 2:
            m = config_hashes[1]  # Second one is model config_hash
            toml = toml[:m.start(1)] + new_model_hash[7:] + toml[m.end(2):]
        elif len(config_hashes) == 1:
            m = config_hashes[0]
            toml = toml[:m.start(1)] + new_model_hash[7:] + toml[m.end(2):]
        (mock_project / "crodev.toml").write_text(toml, encoding="utf-8", newline="")

        # The toolchain.config_hash should remain unchanged (matches the original toolchain.toml)
        # Only [toolchain.tools] was modified in the project, not the actual toolchain.toml file
        # so the config_hash should still match the original toolchain.toml

        with pytest.raises(CrodevError) as ei:
            run_build(mock_project)
        assert ei.value.code == "CRODEV-DOSBOX-001"