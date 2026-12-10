"""Tests for the guarded project-file writer (contract §4.4).

Every write to crodev.toml must: back up to .crodev/backups/ first,
validate against the schema after, print a diff, and roll back on
failure. Only whitelisted fields are settable via `set`.
"""
from __future__ import annotations

import pytest
import tomllib

from dosforge.errors import CrodevError
from dosforge.init import run_init
from dosforge.writer import apply_edit, backup_project, write_project


@pytest.fixture()
def project(mock_kit, tmp_path):
    proj = tmp_path / "proj"
    run_init(proj, kit_root=mock_kit, toolchain="mock", model="default")
    return proj


class TestBackup:
    def test_backup_creates_timestamped_copy(self, project):
        dst = backup_project(project)
        assert dst.parent == project / ".crodev" / "backups"
        assert dst.is_file()
        assert dst.read_text(encoding="utf-8") == (project / "crodev.toml").read_text(encoding="utf-8")

    def test_backup_missing_project_raises(self, tmp_path):
        with pytest.raises(CrodevError) as ei:
            backup_project(tmp_path)
        assert ei.value.code == "CRODEV-CFG-001"


class TestWriteProject:
    def test_valid_write_roundtrips(self, project):
        def edit(data):
            data["build"]["timeout_seconds"] = 120
            return data
        apply_edit(project, edit)
        data = tomllib.loads((project / "crodev.toml").read_text(encoding="utf-8"))
        assert data["build"]["timeout_seconds"] == 120

    def test_backup_created_on_write(self, project):
        before = list((project / ".crodev" / "backups").glob("*.toml"))
        apply_edit(project, lambda d: {**d, "hooks": {"pre_build": "echo hi", "post_build": ""}})
        after = list((project / ".crodev" / "backups").glob("*.toml"))
        assert len(after) == len(before) + 1

    def test_rollback_on_invalid_write(self, project):
        original = (project / "crodev.toml").read_text(encoding="utf-8")

        def bad_edit(data):
            data["build"]["timeout_seconds"] = "not-an-int"  # schema violation
            return data

        with pytest.raises(CrodevError):
            write_project(project, bad_edit(tomllib.loads(original)))
        # rolled back
        assert (project / "crodev.toml").read_text(encoding="utf-8") == original

    def test_set_whitelist_enforced(self, project):
        from dosforge.writer import set_project_field
        set_project_field(project, "build.timeout_seconds", 30)
        data = tomllib.loads((project / "crodev.toml").read_text(encoding="utf-8"))
        assert data["build"]["timeout_seconds"] == 30

        with pytest.raises(CrodevError) as ei:
            # frozen [toolchain] id is NOT settable
            set_project_field(project, "toolchain.id", "other")
        assert ei.value.code == "CRODEV-CFG-012"
