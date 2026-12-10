"""Tests for discovery commands + --json output (contract §10, T-11).

list-toolchains / list-models scan the kit's sdk/toolchains/ tree via
[model_discovery].models_dir. All commands support --json: success
outputs {"ok": true, ...}, failures output {"ok": false, "error": {...}}
— machine-parseable per T-11.
"""
from __future__ import annotations

import json

import pytest

from dosforge.cli import list_model_ids, list_toolchain_ids, run_list_json
from dosforge.errors import CrodevError


class TestDiscovery:
    def test_list_toolchains_sees_mock(self, mock_kit):
        assert "mock" in list_toolchain_ids(mock_kit)

    def test_list_models_sees_default(self, mock_kit):
        assert "default" in list_model_ids(mock_kit, "mock")

    def test_list_models_unknown_toolchain_raises(self, mock_kit):
        with pytest.raises(CrodevError) as ei:
            list_model_ids(mock_kit, "ghost")
        assert ei.value.code == "CRODEV-CFG-005"

    def test_discovery_from_project_kit_root(self, mock_project):
        import tomllib
        data = tomllib.loads((mock_project / "crodev.toml").read_text(encoding="utf-8"))
        from pathlib import Path
        kit = Path(data["kit_root"])
        assert "mock" in list_toolchain_ids(kit)


class TestJsonOutput:
    def test_t11_list_toolchains_json_parseable(self, mock_kit):
        out = run_list_json("list-toolchains", kit_root=mock_kit)
        doc = json.loads(out)
        assert doc["ok"] is True
        assert "mock" in doc["toolchains"]

    def test_t11_list_models_json_parseable(self, mock_kit):
        out = run_list_json("list-models", kit_root=mock_kit, toolchain="mock")
        doc = json.loads(out)
        assert doc["ok"] is True
        assert "default" in doc["models"]

    def test_t11_error_json_has_code_and_hint(self, mock_kit):
        out = run_list_json("list-models", kit_root=mock_kit, toolchain="ghost")
        doc = json.loads(out)
        assert doc["ok"] is False
        assert doc["error"]["code"] == "CRODEV-CFG-005"
        assert doc["error"]["hint"]

    def test_t11_error_json_has_no_absolute_paths_leak(self, mock_kit):
        # §13: user absolute paths may be redacted in --json output
        out = run_list_json("list-models", kit_root=mock_kit, toolchain="ghost")
        doc = json.loads(out)
        err_text = json.dumps(doc["error"])
        # the kit path must not leak into the machine-readable output
        assert str(mock_kit) not in err_text
