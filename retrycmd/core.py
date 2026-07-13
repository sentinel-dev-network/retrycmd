"""Core retry logic — pure and testable.

The heavy lifting is factored so `compute_delay` and the retry decision
are unit-testable without invoking any subprocess. The default runner
`_default_run` is the only piece that actually touches the operating
system, and it is fully swappable via the `run_fn` parameter.
"""
from __future__ import annotations

import random
import subprocess
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional, Sequence, Tuple


@dataclass
class AttemptRecord:
    """One recorded execution of the child command."""

    attempt: int
    exit_code: int
    elapsed: float
    timed_out: bool = False


@dataclass
class RetryResult:
    """The final outcome of a `run_with_retries` call."""

    attempts: int
    exit_code: int
    elapsed: float
    per_attempt: List[AttemptRecord] = field(default_factory=list)
    timed_out: bool = False


def compute_delay(
    failures: int,
    base_delay: float,
    factor: float,
    max_delay: float,
    jitter: bool = False,
    rng: Optional[random.Random] = None,
) -> float:
    """Backoff delay to wait after `failures` consecutive failures.

    Deterministic: min(max_delay, base_delay * factor ** (failures - 1)).
    With `jitter=True` (AWS "full jitter"): uniform(0, deterministic_delay).

    `failures` is 1-indexed: after the FIRST failure pass `failures=1` to get
    the delay before the second attempt (equal to `base_delay`).
    """
    if failures < 1:
        raise ValueError("failures must be >= 1")
    if base_delay < 0:
        raise ValueError("base_delay must be >= 0")
    if factor <= 0:
        raise ValueError("factor must be > 0")
    if max_delay < 0:
        raise ValueError("max_delay must be >= 0")
    raw = base_delay * (factor ** (failures - 1))
    capped = min(max_delay, raw)
    if not jitter:
        return capped
    r = rng if rng is not None else random
    return r.uniform(0.0, capped)


def _default_run(argv: Sequence[str], timeout: Optional[float]) -> Tuple[int, bool]:
    """Default runner: exec the child, inheriting stdio.

    Returns (exit_code, timed_out).
    Handles TimeoutExpired (returns 124, the conventional timeout code) and
    FileNotFoundError (returns 127, the conventional "command not found" code).
    """
    try:
        cp = subprocess.run(list(argv), timeout=timeout)
        return cp.returncode, False
    except subprocess.TimeoutExpired:
        return 124, True
    except FileNotFoundError:
        return 127, False


def _should_retry(
    exit_code: int,
    success_codes: Sequence[int],
    on_codes: Optional[Sequence[int]],
    stop_codes: Sequence[int],
) -> bool:
    if exit_code in success_codes:
        return False
    if exit_code in stop_codes:
        return False
    if on_codes is not None:
        return exit_code in on_codes
    return True


def run_with_retries(
    argv: Sequence[str],
    max_attempts: int = 5,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    factor: float = 2.0,
    jitter: bool = False,
    on_codes: Optional[Iterable[int]] = None,
    stop_codes: Iterable[int] = (),
    per_attempt_timeout: Optional[float] = None,
    success_codes: Iterable[int] = (0,),
    quiet: bool = False,
    log_fn: Optional[Callable[[str], None]] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    run_fn: Callable[[Sequence[str], Optional[float]], Tuple[int, bool]] = _default_run,
    rng: Optional[random.Random] = None,
) -> RetryResult:
    """Run `argv`, retrying failures with exponential backoff.

    Behaviour:
      * A retry happens after any non-success exit code UNLESS the code is in
        `stop_codes`, and — if `on_codes` is set — only when the code is also in
        `on_codes`.
      * Between attempts we sleep `compute_delay(failures, base_delay, factor,
        max_delay, jitter)` seconds.
      * The default runner streams the child's stdout/stderr to the parent.
        Swap `run_fn` for a callable `(argv, timeout) -> (exit_code, timed_out)`
        to inject a fake in tests.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")
    if not argv:
        raise ValueError("argv must not be empty")

    on_codes_list: Optional[List[int]] = list(on_codes) if on_codes is not None else None
    stop_codes_list: List[int] = list(stop_codes)
    success_list: List[int] = list(success_codes)
    per_attempt: List[AttemptRecord] = []

    started = time.monotonic()
    code = 0
    timed_out = False

    for attempt in range(1, max_attempts + 1):
        att_start = time.monotonic()
        code, timed_out = run_fn(argv, per_attempt_timeout)
        att_elapsed = time.monotonic() - att_start
        per_attempt.append(
            AttemptRecord(attempt=attempt, exit_code=code, elapsed=att_elapsed, timed_out=timed_out)
        )

        if not _should_retry(code, success_list, on_codes_list, stop_codes_list):
            break
        if attempt == max_attempts:
            break

        delay = compute_delay(attempt, base_delay, factor, max_delay, jitter=jitter, rng=rng)
        if not quiet and log_fn is not None:
            reason = "timeout" if timed_out else f"exit {code}"
            log_fn(f"[retrycmd] attempt {attempt} failed ({reason}); retrying in {delay:.2f}s...")
        if delay > 0:
            sleep_fn(delay)

    total = time.monotonic() - started
    return RetryResult(
        attempts=len(per_attempt),
        exit_code=code,
        elapsed=total,
        per_attempt=per_attempt,
        timed_out=timed_out,
    )
