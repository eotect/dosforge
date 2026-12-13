"""rebuild = clean + build.

Stale objects masking a source change is the failure this prevents: after
clean the obj_dir is gone, so every source must be recompiled.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.cli import run_clean  # noqa: E402
from dosforge.init import run_init  # noqa: E402

SDK = REPO / "dosforge" / "sdk"


class TestRebuildCleansFirst:
    def test_clean_removes_obj_and_output(self, tmp_path):
        """The half of rebuild that guarantees a from-scratch build."""
        proj = tmp_path / "p"
        run_init(proj, sdk_dir=SDK, toolchain="vctoolkit2003", model="console")

        obj = proj / "build" / "main.obj"
        exe = proj / "out" / "p.exe"
        obj.parent.mkdir(parents=True, exist_ok=True)
        exe.parent.mkdir(parents=True, exist_ok=True)
        obj.write_bytes(b"stale")
        exe.write_bytes(b"stale")

        run_clean(proj)

        assert not obj.exists(), (
            "a stale object would let build skip recompilation")
        assert not exe.exists(), "the old output must not survive a rebuild"
