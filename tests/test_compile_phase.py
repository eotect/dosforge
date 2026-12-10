"""Tests for the user's compile-phase configuration + `dosforge init .`.

1. tc201 toolchain.toml [phases.compile] compiles the C-side main.c stub
   (contract §8.1) inside DOSBox — the args must reference the stub source
   and produce main_s.obj consumed by the link phase via {main_obj}.
2. `dosforge init .` initializes the CURRENT directory; project name = the
   current directory's name (§10 init).
"""
from __future__ import annotations

import hashlib
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.config import load_toolchain, load_model, merge_configs  # noqa: E402
from dosforge.init import run_init  # noqa: E402
from dosforge.builder import run_build  # noqa: E402
from dosforge.errors import CrodevError  # noqa: E402

SDK = REPO / "sdk"


class TestCompilePhaseConfig:
    def test_compile_phase_compiles_main_c_stub(self):
        tc = load_toolchain(SDK, "tc201")
        assert "compile" in tc["phases"]["order"]
        compile_phase = tc["phases"]["compile"]
        # NEW layout: commands = token arrays; the dosbox -c inner command
        # compiles {c_sources} via {c_cmd} (tcc)
        cmds = compile_phase["commands"]
        assert cmds, "compile phase must have a real command"
        joined = " ".join(" ".join(c) if isinstance(c, list) else c
                          for c in cmds)
        assert "{c_cmd}" in joined and "{#c_sources}" in joined, (
            "stub source comes from [sources].c_sources via {c_cmd}")
        # tcc lives in the {c_cmd} definition (tools + defines)
        defines = tc.get("defines", {})
        assert "tcc" in defines.get("c_cmd", "").lower(), (
            "stub is compiled with tcc")

    def test_compile_produces_main_s_obj_consumed_by_link(self):
        """The compile phase produces per-source .obj files under {obj_dir};
        the link phase consumes them via $BUILD-derived asm_objects/
        c_objects in link_files (load-time evaluated)."""
        tc = load_toolchain(SDK, "tc201")
        link_cmds = " ".join(" ".join(c) if isinstance(c, list) else c
                             for c in tc["phases"]["link"]["commands"])
        assert "{link_files}" in link_cmds
        defines = tc.get("defines", {})
        assert "{c_objects}" in defines.get("link_files", ""), (
            "link_files consumes c_objects")
        assert "$BUILD(" in defines.get("c_objects", ""), (
            "c_objects is a $BUILD transform of c_sources")

    def test_template_documents_multi_source_extension(self):
        """The kit template teaches users HOW to extend to multi-source
        (the template's job: help write crodev.toml)."""
        tc_text = (SDK / "toolchains" / "tc201" / "toolchain.toml").read_text(
            encoding="utf-8")
        for marker in ("{#asm_sources}", "$BUILD", "{dos_sdk_path}",
                       "[sources]"):
            assert marker in tc_text, f"template must document {marker}"

    def test_main_obj_is_build_product_not_kit_asset(self):
        """main_s.obj is produced each build — it must NOT be listed in
        [model.assets] (which verifies kit files BEFORE phases run)."""
        m = load_model(SDK, "tc201", "small")
        assert "main_obj" not in m.get("assets", {}), (
            "main_obj is a build product; listing it as an asset fails "
            "verification on clean projects")

    def test_stub_source_shipped_next_to_toolchain_assets(self):
        """main.c must exist in the sdk tree so the DOS command can compile it."""
        candidates = [
            SDK / "tools" / "tc201" / "main.c",
            SDK / "tools" / "tc201" / "lib" / "main.c",
            SDK / "toolchains" / "tc201" / "compile" / "main.c",
        ]
        assert any(p.is_file() for p in candidates), (
            "main.c stub source must be shipped in sdk/tools/tc201/"
        )


def _sha(b: bytes) -> str:
    return "sha256:" + hashlib.sha256(b).hexdigest()


def _write_crlf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


class TestInitDot:
    def test_init_current_directory_uses_dir_name_as_project_name(self, tmp_path, monkeypatch):
        workdir = tmp_path / "myproject"
        workdir.mkdir()
        monkeypatch.chdir(workdir)
        # kit that won't fight the real one: use the real bundled sdk
        proj = run_init(".", toolchain="tc201", model="small")
        assert (workdir / "crodev.toml").is_file()
        import tomllib
        data = tomllib.loads((workdir / "crodev.toml").read_text(encoding="utf-8"))
        assert data["project"]["name"] == "myproject"
        assert proj.resolve() == workdir.resolve()

    def test_init_dot_refuses_existing_project(self, tmp_path, monkeypatch):
        workdir = tmp_path / "already"
        workdir.mkdir()
        monkeypatch.chdir(workdir)
        run_init(".", toolchain="tc201", model="small")
        with pytest.raises(CrodevError) as ei:
            run_init(".", toolchain="tc201", model="small")
        assert ei.value.code == "CRODEV-CFG-011"

    def test_init_dot_creates_skeleton_files_in_place(self, tmp_path, monkeypatch):
        workdir = tmp_path / "inplace"
        workdir.mkdir()
        monkeypatch.chdir(workdir)
        run_init(".", toolchain="tc201", model="small")
        assert (workdir / "asm_main.asm").is_file()
        # build/, out/ are NOT created by init anymore: they come from
        # crodev.toml ([build].obj_dir / output) and are created on
        # demand at build time
        assert not (workdir / "build").exists()
        assert not (workdir / "out").exists()
        assert (workdir / ".crodev" / "backups").is_dir()
