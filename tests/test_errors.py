"""T-12-adjacent baseline tests for dosforge error-code foundation.

Contract reference: 软件架构.md §12 (错误处理).
Every error must carry: code, human-readable message, involved file/field,
and an actionable hint. Code format: CRODEV-<CATEGORY>-<NNN>.
"""
import pytest

from dosforge.errors import CrodevError, ERROR_CATEGORIES


class TestCrodevError:
    def test_code_format_with_single_digit(self):
        err = CrodevError("CFG", 1, "schema_version missing")
        assert err.code == "CRODEV-CFG-001"

    def test_code_format_pads_to_three_digits(self):
        err = CrodevError("ASSET", 42, "asset missing")
        assert err.code == "CRODEV-ASSET-042"

    def test_rejects_unknown_category(self):
        with pytest.raises(ValueError, match="category"):
            CrodevError("BOGUS", 1, "nope")

    def test_str_contains_code_message_and_hint(self):
        err = CrodevError(
            "PATH", 5, "path contains spaces", file="crodev.toml [build].output",
            hint="Move the project to a space-free directory",
        )
        text = str(err)
        assert "CRODEV-PATH-005" in text
        assert "path contains spaces" in text
        assert "crodev.toml [build].output" in text
        assert "Move the project" in text

    def test_fields_without_file_and_hint(self):
        err = CrodevError("BUILD", 2, "boom")
        assert err.file is None
        assert err.hint is None

    def test_is_exception(self):
        err = CrodevError("CFG", 3, "bad")
        assert isinstance(err, Exception)

    def test_categories_match_contract(self):
        # §12: CFG、ASSET、PATH、BUILD、DOSBOX、MIGRATE
        assert ERROR_CATEGORIES == {"CFG", "ASSET", "PATH", "BUILD", "DOSBOX", "MIGRATE"}
