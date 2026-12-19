"""Lease helpers for consumers that stage Sign-ins into a sandbox or an Automation Run.

The Factory Host store (``sandbox.sign_ins``) owns every transition. These helpers reattach a consumer's live
leases after a restart and settle them: save the rotated blobs back, remove the sandbox, then release or hold.
"""

from ._leases import UNCONFIRMED, AccountLease, hold_all, live_leases, release_all
from ._removal import REMOVAL_UNCONFIRMED, save_back, settle_removed

__all__ = [
    "REMOVAL_UNCONFIRMED",
    "UNCONFIRMED",
    "AccountLease",
    "hold_all",
    "live_leases",
    "release_all",
    "save_back",
    "settle_removed",
]
