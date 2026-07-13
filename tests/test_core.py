"""Unit tests for retrycmd.core — pure logic, no real subprocess unless flagged."""
from __future__ import annotations

import random
import sys

import pytest

from retrycmd.core import (
    AttemptRecord,
    RetryResult,
    compute_delay,
    run_with_retries,
    _default_run,
    _should_retry,
)


# ---------- compute_delay --------------------------------------------------

def test_compute_delay_progression():
    assert compute_delay(1, 1.0, 2.0, 60.0) == 1.0
    assert compute_delay(2, 1.0, 2.0, 60.0) == 2.0
    assert compute_delay(3, 1.0, 2.0, 60.0) == 4.0
    assert compute_delay(4, 1.0, 2.0, 60.0) == 8.0
    assert compute_delay(5, 1.0, 2.0, 60.0) == 16.0


def test_compute_delay_capped_at_max():
    assert compute_delay(20, 1.0, 2.0, 5.0) == 5.0


def test_compute_delay_zero_base_yields_zero():
    for i in range(1, 8):
        assert compute_delay(i, 0.0, 2.0, 60.0) == 0.0


def test_compute_delay_constant_when_factor_one():
    for i in range(1, 10):
        assert compute_delay(i, 3.0, 1.0, 60.0) == 3.0


def test_compute_delay_jitter_stays_within_bounds():
    rng = random.Random(0xC0FFEE)
    for _ in range(200):
        d = compute_delay(3, 1.0, 2.0, 60.0, jitter=True, rng=rng)
        assert 0.0 <= d <= 4.0


def test_compute_delay_jitter_varies():
    rng = random.Random(1)
    values = {compute_delay(3, 1.0, 2.0, 60.0, jitter=True, rng=rng) for _ in range(30)}
    # extremely unlikely to be constant with 30 draws
    assert len(values) > 5


def test_compute_delay_rejects_bad_inputs():
    with pytest.raises(ValueError):
        compute_delay(0, 1.0, 2.0, 60.0)
    with pytest.raises(ValueError):
        compute_delay(1, -1.0, 2.0, 60.0)
    with pytest.raises(ValueError):
        compute_delay(1, 1.0, 0.0, 60.0)
    with pytest.raises(ValueError):
        compute_delay(1, 1.0, 2.0, -1.0)


# ---------- _should_retry --------------------------------------------------

def test_should_retry_success_stops():
    assert _should_retry(0, [0], None, []) is False


def test_should_retry_any_nonzero_by_default():
    assert _should_retry(1, [0], None, []) is True
    assert _should_retry(42, [0], None, []) is True


def test_should_retry_on_codes_filter():
    assert _should_retry(42, [0], [42, 43], []) is True
    assert _should_retry(7, [0], [42, 43], []) is False  # not in on_codes


def test_should_retry_stop_codes_win_over_on_codes():
    # 42 is in on_codes AND stop_codes → stop_codes wins
    assert _should_retry(42, [0], [42], [42]) is False


def test_should_retry_custom_success_codes():
    assert _should_retry(2, [0, 2], None, []) is False
    assert _should_retry(3, [0, 2], None, []) is True


# ---------- run_with_retries (mocked runner) -------------------------------

def _seq_runner(codes):
    it = iter(codes)

    def _run(argv, timeout):
        try:
            code = next(it)
        except StopIteration:
            raise AssertionError("runner called more times than expected")
        return (code, False) if not isinstance(code, tuple) else code

    return _run


def test_success_first_try():
    seen = []

    def run(argv, timeout):
        seen.append(list(argv))
        return 0, False

    r = run_with_retries(["cmd", "a"], max_attempts=5, run_fn=run, sleep_fn=lambda _: None)
    assert r.attempts == 1
    assert r.exit_code == 0
    assert seen == [["cmd", "a"]]
    assert len(r.per_attempt) == 1


def test_retries_then_success():
    r = run_with_retries(
        ["cmd"], max_attempts=5, base_delay=0.0,
        run_fn=_seq_runner([1, 1, 0]), sleep_fn=lambda _: None,
    )
    assert r.attempts == 3
    assert r.exit_code == 0
    assert [a.exit_code for a in r.per_attempt] == [1, 1, 0]


def test_max_attempts_exhausted_propagates_last_code():
    r = run_with_retries(
        ["cmd"], max_attempts=4, base_delay=0.0,
        run_fn=_seq_runner([7, 7, 7, 7]), sleep_fn=lambda _: None,
    )
    assert r.attempts == 4
    assert r.exit_code == 7


