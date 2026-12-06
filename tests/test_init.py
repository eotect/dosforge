"""Tests for crodev init (contract §10 init, §4.4 write rules; T-01).

init <dir> --toolchain <id> --model <id>:
  - creates crodev.toml with expanded [toolchain.tools]/[model.assets]/
    [model.phases] frozen from the SDK configs (hashes included)
  - copies the project skeleton (asm_main.asm, build/, out dirs)
  - refuses an existing project, unknown toolchain/model
"""
from __future__ import annotations

import pytest

from crodev.config import load_project
from crodev.errors import CrodevError
from crodev.init import run_init


class TestInit:
    def test_t01_creates_valid_project(self, mock_kit, tmp_path):
        proj = tmp_path / "newproj"
        run_init(proj, kit_root=mock_kit, toolchain="mock", model="default")
        # schema + version + structure validated by load_project
        cfg = load_project(proj)
        assert cfg.toolchain_id == "mock"
        assert cfg.model_id == "default"

    def test_frozen_expansion_matches_kit(self, mock_kit, tmp_path):
        proj = tmp_path / "p2"
        run_init(proj, kit_root=mock_kit, toolchain="mock", model="default")
        cfg = load_project(proj)
        # tool alias expanded to the kit's tool paths
        tools = cfg.data["toolchain"]["tools"]
        assert tools["asm"].endswith("fake_asm.bat")
        assert tools["dosbox"].endswith("fake_dosbox.bat")
        # frozen phases are executable argv-of-argv (tool paths, not aliases)
        assemble = cfg.data["model"]["phases"]["assemble"]
        assert assemble[0][0].endswith("fake_asm.bat")

    def test_config_hashes_written(self, mock_kit, tmp_path):
        proj = tmp_path / "p3"
        run_init(proj, kit_root=mock_kit, toolchain="mock", model="default")
        cfg = load_project(proj)
        assert cfg.data["toolchain"]["config_hash"].startswith("sha256:")
        assert cfg.data["model"]["config_hash"].startswith("sha256:")

    def test_skeleton_copied(self, mock_kit, tmp_path):
        proj = tmp_path / "p4"
        run_init(proj, kit_root=mock_kit, toolchain="mock", model="default")
        assert (proj / "asm_main.asm").exists()
        # build/, out/ are no longer pre-created by init: they are
        # defined in crodev.toml and created on demand at build time
        assert not (proj / "build").exists()
        assert (proj / ".crodev" / "backups").is_dir()
        assert (proj / ".crodev" / "migrations").is_dir()

    def test_refuses_existing_project(self, mock_kit, tmp_path):
        proj = tmp_path / "p5"
        run_init(proj, kit_root=mock_kit, toolchain="mock", model="default")
        with pytest.raises(CrodevError) as ei:
            run_init(proj, kit_root=mock_kit, toolchain="mock", model="default")
        assert ei.value.code == "CRODEV-CFG-011"

    def test_unknown_toolchain_raises(self, mock_kit, tmp_path):
        with pytest.raises(CrodevError) as ei:
            run_init(tmp_path / "p6", kit_root=mock_kit, toolchain="ghost", model="default")
        assert ei.value.code == "CRODEV-CFG-005"

    def test_unknown_model_raises(self, mock_kit, tmp_path):
        with pytest.raises(CrodevError) as ei:
            run_init(tmp_path / "p7", kit_root=mock_kit, toolchain="mock", model="ghost")
        assert ei.value.code == "CRODEV-CFG-005"

    def test_init_backs_up_nothing_but_creates_dirs(self, mock_kit, tmp_path):
        # §4.4: writes happen through the guarded writer — backups dir must exist
        proj = tmp_path / "p8"
        run_init(proj, kit_root=mock_kit, toolchain="mock", model="default")
        assert (proj / ".crodev" / "backups").is_dir()
