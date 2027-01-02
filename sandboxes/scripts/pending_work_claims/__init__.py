"""Pending-work claims: claim and release the PRs and issues that parallel runs must not share.

Skills call the command line in ``cli.py`` through ``__main__.py``. The functions below are the
same operations for tests and for callers inside Python.
"""

from .claims import claim_ids, claim_named, walk
from .cli import main
from .conflict_cache import (
    DEFAULT_CACHE_DIR,
    build_index,
    cache_dir_for_repo,
    content_hash,
    mark_checked,
    search_items,
    show_items,
)
from .conflict_rank import rank_items
from .conflict_sync import sync_cache
from .locks import exclusive_lock, run_with_merge_lock
from .model import CLAIM_LABEL, ClaimError, GhError, Item, LockBusy, UsageError, claim_comment
from .releases import Named, parse_release_arguments, release_named, release_own

__all__ = [
    "CLAIM_LABEL",
    "DEFAULT_CACHE_DIR",
    "ClaimError",
    "GhError",
    "Item",
    "LockBusy",
    "Named",
    "UsageError",
    "build_index",
    "cache_dir_for_repo",
    "claim_comment",
    "claim_ids",
    "claim_named",
    "content_hash",
    "exclusive_lock",
    "main",
    "mark_checked",
    "parse_release_arguments",
    "rank_items",
    "release_named",
    "release_own",
    "run_with_merge_lock",
    "search_items",
    "show_items",
    "sync_cache",
    "walk",
]
