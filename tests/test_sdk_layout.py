"""Tests for the bundled SDK layout (pip package).

The bundled sdk/ ships ONLY toolchain/model DEFINITIONS (the skeleton):

    sdk/
    └── toolchains/<tc>/
        ├── toolchain.toml             # definitions & rules
        ├── models/<m>.toml
        └── <m>/template/              # project templates (per model)

tools/ (binaries, libs) are USER-PROVIDED and may live anywhere / change at
any time — the program references only DEFINITIONS. So these tests assert
the bundled definitions load and templates live under toolchains/; they do
NOT assert anything about tools/ layout.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.config import default_kit_root, load_model, load_toolchain  # noqa: E402

SDK = default_kit_root()


class TestSdkLayout:
    def test_sdk_is_bundled_definitions_only(self):
        # directive: bundled sdk has toolchains/; tools/ is user-provided
        # and may or may not exist — assert ONLY that toolchains/ exists.
        assert (SDK / "toolchains").is_dir(), (
            f"bundled sdk missing toolchains/: {SDK}")

    def test_templates_live_under_toolchains(self):
        # tc201 small template: toolchains/tc201/small/template/
        m = load_model(SDK, "tc201", "small")
        tpl = SDK / m["template"]["path"]
        assert tpl.is_file()
        assert "toolchains" in tpl.parts and "tools" not in tpl.parts


class TestBundledDefinitionsStillLoad:
    @pytest.mark.parametrize("tc,model,marker", [
        ("tc201", "small", "MODEL: SMALL"),
        ("tc201", "large", "MODEL: LARGE"),
        ("openwatcom", "flat", "MODEL: FLAT"),
        ("masm", "small", "MODEL: SMALL"),
    ])
    def test_all_definitions_load_and_markers_match(self, tc, model, marker):
        m = load_model(SDK, tc, model)
        assert m["toolchain"] == tc
        # template is NOT a special section: marker checked only when
        # the model declares [template]
        template = m.get("template")
        if isinstance(template, dict) and template.get("path"):
            from dosforge.template import check_model_marker
            check_model_marker(SDK / template["path"], marker)
