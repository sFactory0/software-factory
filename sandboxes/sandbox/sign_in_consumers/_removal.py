"""Save-back and removal for a sandbox that stages Sign-ins: read the blobs back, remove the sandbox, then settle.

The order is the contract: exclusive blobs are saved before the sandbox is removed, leases are released only
after the removal is confirmed, and an unconfirmed read, save or removal holds the lease instead.
"""

from __future__ import annotations

from typing import Callable, Iterable

from sandbox.providers import sign_in_blob_names

from ._leases import UNCONFIRMED, AccountLease, hold_all, release_all

REMOVAL_UNCONFIRMED = "The sandbox could not be confirmed removed; its Sign-ins stay reserved until an operator recovers them"


def save_back(
    accounts: Iterable[AccountLease],
    read_blob: Callable[[str, str, int], bytes],
    *,
    log: Callable[[str], None] | None = None,
) -> dict[str, list[str]]:
    """Read each exclusive account's blobs back from its own home and save them. An unreadable or unsaved lease is held.

    ``read_blob(provider, filename, index)`` returns one credential file at that account index. Shared leases never
    write back to the Factory Host. Returns the Providers saved and the Providers held, once per account.
    """
    saved: list[str] = []
    held: list[str] = []
    for index, lease in accounts:
        if lease.sharing != "exclusive":
            continue
        try:
            files = {name: read_blob(lease.provider, name, index) for name in sign_in_blob_names(lease.provider)}
            if not all(files.values()):
                raise ValueError("A credential file is empty")
            lease.save(files)
            saved.append(lease.provider)
        except Exception as exc:  # noqa: BLE001 - keep the lease rather than reuse a stale credential
            held.append(lease.provider)
            hold_all([lease], UNCONFIRMED)
            if log is not None:
                log(
                    f"factory: {lease.provider} credential changes could not be saved; "
                    f"the Sign-in stays reserved ({type(exc).__name__})"
                )
    return {"saved": saved, "held": held}


def settle_removed(
    accounts: Iterable[AccountLease],
    *,
    read_blob: Callable[[str, str, int], bytes],
    remove: Callable[[], None],
    attempted: bool,
    log: Callable[[str], None] | None = None,
) -> dict[str, list[str]]:
    """Save exclusive Sign-ins back when a credential could have reached the sandbox, then remove the sandbox.

    ``attempted`` is False only when staging never began, so no rotation can have happened. A confirmed removal
    releases every lease the store allows. A failed removal holds every lease, because the sandbox may still run.
    """
    account_list = list(accounts)
    leases = [lease for _, lease in account_list]
    outcome = save_back(account_list, read_blob, log=log) if attempted else {"saved": [], "held": []}
    try:
        remove()
    except Exception:
        hold_all(leases, REMOVAL_UNCONFIRMED)
        raise
    release_all(leases)
    return outcome
