"""Pending-work claims: claim and release the PRs and issues that parallel runs must not share.

Skills call the command line in ``cli.py`` through ``__main__.py``. The functions below are the
same operations for tests and for callers inside Python.
"""

from .claims import claim_ids, claim_named, walk
from .cli import main
from .locks import exclusive_lock, run_with_merge_lock
from .model import CLAIM_LABEL, ClaimError, GhError, Item, LockBusy, UsageError, claim_comment
from .releases import Named, parse_release_arguments, release_named, release_own

__all__ = [
    "CLAIM_LABEL",
    "ClaimError",
    "GhError",
    "Item",
    "LockBusy",
    "Named",
    "UsageError",
    "claim_comment",
    "claim_ids",
    "claim_named",
    "exclusive_lock",
    "main",
    "parse_release_arguments",
    "release_named",
    "release_own",
    "run_with_merge_lock",
    "walk",
]
