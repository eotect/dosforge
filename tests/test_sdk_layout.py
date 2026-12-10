"""Tests for the simplified SDK layout (user directive):

    sdk/
    ├── toolchains/<tc>/toolchain.toml     # definitions & rules
    ├── toolchains/<tc>/models/<m>.toml
    ├── toolchains/<tc>/<m>/template/      # project templates (per model)
    └── tools/<tc>/lib/                    # toolchain's own assets (NOT per model)

Template paths and asset paths in model.toml are sdk-root-relative.
Templates live under toolchains/<tc>/<m>/template/; binaries (libs) live
under tools/<tc>/lib/ shared across models.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.config import load_model, load_toolchain  # noqa: E402

SDK = REPO / "sdk"


class TestSdkLayout:
    def test_sdk_has_only_two_directories(self):
        # directive: under sdk/, only toolchains/ and tools/ exist
        subdirs = {d.name for d in SDK.iterdir() if d.is_dir()}
        assert subdirs <= {"toolchains", "tools"}, f"unexpected dirs: {subdirs}"
        assert {"toolchains", "tools"} <= subdirs

    def test_templates_live_under_toolchains(self):
        # tc201 small template: toolchains/tc201/small/template/
        m = load_model(SDK, "tc201", "small")
        tpl = SDK / m["template"]["path"]
        assert tpl.is_file()
        assert "toolchains" in tpl.parts and "tools" not in tpl.parts

    def test_libs_live_under_tools(self):
        # tc201 small lib assets: tools/tc201/lib/
        m = load_model(SDK, "tc201", "small")
        for key in ("start_obj", "main_obj", "runtime_lib"):
            if key in m.get("assets", {}):
                p = SDK / m["assets"][key]
                # the path must start with tools/<tc>/ (or be documented-absent)
                if "tools/" not in m["assets"][key]:
                    # absent binary: provisioning README must live at the
                    # canonical tools/<tc>/lib/ location
                    readme = SDK / "tools" / "tc201" / "lib" / "README.txt"
                    assert readme.is_file(), (
                        f"asset {key} not under tools/<tc>/lib and no provisioning note"
                    )

    def test_lib_dir_shared_across_models(self):
        # directive: lib is per-TOOLCHAIN, not per-model — no model-level
        # lib directories under toolchains/
        tc_dir = SDK / "toolchains" / "tc201"
        for model_dir in tc_dir.iterdir():
            if model_dir.is_dir() and model_dir.name != "models":
                assert not (model_dir / "lib").exists(), (
                    f"model-level lib dir found: {model_dir}/lib (libs belong in tools/)"
                )


class TestBundledDefinitionsStillLoad:
    @pytest.mark.parametrize("tc,model,marker", [
        ("tc201", "small", "MODEL: SMALL"),
        ("tc201", "large", "MODEL: LARGE"),
        ("openwatcom", "small", "MODEL: SMALL"),
        ("openwatcom", "flat", "MODEL: FLAT"),
        ("masm", "small", "MODEL: SMALL"),
    ])
    def test_all_definitions_load_and_markers_match(self, tc, model, marker):
        from dosforge.template import check_model_marker
        m = load_model(SDK, tc, model)
        assert m["toolchain"] == tc
        check_model_marker(SDK / m["template"]["path"], marker)
