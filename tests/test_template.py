"""Tests for template model_marker validation (contract §9.2, §11).

The template file header must contain the model_marker string; build
fails with CRODEV-CFG-004 (marker mismatch) otherwise.
"""
from __future__ import annotations

import pytest

from dosforge.errors import CrodevError
from dosforge.template import check_model_marker


class TestCheckModelMarker:
    def test_marker_in_header_passes(self, tmp_path):
        t = tmp_path / "asm_main.asm"
        t.write_text("; MODEL: MOCK\nbits 16\n", encoding="utf-8")
        check_model_marker(t, "MODEL: MOCK")  # no exception

    def test_missing_marker_fails(self, tmp_path):
        t = tmp_path / "asm_main.asm"
        t.write_text("bits 16\n", encoding="utf-8")
        with pytest.raises(CrodevError) as ei:
            check_model_marker(t, "MODEL: MOCK")
        assert ei.value.code == "CRODEV-CFG-009"

    def test_marker_wrong_value_fails(self, tmp_path):
        t = tmp_path / "asm_main.asm"
        t.write_text("; MODEL: OTHER\n", encoding="utf-8")
        with pytest.raises(CrodevError):
            check_model_marker(t, "MODEL: MOCK")

    def test_missing_file_fails_as_cfg(self, tmp_path):
        with pytest.raises(CrodevError) as ei:
            check_model_marker(tmp_path / "ghost.asm", "MODEL: MOCK")
        assert ei.value.code == "CRODEV-CFG-009"

    def test_marker_checked_only_in_header(self, tmp_path):
        # §9.3: marker must appear in the file header (first N lines)
        t = tmp_path / "asm_main.asm"
        t.write_text("bits 16\n" + "; filler\n" * 50 + "; MODEL: MOCK\n", encoding="utf-8")
        with pytest.raises(CrodevError):
            check_model_marker(t, "MODEL: MOCK", header_lines=10)
