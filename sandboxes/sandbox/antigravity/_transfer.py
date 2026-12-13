"""Antigravity Sign-ins for a Credentials Transfer: which ones travel, and adding one that arrived (ADR 0132).

Antigravity credentials are moved, not copied: two hosts that share a refresh token may conflict (ADR 0204 never
exercised rotation across concurrent processes), so an arrived Sign-in is added without any call to Google and the
operator is told to remove it from the source host.
"""

import uuid

from . import _state
from ._models import Account, Credentials
from ._service import AccountService


class AlreadyPresent(ValueError):
    """An account with this name or Google identity is already here; the message is fixed text."""


def transferable(store) -> list[Account]:
    """The Sign-ins that currently hold a usable credential; one that needs signing in again has nothing to move."""
    return [row for row in AccountService(store).accounts() if row.credentials and not row.sign_in_required]


def add_transferred(store, *, name: str, email: str | None, subject: str | None, refresh_token: str, client_id: str, client_secret: str) -> None:
    """Add a signed-in account without contacting Google; an access token is fetched on first use."""
    name = AccountService._name(name)

    def add(state):
        if any(row.name.casefold() == name.casefold() for row in state.accounts):
            raise AlreadyPresent("An Antigravity Sign-in with this name is already on this Factory.")
        if subject and any(row.subject == subject for row in state.accounts):
            raise AlreadyPresent("This Google account already has an Antigravity Sign-in on this Factory.")
        account_id = uuid.uuid4().hex
        instance = "antigravity" if "antigravity" not in state.used_instances else f"antigravity-{_state.slug(name)}-{account_id[:8]}"
        state.accounts.append(Account(
            id=account_id, name=name, instance_id=instance, quota_key=instance, subject=subject or None, email=email or None,
            # An identity that was never confirmed on the source is confirmed here before its credentials can be replaced.
            imported=not subject,
            credentials=Credentials(refresh_token=refresh_token, client_id=client_id, client_secret=client_secret),
        ))
        state.used_instances.append(instance)

    _state.modify(store, add)
