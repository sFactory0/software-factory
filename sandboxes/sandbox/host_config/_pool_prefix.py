"""Default Sign-in volume prefixes, and the rule that a prefix is fixed while a working copy sits under it.

A leased Sign-in is staged onto a Modal Volume named ``<prefix>-a`` or ``<prefix>-c`` for as long as its sandbox runs.
The prefix names those working Volumes only: the saved Sign-ins live on the Factory Host, so the prefix is refused as
a change only while a working copy is still on one of its Volumes.

The defaults are ``factory-codex`` and ``factory-claude`` (Volumes ``factory-codex-a`` and so on): they name the
provider and the product, and carry no operator or organization name.
"""

from ._errors import Rejected, Unavailable

DEFAULT_PREFIXES = {"codex": "factory-codex", "claude": "factory-claude"}

LOCKED = "A Sign-in working copy is in use under this prefix. Changing the prefix would orphan it, so the prefix is now read-only until its sandbox stops."
_UNKNOWN = "The Factory Host could not say whether a Sign-in working copy is in use under this prefix, so the prefix was not changed. Try again."


def copies_in_use(provider: str, prefix: str) -> bool:
    """Whether a working copy of ``provider`` is on one of the slot Volumes under ``prefix``. Reads the Factory Host only."""
    from sandbox.apps._store import get_default_store
    from sandbox.sign_in_volumes import in_use_under

    return in_use_under(get_default_store().database, provider, prefix)


def prefix_guard(provider: str):
    def guard(current: str | None, new: str) -> None:
        if current is None or current == new:
            return
        try:
            in_use = copies_in_use(provider, current)
        except Exception:  # noqa: BLE001 - the store's error may name a path or a value; say only that the check failed
            raise Unavailable(_UNKNOWN) from None
        if in_use:
            raise Rejected(LOCKED)

    return guard
