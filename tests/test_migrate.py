"""Tests for upgrade-model-config and migrate commands (§10.2, T-09).

upgrade-model-config: re-expand the frozen fields from current SDK
configs and update hashes (the §4.4-approved write).

migrate-model / migrate-toolchain: backup -> porting checklist (ABI
diffs) -> minimal skeleton (old files kept as *.old) -> update frozen
fields -> migration record in .crodev/migrations/. NEVER converts asm
source (§15 迁移诚实).
"""
from __future__ import annotations

import pytest
import tomllib

from dosforge.errors import CrodevError
from dosforge.init import run_init
from dosforge.migrate import migrate_model, upgrade_model_config


@pytest.fixture()
def project(mock_kit, tmp_path):
    proj = tmp_path / "proj"
    run_init(proj, kit_root=mock_kit, toolchain="mock", model="default")
    return proj


class TestUpgradeModelConfig:
    def test_refreshes_tools_after_kit_change(self, project, mock_kit):
        # touch the kit's toolchain.toml ([tools] change) -> upgrade
        # re-expands the [tools] table into the project toml
        tc = mock_kit / "sdk" / "toolchains" / "mock" / "toolchain.toml"
        text = tc.read_text(encoding="utf-8")
        tc.write_text(text + "\n# touched\n", encoding="utf-8", newline="")
        upgrade_model_config(project, kit_root=mock_kit)
        data = tomllib.loads((project / "crodev.toml").read_text(encoding="utf-8"))
        # the [tools] table mirrors the kit's (alias tables + scalars)
        assert data["tools"]["asm"]["path"].endswith("fake_asm.bat")
        assert data["model"]["start_obj"].endswith("start.obj")

    def test_reexpands_frozen_phases(self, project, mock_kit):
        # phases are USER-OWNED; upgrade keeps [build.phases] intact and
        # the model-id fields refreshed
        upgrade_model_config(project, kit_root=mock_kit)
        cfg = tomllib.loads((project / "crodev.toml").read_text(encoding="utf-8"))
        assert "assemble" in cfg["build"]["phases"]

    def test_backup_created(self, project):
        before = list((project / ".crodev" / "backups").glob("*.toml"))
        upgrade_model_config(project, kit_root=_kit_root(project))
        after = list((project / ".crodev" / "backups").glob("*.toml"))
        assert len(after) == len(before) + 1


def _kit_root(project):
    import tomllib
    data = tomllib.loads((project / "crodev.toml").read_text(encoding="utf-8"))
    from pathlib import Path
    return Path(data["kit_root"])


class TestMigrateModel:
    def test_t09_full_migration_artifacts(self, project, mock_kit):
        # add a second model to the mock kit
        models_dir = mock_kit / "sdk" / "toolchains" / "mock" / "models"
        (models_dir / "huge.toml").write_text(
            (models_dir / "default.toml").read_text(encoding="utf-8")
            .replace('id = "default"', 'id = "huge"')
            .replace('display_name = "Mock Default"', 'display_name = "Mock Huge"')
            .replace("MODEL: MOCK", "MODEL: MOCK"),  # marker stays; template same
            encoding="utf-8",
        )
        record = migrate_model(project, kit_root=mock_kit, to_model="huge")

        # T-09: backup + checklist + skeleton(*.old) + toml update + record
        assert (project / ".crodev" / "backups").glob("*.toml")
        rec_dir = project / ".crodev" / "migrations"
        assert list(rec_dir.glob("*")), "migration record must exist"
        data = tomllib.loads((project / "crodev.toml").read_text(encoding="utf-8"))
        assert data["model"]["id"] == "huge"
        # checklist mentions ABI fields
        assert "abi" in str(record).lower() or "pointer_width" in str(record).lower()

    def test_source_not_converted(self, project, mock_kit):
        models_dir = mock_kit / "sdk" / "toolchains" / "mock" / "models"
        (models_dir / "huge.toml").write_text(
            (models_dir / "default.toml").read_text(encoding="utf-8")
            .replace('id = "default"', 'id = "huge"'),
            encoding="utf-8",
        )
        src = project / "asm_main.asm"
        before = src.read_bytes()
        migrate_model(project, kit_root=mock_kit, to_model="huge")
        assert src.read_bytes() == before  # §15: 迁移不自动转换源码

    def test_unknown_target_model_raises(self, project, mock_kit):
        with pytest.raises(CrodevError) as ei:
            migrate_model(project, kit_root=mock_kit, to_model="ghost")
        assert ei.value.code == "CRODEV-CFG-005"

    def test_same_model_is_noop_error(self, project, mock_kit):
        with pytest.raises(CrodevError) as ei:
            migrate_model(project, kit_root=mock_kit, to_model="default")
        assert ei.value.code == "CRODEV-MIGRATE-001"
