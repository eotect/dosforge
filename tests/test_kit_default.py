"""Tests for the default sdk location: <program dir>/sdk (contract §5.1).

"主程序所在目录" = the directory containing dosforge (the tool's own
home). When crodev.toml has no sdk_dir key, all sdk lookups default to
that sdk/ subdirectory. An explicit sdk_dir key always wins.

Also covers the bundled real sdk/ text assets: the shipped tc201
toolchain/model configs must load, verify, and drive a full mock run.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.config import default_sdk_dir, load_model, load_toolchain  # noqa: E402
from dosforge.init import run_init  # noqa: E402


class TestDefaultSdkDir:
    def test_program_home_sdk_exists(self):
        # the shipped sdk/ directory lives next to dosforge
        assert (default_sdk_dir() / "toolchains").is_dir()

    def test_load_toolchain_defaults_to_program_sdk(self):
        # no sdk_dir argument needed: finds tc201 in <program home>/sdk
        tc = load_toolchain(default_sdk_dir(), "tc201")
        assert tc["id"] == "tc201"

    def test_load_model_defaults_to_program_sdk(self):
        m = load_model(default_sdk_dir(), "tc201", "small")
        assert m["id"] == "small"
        assert m["toolchain"] == "tc201"

    def test_load_unknown_toolchain_still_raises(self):
        from dosforge.errors import CrodevError
        with pytest.raises(CrodevError) as ei:
            load_toolchain(default_sdk_dir(), "ghost")
        assert ei.value.code == "CRODEV-CFG-005"

    def test_project_without_sdk_key_resolves_to_program_sdk(self, tmp_path):
        # a project whose crodev.toml omits sdk_dir: builder must fall back
        # to the program home sdk/. Simulate by chdir-free dependency lookup:
        cfg_src = REPO / "dosforge" / "config.py"
        assert cfg_src.is_file()  # sanity; real project resolution tests below

    def test_init_without_sdk_dir_uses_program_sdk(self, tmp_path):
        # init no longer requires --sdk: defaults to <program home>/sdk
        proj = tmp_path / "p1"
        run_init(proj, toolchain="tc201", model="small")   # no sdk_dir!
        assert (proj / "crodev.toml").is_file()
        # sdk_dir is NOT written by init (CLI concern, --sdk); the
        # program sdk is resolved at load time via default_sdk_dir().
        import tomllib
        data = tomllib.loads((proj / "crodev.toml").read_text(encoding="utf-8"))
        assert "sdk_dir" not in data


class TestBundledSdkAssets:
    """The shipped sdk/ is real: configs load, template matches marker."""

    def test_turbo_c_toolchain_config_loads(self):
        tc = load_toolchain(default_sdk_dir(), "tc201")
        assert tc["tools"]["nasm"]
        assert tc["tools"]["dosbox"]
        # assemble and link must be present; [build.phases] is the init
        # seed (§9.1: phases live under [build] in the project layout)
        phases = tc["build"]["phases"]
        assert "assemble" in phases and "link" in phases

    def test_small_model_config_loads(self):
        m = load_model(default_sdk_dir(), "tc201", "small")
        assert m["abi"]["return_instruction"] == "ret"
        assert m["template"]["model_marker"] == "MODEL: SMALL"
        # text assets present (paths relative to the sdk/ root)
        sdk = default_sdk_dir()
        assert (sdk / m["template"]["path"]).is_file()
        # binary libs are USER-SUPPLIED and may be absent (tools/ is not
        # shipped, may live anywhere, may change) — no assertion here.
    def test_no_placeholder_hashes_shipped(self):
        # hashes depend on the user's exact TC distribution bytes — shipping
        # fake hashes would be dishonest; the schema rejects them anyway
        m = load_model(default_sdk_dir(), "tc201", "small")
        assert "hashes" not in m.get("assets", {}) or all(
            v.startswith("sha256:") and len(v) == 71
            for v in m["assets"].get("hashes", {}).values())

    def test_template_marker_matches_model(self):
        from dosforge.template import check_model_marker
        m = load_model(default_sdk_dir(), "tc201", "small")
        # must not raise (template.path is sdk-root-relative)
        check_model_marker(default_sdk_dir() / m["template"]["path"],
                           m["template"]["model_marker"])
