"""reinit: regenerate crodev.toml from the ids it already carries.

The point is picking up sdk-side changes (new template, new phases)
without hand-merging, so user edits to crodev.toml are deliberately
discarded — that is what the backup is for.

The failure mode that matters: a bad toolchain/model id must NOT leave the
project without a config. Reinit backs up and deletes before calling init,
so the ids are validated first.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.errors import CrodevError  # noqa: E402
from dosforge.init import run_init, run_reinit  # noqa: E402

SDK = REPO / "dosforge" / "sdk"


def _project(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    run_init(proj, sdk_dir=SDK, toolchain="vctoolkit2003", model="console")
    return proj


class TestReinit:
    def test_regenerates_and_backs_up_user_edits(self, tmp_path):
        proj = _project(tmp_path)
        cfg = proj / "crodev.toml"
        cfg.write_text(cfg.read_text(encoding="utf-8")
                       + "# hand edit\n", encoding="utf-8")

        backup, new_cfg = run_reinit(proj, sdk_dir=SDK)

        assert backup.is_file(), "the old config must be preserved"
        assert "# hand edit" in backup.read_text(encoding="utf-8")
        assert new_cfg == cfg
        assert "# hand edit" not in cfg.read_text(encoding="utf-8"), (
            "reinit regenerates from the sdk, discarding user edits")

    def test_keeps_the_same_toolchain_and_model(self, tmp_path):
        proj = _project(tmp_path)
        run_reinit(proj, sdk_dir=SDK)

        import tomllib
        data = tomllib.loads((proj / "crodev.toml").read_text(encoding="utf-8"))
        assert data["toolchain"]["id"] == "vctoolkit2003"
        assert data["model"]["id"] == "console"

    def test_unknown_toolchain_leaves_project_intact(self, tmp_path):
        proj = _project(tmp_path)
        cfg = proj / "crodev.toml"
        cfg.write_text(cfg.read_text(encoding="utf-8").replace(
            'id = "vctoolkit2003"', 'id = "no-such-toolchain"'), encoding="utf-8")
        before = cfg.read_text(encoding="utf-8")

        with pytest.raises(CrodevError):
            run_reinit(proj, sdk_dir=SDK)

        assert cfg.is_file(), "a bad id must not delete the config"
        assert cfg.read_text(encoding="utf-8") == before, "file must be untouched"
        backups = proj / ".crodev" / "backups"
        assert not list(backups.glob("*.toml")), (
            "validation happens before the backup, so no snapshot was taken")

    def test_missing_project_file(self, tmp_path):
        with pytest.raises(CrodevError):
            run_reinit(tmp_path, sdk_dir=SDK)

    def test_missing_model_id(self, tmp_path):
        proj = _project(tmp_path)
        (proj / "crodev.toml").write_text(
            'schema_version = "2.0"\n\n[toolchain]\nid = "vctoolkit2003"\n',
            encoding="utf-8")
        with pytest.raises(CrodevError):
            run_reinit(proj, sdk_dir=SDK)
