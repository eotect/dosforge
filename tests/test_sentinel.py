"""Tests for the sentinel-file protocol (contract §6.4).

Windows side judges success ONLY from sentinel files — never from
DOSBox exit codes or stdout (§15). Judgment table:

    build.ok exists, build.err absent  -> success
    build.err exists                   -> failure, print build.log
    neither exists                     -> failure "script did not finish
                                          (timeout or crash)"
    both exist                         -> failure "sentinel conflict"
"""
from __future__ import annotations

import pytest

from dosforge.errors import CrodevError
from dosforge.sentinel import SentinelJudge, SentinelSet, judge_sentinels


@pytest.fixture()
def build_dir(tmp_path):
    d = tmp_path / "build"
    d.mkdir()
    return d


def names(d):
    return SentinelSet(
        ok=d / "build.ok", err=d / "build.err", exitcode=d / "exitcode.txt"
    )


class TestJudgeSentinels:
    def test_ok_only_is_success(self, build_dir):
        (build_dir / "build.ok").write_text("")
        r = judge_sentinels(names(build_dir))
        assert r.success is True

    def test_err_present_is_failure_with_log(self, build_dir):
        (build_dir / "build.err").write_text("")
        (build_dir / "build.log").write_text("line1\nline2\n", encoding="utf-8")
        r = judge_sentinels(names(build_dir), log_path=build_dir / "build.log")
        assert r.success is False
        assert r.reason == "failed"
        assert "line1" in r.log_content

    def test_neither_is_timeout_or_crash(self, build_dir):
        r = judge_sentinels(names(build_dir))
        assert r.success is False
        assert r.reason == "unfinished"
        assert "超时" in r.detail or "timeout" in r.detail.lower()

    def test_both_is_conflict(self, build_dir):
        (build_dir / "build.ok").write_text("")
        (build_dir / "build.err").write_text("")
        r = judge_sentinels(names(build_dir))
        assert r.success is False
        assert r.reason == "conflict"

    def test_exitcode_read_when_present(self, build_dir):
        (build_dir / "build.ok").write_text("")
        (build_dir / "exitcode.txt").write_text("0", encoding="utf-8")
        r = judge_sentinels(names(build_dir))
        assert r.exitcode == 0

    def test_failure_carries_error_payload(self, build_dir):
        (build_dir / "build.err").write_text("")
        r = judge_sentinels(names(build_dir))
        assert isinstance(r.error, CrodevError)
        assert r.error.category == "BUILD" or r.error.category == "DOSBOX"


class TestSentinelSet:
    def test_clear_removes_all_sentinels(self, build_dir):
        s = names(build_dir)
        for p in (s.ok, s.err, s.exitcode):
            p.write_text("", encoding="utf-8")
        s.clear()
        assert not any(p.exists() for p in (s.ok, s.err, s.exitcode))

    def test_clear_tolerates_missing(self, build_dir):
        names(build_dir).clear()  # no exception

    def test_write_success(self, build_dir):
        s = names(build_dir)
        s.write_success()
        assert s.ok.exists()
        assert s.exitcode.read_text(encoding="utf-8").strip() == "0"

    def test_write_failure(self, build_dir):
        s = names(build_dir)
        s.write_failure(exitcode=2)
        assert s.err.exists()
        assert s.exitcode.read_text(encoding="utf-8").strip() == "2"


class TestSentinelJudgeWait:
    def test_wait_returns_when_sentinel_appears(self, build_dir):
        s = names(build_dir)
        # simulate the DOS side writing build.ok after two polls
        state = {"polls": 0}

        def fake_sleep(_seconds):
            state["polls"] += 1
            if state["polls"] >= 2:
                s.write_success()

        j = SentinelJudge(s, timeout_seconds=5, poll_interval=0.01, sleep=fake_sleep)
        result = j.wait()
        assert result.success is True
        assert state["polls"] == 2

    def test_wait_times_out(self, build_dir):
        s = names(build_dir)
        j = SentinelJudge(s, timeout_seconds=0.03, poll_interval=0.01, sleep=None)
        result = j.wait()
        assert result.success is False
        assert result.reason == "unfinished"

    def test_wait_failure_sentinel(self, build_dir):
        s = names(build_dir)
        s.write_failure(exitcode=1)
        j = SentinelJudge(s, timeout_seconds=1, poll_interval=0.01)
        result = j.wait()
        assert result.success is False
        assert result.reason == "failed"
