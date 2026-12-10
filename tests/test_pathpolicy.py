"""Tests for path policy validation (contract §4.2 [path], §11).

Policy: ASCII-only, 8.3-safe (no spaces; short-name check is advisory),
forbidden spaces. Violations raise CRODEV-PATH-001.
"""
from __future__ import annotations

import pytest

from dosforge.errors import CrodevError
from dosforge.pathpolicy import check_path_policy


class TestCheckPathPolicy:
    def test_ascii_path_passes(self, tmp_path):
        p = tmp_path / "sub"
        p.mkdir()
        check_path_policy(tmp_path, require_ascii=True, require_short=True, forbid_spaces=True)

    def test_space_in_path_fails(self, tmp_path):
        p = tmp_path / "my project"
        p.mkdir()
        with pytest.raises(CrodevError) as ei:
            check_path_policy(p, require_ascii=True, require_short=False, forbid_spaces=True)
        assert ei.value.code == "CRODEV-PATH-001"
        assert "space" in str(ei.value).lower()

    def test_non_ascii_path_fails(self, tmp_path):
        p = tmp_path / "项目"
        p.mkdir()
        with pytest.raises(CrodevError) as ei:
            check_path_policy(p, require_ascii=True, require_short=False, forbid_spaces=True)
        assert ei.value.code == "CRODEV-PATH-001"

    def test_non_ascii_allowed_when_not_required(self, tmp_path):
        p = tmp_path / "项目"
        p.mkdir()
        check_path_policy(p, require_ascii=False, require_short=False, forbid_spaces=True)

    def test_missing_directory_fails(self, tmp_path):
        with pytest.raises(CrodevError) as ei:
            check_path_policy(tmp_path / "ghost", require_ascii=False, require_short=False,
                              forbid_spaces=False)
        assert ei.value.code == "CRODEV-PATH-002"
