"""Tests for crodev.toml loading (contract §4: project file, single config source).

Zero-hardcoding rule (§15): the loader must not embed project-specific
literals like toolchain names or asset paths — everything comes from the
file being loaded.
"""
from __future__ import annotations

import textwrap

import pytest

from dosforge.config import ProjectConfig, load_project
from dosforge.errors import CrodevError

VALID_TOML = textwrap.dedent("""\
    schema_version = "2.0"

    [project]
    name = "myproject"
    description = ""
    created_at = "2026-12-01T10:00:00Z"
    tool_version = "0.1.0"

    [toolchain]
    id = "mock"
    config_version = "1.0.0"
    config_hash = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

    [model]
    id = "default"
    config_version = "1.0.0"
    config_hash = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

    [build]
    entry = "asm_main.asm"
    obj = "build/asm_main.obj"
    output = "out/app.exe"
    map = "out/app.map"
    log = "build/build.log"
    timeout_seconds = 60
    sentinels = { ok = "build.ok", err = "build.err", exitcode = "exitcode.txt" }

    [path]
    require_ascii = true
    require_short = true
    forbid_spaces = true

    [toolchain.tools]
    asm = "tools/asm/asm.exe"

    [model.assets]
    start_obj = "sdk/mock/lib/start.obj"

    [model.phases]
    assemble = ["asm {entry}"]

    [hooks]
    pre_build = ""
    post_build = ""
""")


@pytest.fixture()
def project_dir(tmp_path):
    (tmp_path / "crodev.toml").write_text(VALID_TOML, encoding="utf-8")
    return tmp_path


class TestLoadProject:
    def test_loads_valid_project(self, project_dir):
        cfg = load_project(project_dir)
        assert isinstance(cfg, ProjectConfig)
        assert cfg.schema_version == "2.0"
        assert cfg.data["project"]["name"] == "myproject"

    def test_toolchain_and_model_ids_readable(self, project_dir):
        cfg = load_project(project_dir)
        assert cfg.toolchain_id == "mock"
        assert cfg.model_id == "default"

    def test_build_paths_stored_relative(self, project_dir):
        cfg = load_project(project_dir)
        assert cfg.data["build"]["output"] == "out/app.exe"

    def test_unknown_fields_kept_not_error(self, project_dir):
        # §4.3: unknown fields are kept but ignored
        p = project_dir / "crodev.toml"
        p.write_text(VALID_TOML + '\n[future_section]\nwhatever = 1\n', encoding="utf-8")
        cfg = load_project(project_dir)
        assert cfg.data["future_section"] == {"whatever": 1}

    def test_missing_file_raises_cfg_error(self, tmp_path):
        with pytest.raises(CrodevError) as ei:
            load_project(tmp_path)
        assert ei.value.code == "CRODEV-CFG-001"
        assert "crodev.toml" in str(ei.value)

    def test_malformed_toml_raises_cfg_error(self, project_dir):
        (project_dir / "crodev.toml").write_text("not [valid toml", encoding="utf-8")
        with pytest.raises(CrodevError) as ei:
            load_project(project_dir)
        assert ei.value.code == "CRODEV-CFG-002"

    def test_incompatible_schema_version_raises(self, project_dir):
        (project_dir / "crodev.toml").write_text(
            VALID_TOML.replace('schema_version = "2.0"', 'schema_version = "9.9"'),
            encoding="utf-8",
        )
        with pytest.raises(CrodevError) as ei:
            load_project(project_dir)
        assert ei.value.code == "CRODEV-CFG-003"
        assert "9.9" in str(ei.value)

    def test_schema_violation_raises_with_field_names(self, project_dir):
        # build section missing required fields -> CRODEV-CFG-004 with field names
        toml = VALID_TOML.split("[build]")[0] + '[build]\nentry = "x.asm"\n'
        (project_dir / "crodev.toml").write_text(toml, encoding="utf-8")
        with pytest.raises(CrodevError) as ei:
            load_project(project_dir)
        assert ei.value.code == "CRODEV-CFG-004"
        assert "sentinels" in str(ei.value) or "timeout_seconds" in str(ei.value)

    def test_default_schema_versions_accepted(self, project_dir):
        # loader accepts the major version it implements (2.x), nothing else
        (project_dir / "crodev.toml").write_text(
            VALID_TOML.replace('schema_version = "2.0"', 'schema_version = "2.1"'),
            encoding="utf-8",
        )
        cfg = load_project(project_dir)
        assert cfg.schema_version == "2.1"
