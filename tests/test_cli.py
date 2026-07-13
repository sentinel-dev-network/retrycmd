"""End-to-end CLI tests."""
from __future__ import annotations

import subprocess
import sys

import pytest

from retrycmd.cli import build_parser, main, parse_args


def test_parse_args_captures_command_after_dash_dash():
    ns = parse_args(["--max-attempts", "3", "--", sys.executable, "-c", "print(1)"])
    assert ns.max_attempts == 3
    assert ns.command[0] == sys.executable
    assert "-c" in ns.command


def test_parse_args_errors_without_command():
    with pytest.raises(SystemExit):
        parse_args(["--max-attempts", "3"])


def test_parse_args_defaults():
    ns = parse_args(["--", "true"])
    assert ns.max_attempts == 5
    assert ns.base_delay == 1.0
    assert ns.max_delay == 60.0
    assert ns.factor == 2.0
    assert ns.jitter is False
    assert ns.quiet is False


def test_parse_args_on_codes_parsed_as_ints():
    ns = parse_args(["--on-codes", "502,503, 504", "--", "true"])
    assert ns.on_codes == [502, 503, 504]


def test_parse_args_bad_on_codes():
    with pytest.raises(SystemExit):
        parse_args(["--on-codes", "not,ints", "--", "true"])


def test_main_success_returns_zero():
    rc = main([
        "--max-attempts", "2", "--base-delay", "0", "--quiet",
        "--", sys.executable, "-c", "import sys; sys.exit(0)",
    ])
    assert rc == 0


def test_main_all_fail_returns_child_exit_code():
    rc = main([
        "--max-attempts", "3", "--base-delay", "0", "--quiet",
        "--", sys.executable, "-c", "import sys; sys.exit(7)",
    ])
    assert rc == 7


def test_main_on_codes_filter_blocks_retry():
    # child exits 1, on-codes=42 → no retry, propagate 1 immediately
    rc = main([
        "--max-attempts", "5", "--base-delay", "0", "--on-codes", "42", "--quiet",
        "--", sys.executable, "-c", "import sys; sys.exit(1)",
    ])
    assert rc == 1


def test_main_success_codes_custom():
    rc = main([
        "--max-attempts", "3", "--base-delay", "0", "--success-codes", "2", "--quiet",
        "--", sys.executable, "-c", "import sys; sys.exit(2)",
    ])
    assert rc == 2


def test_main_timeout_flag_records_timeout():
    # 5s sleep with 0.1s timeout, 2 attempts → should end with 124
    rc = main([
        "--max-attempts", "2", "--base-delay", "0", "--timeout", "0.1", "--quiet",
        "--", sys.executable, "-c", "import time; time.sleep(5)",
    ])
    assert rc == 124


def test_cli_via_module_invocation():
    """Invoke `python -m retrycmd.cli` to confirm the console entry works."""
    cp = subprocess.run(
        [sys.executable, "-m", "retrycmd.cli",
         "--max-attempts", "2", "--base-delay", "0", "--quiet",
         "--", sys.executable, "-c", "import sys; sys.exit(0)"],
        capture_output=True, text=True, timeout=15,
    )
    assert cp.returncode == 0


def test_cli_via_module_invocation_failure_propagates():
    cp = subprocess.run(
        [sys.executable, "-m", "retrycmd.cli",
         "--max-attempts", "2", "--base-delay", "0", "--quiet",
         "--", sys.executable, "-c", "import sys; sys.exit(9)"],
        capture_output=True, text=True, timeout=15,
    )
    assert cp.returncode == 9


def test_build_parser_help_does_not_crash():
    parser = build_parser()
    # generating help formats every argument — a smoke check that all metadata parses
    text = parser.format_help()
    assert "retrycmd" in text
    assert "--max-attempts" in text
    assert "--on-codes" in text