def test_on_codes_retries_only_matching():
    r = run_with_retries(
        ["cmd"], max_attempts=5, base_delay=0.0, on_codes=[42],
        run_fn=_seq_runner([42, 42, 0]), sleep_fn=lambda _: None,
    )
    assert r.attempts == 3
    assert r.exit_code == 0


def test_on_codes_does_not_retry_unmatched():
    r = run_with_retries(
        ["cmd"], max_attempts=5, base_delay=0.0, on_codes=[42],
        run_fn=_seq_runner([1]), sleep_fn=lambda _: None,
    )
    assert r.attempts == 1
    assert r.exit_code == 1


def test_stop_codes_short_circuits():
    r = run_with_retries(
        ["cmd"], max_attempts=5, base_delay=0.0, stop_codes=[127],
        run_fn=_seq_runner([127]), sleep_fn=lambda _: None,
    )
    assert r.attempts == 1
    assert r.exit_code == 127


def test_sleep_between_attempts_exact_sequence():
    sleeps = []
    r = run_with_retries(
        ["cmd"], max_attempts=4, base_delay=1.0, factor=2.0, max_delay=60.0,
        run_fn=_seq_runner([1, 1, 1, 1]), sleep_fn=sleeps.append,
    )
    # three failed attempts before final; sleeps AFTER attempt 1,2,3 only (not after last)
    assert sleeps == [1.0, 2.0, 4.0]
    assert r.attempts == 4


def test_no_sleep_after_success():
    sleeps = []
    run_with_retries(
        ["cmd"], max_attempts=5, base_delay=1.0,
        run_fn=_seq_runner([0]), sleep_fn=sleeps.append,
    )
    assert sleeps == []


def test_timeout_records_flag_and_default_code():
    r = run_with_retries(
        ["cmd"], max_attempts=2, base_delay=0.0,
        run_fn=_seq_runner([(124, True), (0, False)]),
        sleep_fn=lambda _: None,
    )
    assert r.per_attempt[0].timed_out is True
    assert r.per_attempt[0].exit_code == 124
    assert r.exit_code == 0
    assert r.attempts == 2


def test_default_run_real_subprocess_success():
    r = run_with_retries(
        [sys.executable, "-c", "import sys; sys.exit(0)"],
        max_attempts=1, base_delay=0.0, sleep_fn=lambda _: None,
    )
    assert r.exit_code == 0
    assert r.attempts == 1


def test_default_run_real_subprocess_failure_and_retry():
    r = run_with_retries(
        [sys.executable, "-c", "import sys; sys.exit(3)"],
        max_attempts=2, base_delay=0.0, sleep_fn=lambda _: None,
    )
    assert r.exit_code == 3
    assert r.attempts == 2
    assert r.per_attempt[0].elapsed >= 0.0


def test_default_run_missing_command_returns_127():
    code, timed = _default_run(["definitely-not-a-real-binary-xyz-12345"], timeout=None)
    assert code == 127
    assert timed is False


def test_default_run_timeout_returns_124():
    # Sleep 5s but timeout at 0.1 → should record as timeout.
    code, timed = _default_run(
        [sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.1
    )
    assert code == 124
    assert timed is True


def test_log_fn_receives_message_per_retry():
    logs = []
    run_with_retries(
        ["cmd"], max_attempts=3, base_delay=0.0,
        run_fn=_seq_runner([1, 1, 0]),
        sleep_fn=lambda _: None,
        log_fn=logs.append,
    )
    assert len(logs) == 2
    assert all("retrying in" in m for m in logs)


def test_log_fn_silent_when_quiet():
    logs = []
    run_with_retries(
        ["cmd"], max_attempts=3, base_delay=0.0,
        run_fn=_seq_runner([1, 1, 0]),
        sleep_fn=lambda _: None,
        log_fn=logs.append,
        quiet=True,
    )
    assert logs == []


def test_invalid_max_attempts():
    with pytest.raises(ValueError):
        run_with_retries(["true"], max_attempts=0)


def test_empty_argv_rejected():
    with pytest.raises(ValueError):
        run_with_retries([], max_attempts=1)


def test_result_dataclass_fields():
    r = run_with_retries(
        ["cmd"], max_attempts=1, base_delay=0.0,
        run_fn=_seq_runner([0]), sleep_fn=lambda _: None,
    )
    assert isinstance(r, RetryResult)
    assert isinstance(r.per_attempt[0], AttemptRecord)
    assert r.per_attempt[0].attempt == 1
