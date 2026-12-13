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

from dosforge.config import default_sdk_dir, load_toolchain, load_model, merge_configs  # noqa: E402
from dosforge.init import run_init  # noqa: E402
from dosforge.builder import run_build  # noqa: E402
from dosforge.errors import CrodevError  # noqa: E402

SDK = default_sdk_dir()


class TestCompilePhaseConfig:
    """Behaviour, not layout: assert on the RESOLVED phases.

    The evaluator is the single source of truth for what a config means,
    so these assertions hold no matter which section the definitions were
    written in ([defines] / [build.defines] / any user-chosen layout)."""

    def _resolved_phases(self, tmp_path, tc_id: str, model_id: str) -> dict:
        """init a throwaway project, then resolve it through the real
        load-time chain (section ordering + single-pass evaluation)."""
        from dosforge.builder import resolve_config
        proj = tmp_path / f"p_{tc_id}_{model_id}"
        run_init(proj, toolchain=tc_id, model=model_id, sdk_dir=SDK)
        _cfg, _dm, phases = resolve_config(proj, sdk_dir=SDK)
        return phases

    def test_compile_phase_compiles_main_c_stub(self, tmp_path):
        phases = self._resolved_phases(tmp_path, "tc201", "small")
        compile_phase = phases["compile"]
        assert compile_phase, "compile phase must have a real command"
        joined = " ".join(" ".join(c) if isinstance(c, list) else c
                          for c in compile_phase)
        # tcc ran, and the stub source was fed to it
        assert "tcc" in joined.lower(), "stub is compiled with tcc"
        assert "main.c" in joined, "stub source main.c reaches the compiler"

    def test_compile_produces_main_s_obj_consumed_by_link(self, tmp_path):
        phases = self._resolved_phases(tmp_path, "tc201", "small")
        link_cmds = " ".join(" ".join(c) if isinstance(c, list) else c
                             for c in phases["link"])
        # link got the compiled objects, fully expanded
        assert "main.obj" in link_cmds, "link consumes the compiled object"
        assert "{" not in link_cmds.replace("{{", ""), (
            f"link phase fully evaluated, leftovers: {link_cmds}")

    def test_template_documents_multi_source_extension(self):
        """The sdk template teaches users HOW to extend to multi-source
        (the template's job: help write crodev.toml)."""
        tc_text = (SDK / "toolchains" / "tc201" / "toolchain.toml").read_text(
            encoding="utf-8")
        for marker in ("{#asm_sources}", "$BUILD", "{dos_sdk_path}",
                       "[sources]"):
            assert marker in tc_text, f"template must document {marker}"

    def test_main_obj_is_build_product_not_sdk_asset(self):
        """main_s.obj is produced each build — it must NOT be listed in
        [model.assets] (which verifies sdk files BEFORE phases run)."""
        m = load_model(SDK, "tc201", "small")
        assert "main_obj" not in m.get("assets", {}), (
            "main_obj is a build product; listing it as an asset fails "
            "verification on clean projects")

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
        # sdk that won't fight the real one: use the real bundled sdk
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
