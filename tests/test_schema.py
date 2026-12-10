"""Tests for schema validation infrastructure (contract §4.2/§9, §15 schema-first).

The validator is a deliberately small JSON-Schema subset (type/required/
enum/pattern/items/properties/additionalProperties), sufficient for the
three contract schemas. See crodev/schema.py docstring for the limitation.
"""
import json

import pytest

from dosforge.errors import CrodevError
from dosforge.schema import SCHEMA_DIR, load_schema, validate

# ---------------------------------------------------------------------------
# fixtures covering the contract schemas
# ---------------------------------------------------------------------------

VALID_CRODEV = {
    "schema_version": "2.0",
    "project": {
        "name": "myproject",
        "description": "",
        "created_at": "2026-12-01T10:00:00Z",
        "tool_version": "0.1.0",
    },
    "toolchain": {"id": "mock", "config_version": "1.0.0", "config_hash": "sha256:abababababababababababababababababababababababababababababababab"},
    "model": {"id": "default", "config_version": "1.0.0", "config_hash": "sha256:cdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcd"},
    "build": {
        "entry": "asm_main.asm",
        "obj": "build/asm_main.obj",
        "output": "out/app.exe",
        "map": "out/app.map",
        "log": "build/build.log",
        "timeout_seconds": 60,
        "sentinels": {"ok": "build.ok", "err": "build.err", "exitcode": "exitcode.txt"},
    },
    "path": {"require_ascii": True, "require_short": True, "forbid_spaces": True},
    "toolchain.tools": {"asm": "tools/asm/asm.exe"},
    "model.assets": {"start_obj": "sdk/mock/lib/start.obj"},
    "model.phases": {"assemble": [["asm", "{entry}"], ["link", "{start_obj}"]]},
    "hooks": {"pre_build": "", "post_build": ""},
}

VALID_TOOLCHAIN = {
    "id": "mock",
    "display_name": "Mock Toolchain",
    "config_version": "1.0.0",
    "phases": {"order": ["assemble"], "assemble": {"tool": "asm", "args": ["-f", "obj"]}},
    "tools": {"asm": "tools/asm/asm.exe", "dosbox": "tools/dosbox-x/dosbox-x.exe"},
    "model_discovery": {"models_dir": "sdk/toolchains/mock/models"},
}

VALID_MODEL = {
    "id": "default",
    "display_name": "Mock Default",
    "config_version": "1.0.0",
    "toolchain": "mock",
    "abi": {"pointer_width": 32, "return_instruction": "ret"},
    "template": {"path": "sdk/mock/template/asm_main.asm", "model_marker": "MODEL: MOCK"},
    "assets": {
        "start_obj": "sdk/mock/lib/start.obj",
        "hashes": {"start_obj": "sha256:abababababababababababababababababababababababababababababababab"},
    },
    "phase_overrides": {"assemble": {"args": ["-f", "obj", "{entry}"]}},
}


class TestLoadSchema:
    def test_schema_dir_contains_three_contract_schemas(self):
        names = {p.name for p in SCHEMA_DIR.glob("*.json")}
        assert {"crodev-2.0.json", "toolchain-1.0.json", "model-1.0.json"} <= names

    @pytest.mark.parametrize(
        "name", ["crodev-2.0.json", "toolchain-1.0.json", "model-1.0.json"]
    )
    def test_load_schema_returns_dict(self, name):
        schema = load_schema(name)
        assert isinstance(schema, dict)
        assert schema.get("$id", "").endswith(name)

    def test_load_unknown_schema_raises(self):
        with pytest.raises(CrodevError) as ei:
            load_schema("nope-9.9.json")
        assert ei.value.code == "CRODEV-CFG-010"

    def test_schemas_are_valid_json_files(self):
        # every schema file on disk parses as JSON
        for p in SCHEMA_DIR.glob("*.json"):
            json.loads(p.read_text(encoding="utf-8"))


class TestValidate:
    def test_valid_crodev_document_passes(self):
        assert validate(VALID_CRODEV, load_schema("crodev-2.0.json")) == []

    def test_valid_toolchain_document_passes(self):
        assert validate(VALID_TOOLCHAIN, load_schema("toolchain-1.0.json")) == []

    def test_valid_model_document_passes(self):
        assert validate(VALID_MODEL, load_schema("model-1.0.json")) == []

    def test_missing_required_field_reported(self):
        bad = {k: v for k, v in VALID_CRODEV.items() if k != "schema_version"}
        errs = validate(bad, load_schema("crodev-2.0.json"))
        assert any("schema_version" in e for e in errs)

    def test_wrong_type_reported(self):
        bad = {**VALID_CRODEV, "schema_version": 2}
        errs = validate(bad, load_schema("crodev-2.0.json"))
        assert any("schema_version" in e for e in errs)

    def test_enum_violation_reported(self):
        # phases.order is an OPEN set (T-10: new toolchains add phases via
        # config only) — names must be identifiers, not a closed enum
        bad = {**VALID_TOOLCHAIN, "phases": {"order": ["9bad name!"], "assemble": {}}}
        errs = validate(bad, load_schema("toolchain-1.0.json"))
        assert errs, "identifier-pattern violation must be reported"
        ok = {**VALID_TOOLCHAIN, "phases": {"order": ["dance"], "assemble": {}}}
        assert validate(ok, load_schema("toolchain-1.0.json")) == [], (
            "custom phase names (e.g. cmder daemon phases) must be allowed")

    def test_pattern_violation_reported(self):
        bad = {**VALID_TOOLCHAIN, "config_version": "1.0"}  # not semver x.y.z
        errs = validate(bad, load_schema("toolchain-1.0.json"))
        assert any("config_version" in e for e in errs)

    def test_unknown_fields_allowed(self):
        # contract §4.3: unknown fields are kept but ignored, no error
        extra = {**VALID_CRODEV, "future_thing": {"whatever": 1}}
        assert validate(extra, load_schema("crodev-2.0.json")) == []

    def test_nested_object_violation_reported(self):
        bad = {**VALID_CRODEV, "build": {**VALID_CRODEV["build"], "timeout_seconds": "60"}}
        errs = validate(bad, load_schema("crodev-2.0.json"))
        assert any("timeout_seconds" in e for e in errs)

    def test_items_violation_reported(self):
        bad = {**VALID_CRODEV, "model": {**VALID_CRODEV["model"], "id": 7}}
        errs = validate(bad, load_schema("crodev-2.0.json"))
        assert any("model" in e for e in errs)

