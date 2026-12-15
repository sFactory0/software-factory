"""Host-side refresh of one Antigravity Sign-in under a short shared lease.

A refresh holds a shared lease, so it never blocks another consumer. Every rotated token is saved through the lease
before the lease ends; a lost lease raises, so a rotation is never dropped silently. Model calls read their credentials
through the Quota Refresher's seam (``sandbox.quotas._antigravity.open_lease``), which settles what a call rotated.
"""

import logging

from sandbox.sign_ins import Lease, LeaseLost, NoSignInAvailable

from . import _oauth
from ._models import Credentials, blob_of, credentials_of, now

logger = logging.getLogger(__name__)
PROVIDER = "antigravity"
HOST_REFRESH = "host_refresh"
REFRESH_MARGIN_SECONDS = 60
HOST_TTL_SECONDS = 300
_UNAVAILABLE_TEXT = {
    "not_ready": "This Antigravity Sign-in needs signing in again.",
    "login_in_progress": "A sign-in is in progress for this Antigravity Sign-in.",
    "removal_pending": "This Antigravity Sign-in is being removed.",
}
_UNAVAILABLE_DEFAULT = "This Antigravity Sign-in is not available right now."


def acquire(signs, sign_in_id: str, *, consumer_label: str, ttl_seconds: float,
            consumer_kind: str = HOST_REFRESH) -> Lease:
    """A shared lease on one named Sign-in. A Sign-in that cannot be leased now is a ValueError for the caller."""
    try:
        return signs.lease(PROVIDER, consumer_kind=consumer_kind, consumer_label=consumer_label,
                           selection=sign_in_id, ttl_seconds=ttl_seconds)
    except NoSignInAvailable as exc:
        raise ValueError(_UNAVAILABLE_TEXT.get(exc.reason, _UNAVAILABLE_DEFAULT)) from None


def release(lease: Lease) -> None:
    """Give a host use's lease back. A use that outlived its shared lease finds the store has already dropped it."""
    try:
        lease.release()
    except LeaseLost:
        logger.info("A host use outlived its shared Sign-in lease; the store had already dropped it")


def refreshed(signs, lease: Lease) -> Credentials:
    """The lease's credentials, refreshed and saved when the access token is near expiry.

    A revoked refresh credential marks the Sign-in as needing sign-in and raises ``AuthenticationRequired``.
    """
    credentials = credentials_of(lease.files)
    if credentials.expires_at > now() + REFRESH_MARGIN_SECONDS:
        return credentials
    try:
        rotated = _oauth.refresh(credentials)
    except _oauth.AuthenticationRequired:
        signs.mark_sign_in_required(lease.sign_in_id)
        raise
    lease.save(blob_of(rotated))
    return rotated


def refresh_for_host(signs, sign_in_id: str, *, consumer_kind: str = HOST_REFRESH,
                     consumer_label: str = "Host refresh") -> dict:
    """Refresh one Sign-in for host use and return its credentials. The result carries secrets: host code only."""
    lease = acquire(signs, sign_in_id, consumer_label=consumer_label, ttl_seconds=HOST_TTL_SECONDS,
                    consumer_kind=consumer_kind)
    try:
        return refreshed(signs, lease).model_dump()
    finally:
        release(lease)
