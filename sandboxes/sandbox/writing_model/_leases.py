"""Writing Model calls hold a Sign-in only for the call (ADR 0204).

A call leases the automatic choice of its Provider's eligible Sign-ins under the ``writing_model`` consumer kind. It reads
the credentials through the Quota Refresher's seam: ``open_lease`` writes the leased files to a temporary home and reads
them back, and ``settle`` saves what the call changed, or holds the Sign-in when that cannot be confirmed. The lease
always ends, whatever the call did.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sandbox.quotas._leases import ReadBack, settle
from sandbox.quotas._models import QuotaError
from sandbox.sign_ins import NoSignInAvailable, SignIns

logger = logging.getLogger(__name__)

CONSUMER_KIND = "writing_model"
CONSUMER_LABEL = "Writing Model"
LEASE_SECONDS = 900
# The Writing Model's provider names, mapped to the Sign-in store's Provider ids.
STORE_PROVIDER = {"antigravity": "antigravity", "codex": "codex", "claudeAgent": "claude", "opencode": "opencode"}
TITLES = {"antigravity": "Antigravity", "codex": "Codex", "claude": "Claude", "opencode": "OpenCode"}
# The store's own order for an automatic lease: the most useful reason first.
_PRIORITY = ("all_in_use", "login_in_progress", "unknown_held", "not_ready", "removal_pending")
_MESSAGES = {
    "none_configured": "no {title} sign-in is configured; add one under Settings → Providers",
    "all_in_use": "every {title} sign-in is in use by another run; retry later",
    "login_in_progress": "a {title} sign-in is being signed in; retry when it finishes",
    "unknown_held": "a {title} sign-in is held after an unconfirmed stop; recover it under Settings → Providers",
    "not_ready": "no {title} sign-in is ready; sign in again under Settings → Providers",
    "removal_pending": "{title} sign-ins are being removed; add one under Settings → Providers",
}


def unavailable_text(provider: str, reason: str) -> str:
    """Why no Sign-in can serve a call, as a lower-case clause that follows "is unavailable:"."""
    return _MESSAGES.get(reason, _MESSAGES["not_ready"]).format(title=TITLES[provider])


def reason_of(rows: list[dict]) -> str:
    """The reason to report when eligibility allows nothing: the most useful one present, as the store orders them."""
    if not rows:
        return "none_configured"
    present = {row["reason"] for row in rows}
    return next((reason for reason in _PRIORITY if reason in present), "not_ready")


def _lease(signs: SignIns, provider: str):
    rows = signs.eligibility(provider)
    chosen = next((row for row in rows if row["eligible"]), None)
    if chosen is None:
        raise QuotaError(unavailable_text(provider, reason_of(rows)))
    try:
        return signs.lease(provider, consumer_kind=CONSUMER_KIND, consumer_label=CONSUMER_LABEL,
                           selection=chosen["id"], ttl_seconds=LEASE_SECONDS)
    except NoSignInAvailable as exc:  # another consumer took the choice after the eligibility read
        raise QuotaError(unavailable_text(provider, exc.reason)) from None


@contextmanager
def writing_call(store, provider: str, open_lease: Callable) -> Iterator[object]:
    """One model call through a leased Sign-in of ``provider``: yields the call's profile, then settles the lease."""
    signs = SignIns(store.database)
    lease = _lease(signs, provider)
    read_back = ReadBack()
    try:
        with open_lease(lease, read_back) as profile:
            yield profile
    finally:
        notice = settle(lease, read_back)
        if notice:
            logger.warning("A Writing Model call left its %s Sign-in held: %s", TITLES[provider], notice)
