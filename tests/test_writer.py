"""Tests for the guarded project-file writer (contract §4.4).

Every write to crodev.toml must: back up to .crodev/backups/ first,
validate against the schema after, print a diff, and roll back on
failure. Only whitelisted fields are settable via `set`.
"""
from __future__ import annotations

import pytest
import tomllib

from dosforge.errors import CrodevError
from dosforge.writer import backup_project


class TestBackup:
    def test_backup_missing_project_raises(self, tmp_path):
        with pytest.raises(CrodevError) as ei:
            backup_project(tmp_path)
        assert ei.value.code == "CRODEV-CFG-001"


class TestWriteProject:
    pass
