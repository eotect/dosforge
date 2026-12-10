"""Sentinel-file protocol (contract §6.4) — the ONLY success channel
from the DOS side back to Windows (§15: never trust DOSBox exit codes
or stdout).

Sentinels live in the build directory:
    build.ok / build.err / exitcode.txt   (names come from [build].sentinels)

Judgment table (§6.4):
    ok present, err absent  -> success
    err present             -> failure (BUILD-0xx), build.log printed by caller
    neither present         -> failure "script did not finish (timeout or crash)"
    both present            -> failure "sentinel conflict (script logic error)"
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from dosforge.errors import CrodevError


@dataclass
class SentinelSet:
    """The three sentinel paths for one build."""

    ok: Path
    err: Path
    exitcode: Path

    def clear(self) -> None:
        """Delete old sentinels (called at script start on DOS side and by build)."""
        for p in (self.ok, self.err, self.exitcode):
            p.unlink(missing_ok=True)

    def write_success(self) -> None:
        self.ok.write_text("", encoding="utf-8")
        self.exitcode.write_text("0", encoding="utf-8")

    def write_failure(self, exitcode: int = 1) -> None:
        self.err.write_text("", encoding="utf-8")
        self.exitcode.write_text(str(exitcode), encoding="utf-8")


@dataclass
class SentinelResult:
    """Outcome of judging sentinels after a DOS-side run."""

    success: bool
    reason: str            # "success" | "failed" | "unfinished" | "conflict"
    detail: str = ""
    exitcode: int | None = None
    log_content: str = ""
    error: CrodevError | None = None


def judge_sentinels(
    sentinels: SentinelSet, log_path: Path | None = None
) -> SentinelResult:
    """Apply the §6.4 judgment table to the sentinel files on disk."""
    ok_present = sentinels.ok.is_file()
    err_present = sentinels.err.is_file()

    log_content = ""
    if log_path is not None and log_path.is_file():
        log_content = log_path.read_text(encoding="utf-8", errors="replace")

    exitcode: int | None = None
    if sentinels.exitcode.is_file():
        raw = sentinels.exitcode.read_text(encoding="utf-8", errors="replace").strip()
        try:
            exitcode = int(raw)
        except ValueError:
            exitcode = None

    if ok_present and err_present:
        return SentinelResult(
            success=False,
            reason="conflict",
            detail="sentinel conflict: both build.ok and build.err exist (script logic error)",
            exitcode=exitcode,
            log_content=log_content,
            error=CrodevError("BUILD", 3, "sentinel conflict: both ok and err sentinels exist",
                              file=str(sentinels.ok.parent),
                              hint="fix the generated DOS script so exactly one sentinel is written"),
        )

    if ok_present:
        return SentinelResult(success=True, reason="success",
                              exitcode=exitcode, log_content=log_content)

    if err_present:
        code = exitcode if exitcode not in (None, 0) else 1
        return SentinelResult(
            success=False,
            reason="failed",
            detail=f"DOS-side command failed (exitcode {exitcode})",
            exitcode=exitcode,
            log_content=log_content,
            error=CrodevError("BUILD", code, "DOS-side command failed",
                              file=str(log_path) if log_path else None,
                              hint="inspect the build log printed above or at this path"),
        )

    return SentinelResult(
        success=False,
        reason="unfinished",
        detail="DOS script did not finish: no sentinel written (possible timeout or crash)",
        exitcode=exitcode,
        log_content=log_content,
        error=CrodevError("BUILD", 2, "DOS script did not finish (timeout or crash)",
                          file=str(log_path) if log_path else None,
                          hint="check the build log; if DOSBox hung, raise [build].timeout_seconds"),
    )


class SentinelJudge:
    """Polls for sentinels until they appear or the timeout elapses.

    sleep is injectable for tests; defaults to time.sleep.
    """

    def __init__(
        self,
        sentinels: SentinelSet,
        timeout_seconds: float,
        poll_interval: float = 0.1,
        sleep=None,
    ):
        self.sentinels = sentinels
        self.timeout_seconds = timeout_seconds
        self.poll_interval = poll_interval
        self._sleep = sleep or time.sleep

    def wait(self) -> SentinelResult:
        deadline = time.monotonic() + self.timeout_seconds
        while True:
            result = judge_sentinels(self.sentinels)
            if result.reason in ("success", "failed", "conflict"):
                return result
            if time.monotonic() >= deadline:
                return judge_sentinels(self.sentinels)  # unfinished (or just-written)
            self._sleep(self.poll_interval)
