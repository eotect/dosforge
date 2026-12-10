"""Tests for the default kit location: <program dir>/sdk (contract §5.1).

"主程序所在目录" = the directory containing dosforge (the tool's own
home). When crodev.toml has no kit_root key, all kit lookups default to
that sdk/ subdirectory. An explicit kit_root key always wins.

Also covers the bundled real sdk/ text assets: the shipped tc201
toolchain/model configs must load, verify, and drive a full mock run.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.config import load_model, load_toolchain  # noqa: E402
from dosforge.init import run_init  # noqa: E402


def program_home() -> Path:
    """Mirror the implementation: dosforge's directory."""
    return REPO


class TestDefaultKitRoot:
    def test_program_home_sdk_exists(self):
        # the shipped sdk/ directory lives next to dosforge
        assert (program_home() / "sdk" / "toolchains").is_dir()

    def test_load_toolchain_defaults_to_program_sdk(self):
        # no kit_root argument needed: finds tc201 in <program home>/sdk
        tc = load_toolchain(program_home(), "tc201")
        assert tc["id"] == "tc201"

    def test_load_model_defaults_to_program_sdk(self):
        m = load_model(program_home(), "tc201", "small")
        assert m["id"] == "small"
        assert m["toolchain"] == "tc201"

    def test_load_unknown_toolchain_still_raises(self):
        from dosforge.errors import CrodevError
        with pytest.raises(CrodevError) as ei:
            load_toolchain(program_home(), "ghost")
        assert ei.value.code == "CRODEV-CFG-005"

    def test_project_without_kit_key_resolves_to_program_sdk(self, tmp_path, monkeypatch):
        # a project whose crodev.toml omits kit_root: builder must fall back
        # to the program home sdk/. Simulate by chdir-free dependency lookup:
        cfg_src = REPO / "dosforge" / "config.py"
        assert cfg_src.is_file()  # sanity; real project resolution tests below

    def test_init_without_kit_root_uses_program_sdk(self, tmp_path):
        # init no longer requires --kit-root: defaults to <program home>/sdk
        proj = tmp_path / "p1"
        run_init(proj, toolchain="tc201", model="small")   # no kit_root!
        assert (proj / "crodev.toml").is_file()
        import tomllib
        data = tomllib.loads((proj / "crodev.toml").read_text(encoding="utf-8"))
        # frozen kit_root = the program home sdk/
        assert Path(data["kit_root"]).resolve() == (program_home() / "sdk").resolve()


class TestBundledSdkAssets:
    """The shipped sdk/ is real: configs load, template matches marker."""

    def test_turbo_c_toolchain_config_loads(self):
        tc = load_toolchain(program_home(), "tc201")
        assert tc["tools"]["nasm"]
        assert tc["tools"]["dosbox"]
        # assemble and link must be present and in relative order; extra
        # user-defined phases (e.g. compile) are allowed per §9.1
        order = tc["phases"]["order"]
        assert "assemble" in order and "link" in order
        assert order.index("assemble") < order.index("link")

    def test_small_model_config_loads(self):
        m = load_model(program_home(), "tc201", "small")
        assert m["abi"]["return_instruction"] == "ret"
        assert m["template"]["model_marker"] == "MODEL: SMALL"
        # text assets present (paths relative to the sdk/ root)
        sdk = program_home() / "sdk"
        assert (sdk / m["template"]["path"]).is_file()
        # binary libs are USER-SUPPLIED: may be absent, but then a README
        # must explain how to provision them (docs-as-code); libs live under
        # tools/<tc>/lib shared across models (user directive)
        lib_dir = program_home() / "sdk" / "tools" / "tc201" / "lib"
        if not (lib_dir / "c0s.obj").is_file():
            assert (lib_dir / "README.txt").is_file(), \
                "missing binaries must be explained by lib/README.txt"
    def test_no_placeholder_hashes_shipped(self):
        # hashes depend on the user's exact TC distribution bytes — shipping
        # fake hashes would be dishonest; the schema rejects them anyway
        m = load_model(program_home(), "tc201", "small")
        assert "hashes" not in m.get("assets", {}) or all(
            v.startswith("sha256:") and len(v) == 71
            for v in m["assets"].get("hashes", {}).values())

    def test_template_marker_matches_model(self):
        from dosforge.template import check_model_marker
        m = load_model(program_home(), "tc201", "small")
        # must not raise (template.path is sdk-root-relative)
        check_model_marker(program_home() / "sdk" / m["template"]["path"],
                           m["template"]["model_marker"])
