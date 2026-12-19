"""Antigravity Sign-ins in a Credentials Transfer (ADR 0132): the ready ones carried out, and one that arrived added.

An arrived Sign-in becomes a new card without any call to Google, and the operator is told to remove it from the source
Factory, because two Factories that share one refresh token may conflict (ADR 0204).
"""

from . import _host
from ._models import Credentials, blob_of, credentials_of

PROVIDER = "antigravity"
TRANSFER_LABEL = "Credentials Transfer"


class AlreadyPresent(ValueError):
    """This Google account already has an Antigravity Sign-in here; the message is fixed text."""


def carried(signs) -> list[dict]:
    """Each ready Antigravity Sign-in with its card and identity, read under a short shared lease."""
    items = []
    for row in signs.eligibility(PROVIDER):
        if not row["eligible"]:
            continue
        lease = _host.acquire(signs, row["id"], consumer_label=TRANSFER_LABEL, ttl_seconds=_host.HOST_TTL_SECONDS)
        try:
            credentials = credentials_of(lease.files)
        finally:
            _host.release(lease)
        card = signs.account(row["account_id"])
        items.append({
            "name": card["name"], "email": card["identity_label"], "subject": card["identity"],
            "refresh_token": credentials.refresh_token,
            "client_id": credentials.client_id, "client_secret": credentials.client_secret,
        })
    return items


def add_transferred(signs, *, name: str, subject: str | None, refresh_token: str, client_id: str,
                    client_secret: str) -> None:
    """Add a signed-in Sign-in as a new card, without contacting Google; an access token is fetched on first use.

    The store labels a direct write's identity with the subject; the e-mail label arrives with the next verified login.
    """
    if subject and any(card["identity"] == subject for card in signs.accounts(PROVIDER)):
        raise AlreadyPresent("This Google account already has an Antigravity Sign-in on this Factory.")
    credentials = Credentials(refresh_token=refresh_token, client_id=client_id, client_secret=client_secret)
    card = signs.create_account(PROVIDER, name)
    try:
        signs.set_credentials(card["sign_ins"][0]["id"], blob_of(credentials), identity=subject or None)
    except Exception:
        # A refused write must not leave an empty card behind; an idle card is deleted at once.
        signs.remove_account(card["id"])
        raise
