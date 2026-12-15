"""Host-side use of the OpenCode Shared Sign-in: the Writing Model, the Credentials Transfer and the Builder gate.

Each use reads the key under a shared lease and releases it, so no consumer blocks another. The environment is not a
Sign-in source: a Factory Host seeds its store from the environment once (ADR 0204).
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from sandbox.sign_ins import SignIns, sign_ins

from ._flow import BLOB, HOST_KIND, PROVIDER, SignInUnavailable, acquire, release

RUN_TTL_SECONDS = 900
TRANSFER_LABEL = "Credentials Transfer"


def _signs(store) -> SignIns:
    return sign_ins() if store is None else SignIns(store.database)


@contextmanager
def shared_key(signs: SignIns, *, consumer_label: str, consumer_kind: str = HOST_KIND,
               selection: str | None = None) -> Iterator[str]:
    """The key of the automatic choice, or of the named Sign-in, held under a shared lease for the block."""
    lease = acquire(signs, selection, consumer_label=consumer_label, ttl_seconds=RUN_TTL_SECONDS,
                    consumer_kind=consumer_kind)
    try:
        yield lease.files[BLOB].decode("utf-8")
    finally:
        release(lease)


def read_key(signs: SignIns, *, consumer_label: str, consumer_kind: str = HOST_KIND) -> str | None:
    """The key of the automatic choice, read under a short shared lease; None when no Sign-in can be used."""
    try:
        with shared_key(signs, consumer_label=consumer_label, consumer_kind=consumer_kind) as key:
            return key
    except SignInUnavailable:
        return None


def stored_key(signs: SignIns) -> str | None:
    """The key a Credentials Transfer carries: the automatic choice's, or None when no Sign-in can be used."""
    return read_key(signs, consumer_label=TRANSFER_LABEL)


def is_available(env: Mapping[str, str] | None = None, store=None) -> bool:
    """Whether OpenCode is offered: an OpenCode Sign-in is eligible now. ``env`` is accepted for existing callers only."""
    return any(row["eligible"] for row in _signs(store).eligibility(PROVIDER))
