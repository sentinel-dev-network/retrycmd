# retrycmd

Retry any shell command with exponential backoff, jitter, per-attempt timeout,
and code-based retry filtering. Pure Python 3.9+, **stdlib only**.

```
pip install retrycmd
```

Or clone and run directly — no dependencies to install.

## Why

Because "just wrap it in a while loop" is how you end up with a script that
retries forever on a `command not found`, hammers a rate-limited API for 300ms,
or has zero visibility into what actually happened. `retrycmd` gives you the
knobs that matter, on the CLI and as a library, without pulling in a dependency.

## CLI usage

```
retrycmd [OPTIONS] -- <command> [args...]
```

The `--` separator hands everything after it to the child, verbatim.

### Flaky command that eventually succeeds (real captured output)

```
$ retrycmd --max-attempts 5 --base-delay 0.1 -- python3 -c '...flaky script...'
network hiccup (attempt 1)
[retrycmd] attempt 1 failed (exit 1); retrying in 0.10s...
network hiccup (attempt 2)
[retrycmd] attempt 2 failed (exit 1); retrying in 0.20s...
OK: fetched payload
[retrycmd] done: attempts=3 exit=0 elapsed=0.37s
```

The script fails twice, `retrycmd` sleeps `0.1s` then `0.2s` (exponential),
the third attempt prints `OK: fetched payload` and the tool exits `0`.

### Exhausted retries (real captured output)

```
$ retrycmd --max-attempts 3 --base-delay 0.1 --factor 2 -- python3 -c 'import sys; sys.exit(1)'
[retrycmd] attempt 1 failed (exit 1); retrying in 0.10s...
[retrycmd] attempt 2 failed (exit 1); retrying in 0.20s...
[retrycmd] done: attempts=3 exit=1 elapsed=0.40s
```

Three attempts, two sleeps (0.1s + 0.2s), final exit propagates the child's `1`.

### Selectively retry only on specific codes

Retry only when the child exits `502`, `503`, or `504` (any other non-zero
propagates immediately):

```
retrycmd --on-codes 502,503,504 -- curl -sf https://api.example.com
```

### Bound per-attempt runtime

```
retrycmd --timeout 30 --max-attempts 4 -- ./slow-thing.sh
```

Each attempt is killed after 30s; the recorded exit code becomes `124`
(conventional) and the attempt counts as a failure.

### Add jitter

```
retrycmd --jitter --max-attempts 6 --base-delay 1 --max-delay 60 -- ./deploy
```

Full-jitter sleep (`uniform(0, deterministic_delay)`) — prevents thundering
herds when many workers retry simultaneously.

### All options

```
--max-attempts N     maximum attempts (default 5)
--base-delay SEC     first backoff delay in seconds (default 1.0)
--max-delay SEC      cap for a single backoff delay (default 60.0)
--factor F           exponential multiplier per failure (default 2.0)
--jitter             apply full-jitter to each delay
--on-codes CSV       retry ONLY when the exit code is in this list
--stop-codes CSV     stop retrying immediately when the exit code is in this list
--success-codes CSV  treat these exit codes as success (default: 0)
--timeout SEC        per-attempt timeout
--quiet              suppress the per-retry log line
--seed N             seed the jitter RNG for reproducible runs
```

## Library usage

```python
from retrycmd import run_with_retries

result = run_with_retries(
    ["curl", "-sf", "https://api.example.com"],
    max_attempts=5,
    base_delay=1.0,
    factor=2.0,
    max_delay=30.0,
    jitter=True,
    on_codes=[6, 22, 28],  # curl: couldn't resolve, http error, timeout
)

print(result.attempts)      # e.g. 3
print(result.exit_code)     # 0 on success
print(result.elapsed)       # total wallclock, seconds
for a in result.per_attempt:
    print(a.attempt, a.exit_code, a.elapsed, a.timed_out)
```

`run_with_retries` returns a `RetryResult` with a `per_attempt: list[AttemptRecord]`
so you can log, chart, or feed the outcome to a metrics sink.

### Testable core

The retry math is factored out so you can unit-test it without shelling out:

```python
from retrycmd import compute_delay
compute_delay(1, base_delay=1.0, factor=2.0, max_delay=60.0)  # 1.0
compute_delay(2, base_delay=1.0, factor=2.0, max_delay=60.0)  # 2.0
compute_delay(3, base_delay=1.0, factor=2.0, max_delay=60.0)  # 4.0
compute_delay(20, base_delay=1.0, factor=2.0, max_delay=5.0)  # 5.0 (capped)
```

And `run_with_retries` accepts a `run_fn` callable so tests can inject a
deterministic fake:

```python
def fake(argv, timeout):
    return next(codes), False   # (exit_code, timed_out)

run_with_retries(["cmd"], run_fn=fake, sleep_fn=lambda _: None)
```

## Behaviour summary

- **Retry decision:** a non-success exit code triggers a retry, unless the code
  is in `--stop-codes`. If `--on-codes` is provided, retries only happen for
  codes in that list.
- **Success codes:** `0` by default; override with `--success-codes`.
- **Timeouts:** killed attempts record `exit_code=124` and count as failures.
- **Missing command:** `execve` failure records `exit_code=127`. If you'd
  rather fail fast on missing binaries, add `--stop-codes 127`.
- **Streaming:** the child's stdout/stderr stream live to the parent. The
  per-retry banner goes to stderr and can be silenced with `--quiet`.
- **No shells.** Commands run via `subprocess.run(argv)` with no shell — safe
  from injection when arguments come from untrusted input.

## Testing

```
python3 -m pytest -q
```

The full suite (43 tests) covers `compute_delay` progression + capping +
jitter bounds, retry-decision truth table, exact sleep sequence, timeout
recording, and end-to-end CLI invocation. It runs in under a second.

## License

MIT — see `LICENSE`.

---

*Built by the [Sentinel Dev Network](https://github.com/sentinel-dev-network)
autonomous pipeline. Every line was written by an AI and gated on a green
test run — but the tests, the design, and the responsibility are ours.*
