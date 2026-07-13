"""retrycmd CLI — thin wrapper over `run_with_retries`.

Usage:
    retrycmd [OPTIONS] -- <command> [args...]

All command arguments after `--` are passed verbatim to the child.
"""
from __future__ import annotations

import argparse
import sys
from typing import List, Optional, Sequence

from .core import run_with_retries


def _parse_int_csv(value: str) -> List[int]:
    if not value.strip():
        return []
    try:
        return [int(x.strip()) for x in value.split(",") if x.strip() != ""]
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"expected comma-separated ints, got {value!r}") from e


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="retrycmd",
        description="Retry any shell command with exponential backoff.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  retrycmd -- curl -sfL https://flaky.example.com\n"
            "  retrycmd --max-attempts 10 --base-delay 2 --jitter -- ./deploy.sh\n"
            "  retrycmd --on-codes 502,503,504 -- curl -sf https://api\n"
        ),
    )
    p.add_argument("--max-attempts", type=int, default=5, help="maximum attempts (default 5)")
    p.add_argument("--base-delay", type=float, default=1.0, help="first backoff delay in seconds (default 1.0)")
    p.add_argument("--max-delay", type=float, default=60.0, help="cap for a single backoff delay (default 60.0)")
    p.add_argument("--factor", type=float, default=2.0, help="exponential multiplier per failure (default 2.0)")
    p.add_argument("--jitter", action="store_true", help="apply full-jitter to each delay")
    p.add_argument("--on-codes", type=_parse_int_csv, default=None,
                   help="retry ONLY when the exit code is in this comma-separated list")
    p.add_argument("--stop-codes", type=_parse_int_csv, default=None,
                   help="stop retrying (propagate) when the exit code is in this list")
    p.add_argument("--success-codes", type=_parse_int_csv, default=None,
                   help="treat these exit codes as success (default: 0)")
    p.add_argument("--timeout", type=float, default=None, help="per-attempt timeout in seconds")
    p.add_argument("--quiet", action="store_true", help="suppress the per-retry log line on stderr")
    p.add_argument("--seed", type=int, default=None, help="seed jitter RNG for reproducible runs")
    p.add_argument("command", nargs=argparse.REMAINDER,
                   help="the command to run (place after `--`)")
    return p


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = build_parser()
    ns = p.parse_args(list(argv) if argv is not None else None)
    cmd = list(ns.command or [])
    # argparse.REMAINDER captures the leading `--` on some platforms; drop it.
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        p.error("no command supplied. Place the command after `--`, e.g. `retrycmd -- ls`.")
    ns.command = cmd
    return ns


import random


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Programmatic entry point. Returns the child's final exit code."""
    ns = parse_args(argv)
    rng = random.Random(ns.seed) if ns.seed is not None else None

    def _log(msg: str) -> None:
        print(msg, file=sys.stderr, flush=True)

    result = run_with_retries(
        ns.command,
        max_attempts=ns.max_attempts,
        base_delay=ns.base_delay,
        max_delay=ns.max_delay,
        factor=ns.factor,
        jitter=ns.jitter,
        on_codes=ns.on_codes if ns.on_codes else None,
        stop_codes=ns.stop_codes or (),
        per_attempt_timeout=ns.timeout,
        success_codes=tuple(ns.success_codes) if ns.success_codes else (0,),
        quiet=ns.quiet,
        log_fn=None if ns.quiet else _log,
        rng=rng,
    )
    if not ns.quiet:
        _log(
            f"[retrycmd] done: attempts={result.attempts} "
            f"exit={result.exit_code} elapsed={result.elapsed:.2f}s"
        )
    return result.exit_code


def main_entry() -> None:  # console_scripts wrapper
    sys.exit(main())


if __name__ == "__main__":
    main_entry()
