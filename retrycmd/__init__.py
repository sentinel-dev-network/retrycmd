"""retrycmd — retry any shell command with exponential backoff.

Public API:
    from retrycmd import run_with_retries, compute_delay, RetryResult, AttemptRecord
"""
from .core import (
    AttemptRecord,
    RetryResult,
    compute_delay,
    run_with_retries,
)

__version__ = "0.1.0"

__all__ = [
    "AttemptRecord",
    "RetryResult",
    "compute_delay",
    "run_with_retries",
    "__version__",
]
