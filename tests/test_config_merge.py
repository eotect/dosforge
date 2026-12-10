"""Tests for three-layer config merge (contract §7).

Merge order: toolchain defaults -> model phase_overrides -> compare with
frozen [model.phases] in crodev.toml. Drift must suggest
'dosforge upgrade-model-config'. Placeholders come from §7.3 table.
"""
from __future__ import annotations

import textwrap

import pytest

from dosforge.config import load_model, load_toolchain, merge_configs
from dosforge.errors import CrodevError

TOOLCHAIN_TOML = textwrap.dedent("""\
    id = "mock"
    display_name = "Mock Toolchain"
    config_version = "1.0.0"

    [phases]
    order = ["assemble", "link"]

    [phases.assemble]
    tool = "asm"
    args = ["-f", "obj", "{entry}"]

    [phases.link]
    tool = "linker"
    args = ["{start_obj}", "{output}"]

    [tools]
    asm = "tools/asm/asm.exe"
    linker = "tools/link/link.exe"
    dosbox = "tools/dosbox-x/dosbox-x.exe"

    [model_discovery]
    models_dir = "sdk/toolchains/mock/models"
""")

MODEL_TOML = textwrap.dedent("""\
    id = "default"
    display_name = "Mock Default"
    config_version = "1.0.0"
    toolchain = "mock"

    [abi]
    pointer_width = 32
    return_instruction = "ret"

    [template]
    path = "sdk/mock/template/asm_main.asm"
    model_marker = "MODEL: MOCK"

    [assets]
    start_obj = "sdk/mock/lib/start.obj"
    hashes = { start_obj = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" }

    [phase_overrides.assemble]
    args = ["-f", "obj", "-g", "{entry}"]
""")


@pytest.fixture()
def kit_dir(tmp_path):
    tc = tmp_path / "sdk" / "toolchains" / "mock"
    tc.mkdir(parents=True)
    (tc / "toolchain.toml").write_text(TOOLCHAIN_TOML, encoding="utf-8")
    models = tc / "models"
    models.mkdir()
    (models / "default.toml").write_text(MODEL_TOML, encoding="utf-8")
    return tmp_path


class TestLoadToolchainModel:
    def test_load_toolchain(self, kit_dir):
        tc = load_toolchain(kit_dir, "mock")
        assert tc["id"] == "mock"
        assert tc["phases"]["order"] == ["assemble", "link"]

    def test_load_model(self, kit_dir):
        m = load_model(kit_dir, "mock", "default")
        assert m["id"] == "default"
        assert m["toolchain"] == "mock"

    def test_load_missing_toolchain_raises(self, kit_dir):
        with pytest.raises(CrodevError) as ei:
            load_toolchain(kit_dir, "ghost")
        assert ei.value.code == "CRODEV-CFG-005"

    def test_load_missing_model_raises(self, kit_dir):
        with pytest.raises(CrodevError) as ei:
            load_model(kit_dir, "mock", "ghost")
        assert ei.value.code == "CRODEV-CFG-005"

    def test_model_toolchain_mismatch_raises(self, kit_dir, tmp_path):
        bad = MODEL_TOML.replace('toolchain = "mock"', 'toolchain = "other"')
        (kit_dir / "sdk" / "toolchains" / "mock" / "models" / "bad.toml").write_text(bad, encoding="utf-8")
        with pytest.raises(CrodevError) as ei:
            load_model(kit_dir, "mock", "bad")
        assert ei.value.code == "CRODEV-CFG-006"

    def test_toolchain_schema_violation_raises(self, kit_dir):
        bad = TOOLCHAIN_TOML.replace('config_version = "1.0.0"', 'config_version = "one"')
        (kit_dir / "sdk" / "toolchains" / "mock" / "toolchain.toml").write_text(bad, encoding="utf-8")
        with pytest.raises(CrodevError) as ei:
            load_toolchain(kit_dir, "mock")
        assert ei.value.code == "CRODEV-CFG-004"


class TestMerge:
    def frozen(self, **phases):
        lines = []
        for name, cmds in phases.items():
            args = ", ".join(f'"{c}"' for c in cmds)
            lines.append(f"{name} = [{args}]")
        return "[model.phases]\n" + "\n".join(lines)

    def test_merge_applies_overrides(self, kit_dir):
        tc = load_toolchain(kit_dir, "mock")
        m = load_model(kit_dir, "mock", "default")
        eff = merge_configs(tc, m)
        # merge now normalizes every phase to commands (argv-of-argv, §4.2);
        # the model override replaced toolchain default args for assemble
        assert eff["phases"]["assemble"]["commands"] == [["asm", "-f", "obj", "-g", "{entry}"]]
        # link phase untouched by model
        assert eff["phases"]["link"]["commands"] == [["linker", "{start_obj}", "{output}"]]

    def test_merge_drift_detected(self, kit_dir):
        tc = load_toolchain(kit_dir, "mock")
        m = load_model(kit_dir, "mock", "default")
        frozen_phases = {"assemble": ["asm", "{entry}"]}  # ≠ merged result
        with pytest.raises(CrodevError) as ei:
            merge_configs(tc, m, frozen_phases=frozen_phases)
        assert ei.value.code == "CRODEV-CFG-007"
        assert "upgrade-model-config" in str(ei.value)

    def test_merge_no_drift_when_frozen_matches(self, kit_dir, tmp_path):
        tc = load_toolchain(kit_dir, "mock")
        m = load_model(kit_dir, "mock", "default")
        eff = merge_configs(tc, m)
        # frozen stores EXECUTABLE argv-of-argv (tool alias expanded via
        # tools, §4.2): each phase is a list of commands, each command an
        # argv array whose first element is the tool path
        tools = {"asm": "C:/tools/asm.exe", "linker": "C:/tools/link.exe"}
        frozen_phases = {}
        for k, v in eff["phases"].items():
            cmds = []
            for cmd in v.get("commands", []):
                alias = cmd[0] if cmd else ""
                tool_path = tools.get(alias, alias)
                cmds.append(([tool_path] if tool_path else []) + list(cmd[1:]))
            frozen_phases[k] = cmds
        eff2 = merge_configs(tc, m, frozen_phases=frozen_phases, tools_map=tools)
        assert eff2["phases"] == eff["phases"]

    def test_placeholders_enumerable(self, kit_dir):
        tc = load_toolchain(kit_dir, "mock")
        m = load_model(kit_dir, "mock", "default")
        eff = merge_configs(tc, m)
        text = str(eff["phases"])
        assert "{entry}" in text and "{start_obj}" in text and "{output}" in text
