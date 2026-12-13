"""A plain native host command must still produce a passing verdict.

The sentinel protocol exists because DOSBox is a GUI program: its exit code
is not evidence, only the files the DOS script writes are. A native phase
— `nasm -f win64`, `ld`, or running the resulting .exe — has no DOS script
and therefore writes no sentinel of its own.

Without the builder writing build.ok for such phases, the final verdict
read an empty sentinel directory and failed with BUILD-002 ("DOS script did
not finish") even though every command had succeeded and printed its
output.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from dosforge.sentinel import judge_sentinels, SentinelSet  # noqa: E402


class TestNativePhaseSentinel:
    def test_build_ok_alone_is_success(self, tmp_path):
        """The verdict the builder relies on after a native phase."""
        (tmp_path / "build.ok").write_text("", encoding="utf-8")
        sentinels = SentinelSet(
            ok=tmp_path / "build.ok",
            err=tmp_path / "build.err",
            exitcode=tmp_path / "exitcode.txt",
        )
        result = judge_sentinels(sentinels)
        assert result.success, f"build.ok alone must pass, got {result.reason}"

    def test_no_sentinel_is_not_success(self, tmp_path):
        """Sanity: the empty directory that produced the false failure."""
        sentinels = SentinelSet(
            ok=tmp_path / "build.ok",
            err=tmp_path / "build.err",
            exitcode=tmp_path / "exitcode.txt",
        )
        result = judge_sentinels(sentinels)
        assert not result.success, "an empty sentinel dir must not pass"
