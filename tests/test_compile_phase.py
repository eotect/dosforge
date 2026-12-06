"""Tests for the user's compile-phase configuration + `crodev init .`.

1. tc201 toolchain.toml [phases.compile] compiles the C-side main.c stub
   (contract §8.1) inside DOSBox — the args must reference the stub source
   and produce main_s.obj consumed by the link phase via {main_obj}.
2. `crodev init .` initializes the CURRENT directory; project name = the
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

from crodev.config import load_toolchain, load_model, merge_configs  # noqa: E402
from crodev.init import run_init  # noqa: E402
from crodev.builder import run_build  # noqa: E402
from crodev.errors import CrodevError  # noqa: E402

SDK = REPO / "sdk"


class TestCompilePhaseConfig:
    def test_compile_phase_compiles_main_c_stub(self):
        tc = load_toolchain(SDK, "tc201")
        assert "compile" in tc["phases"]["order"]
        compile_phase = tc["phases"]["compile"]
        # DOS-side (dosbox); stub compiled via tcc and {main_src} placeholder
        assert compile_phase["tool"] == "dosbox"
        assert compile_phase["args"], "compile phase must have a real command"
        joined = " ".join(compile_phase["args"])
        assert "tcc" in joined.lower(), "stub is compiled with tcc"
        assert "{main_src}" in joined, "stub source comes from [build].main_src"

    def test_compile_produces_main_s_obj_consumed_by_link(self):
        """The compile phase produces the stub object (via {main_obj}) and
        the link phase consumes it. Baseline link is single-entry; the
        multi-source joins ({+asm_objs}/{+c_objs}/{+extra_libs}) are user
        extensions documented in the kit template comments."""
        m = load_model(SDK, "tc201", "small")
        tc = load_toolchain(SDK, "tc201")
        joined = " ".join(tc["phases"]["compile"]["args"])
        assert "{main_obj}" in joined, "copy step targets {main_obj}"
        link_args = " ".join(m["phase_overrides"]["link"]["args"])
        assert "{main_obj}" in link_args

    def test_template_documents_multi_source_extension(self):
        """The kit template teaches users HOW to extend to multi-source
        (the template's job: help write crodev.toml)."""
        tc_text = (SDK / "toolchains" / "tc201" / "toolchain.toml").read_text(
            encoding="utf-8")
        for marker in ("{#asm_sources}", "{+asm_objs}", "{+extra_libs}",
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
