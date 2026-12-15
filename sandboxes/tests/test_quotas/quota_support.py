"""Shared test data for Quota Refresher tests: a fixed clock, synthetic Sign-in credentials, and card seeding.

Credentials here are synthetic and in the Sign-in store's blob shape. No test sends them to a provider.
"""

import json
from datetime import datetime, timezone

from sandbox.quotas import _runner, _state

NOW = datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc)  # 20:30 in Asia/Kolkata, outside the default No-ping Period
FRESH_EXPIRY = 4_102_444_800  # 2100-01-01T00:00:00Z: an Antigravity token that is never refreshed by accident
SYNTHETIC_KEY = "sk-live-0123456789abcd"  # OpenCode Go key shape; a fake, and never reaches a network


def set_clock(monkeypatch, moment):
    """The state store and the runner each read their own `utc_now`; move both together."""
    monkeypatch.setattr(_state, "utc_now", lambda: moment)
    monkeypatch.setattr(_runner, "utc_now", lambda: moment)


def synthetic_blobs(provider: str) -> dict[str, bytes]:
    """A fresh copy of one Provider's synthetic blobs, keyed by the names the Sign-in store uses."""
    if provider == "codex":
        return {"auth.json": b'{"tokens":{"access_token":"synthetic-codex","refresh_token":"synthetic-codex-refresh"}}'}
    if provider == "claude":
        return {
            ".credentials.json": (b'{"claudeAiOauth":{"accessToken":"synthetic-claude",'
                                  b'"refreshToken":"synthetic-refresh","expiresAt":4102444800000}}'),
            ".claude.json": b'{"oauthAccount":{"emailAddress":"synthetic@example.test"}}',
        }
    if provider == "antigravity":
        return {"credentials.json": antigravity_blob()}
    if provider == "opencode":
        return {"key": SYNTHETIC_KEY.encode()}
    raise KeyError(provider)


def antigravity_blob(*, access_token: str = "synthetic-access", expires_at: float = FRESH_EXPIRY) -> bytes:
    fields = {"access_token": access_token, "refresh_token": "synthetic-refresh", "expires_at": expires_at,
              "client_id": "synthetic-client", "client_secret": "synthetic-secret"}
    return json.dumps(fields).encode("utf-8")


def seed_card(signs, provider: str, name: str, *, identity: str | None = None, sign_ins: int = 1,
              files: dict[str, bytes] | None = None) -> str:
    """Create a Provider Account card with `sign_ins` Sign-ins that hold synthetic credentials. Returns the card id.

    More than one Sign-in on an exclusive card needs the card's identity, as the store requires.
    """
    card = signs.create_account(provider, name)
    card_id = card["id"]
    signs.set_credentials(card["sign_ins"][0]["id"], files or synthetic_blobs(provider), identity=identity)
    for _ in range(sign_ins - 1):
        view = signs.add_sign_in(card_id)
        signs.set_credentials(view["sign_ins"][-1]["id"], files or synthetic_blobs(provider), identity=identity)
    return card_id


def sign_in_ids(signs, card_id: str) -> list[str]:
    return [sign_in["id"] for sign_in in signs.account(card_id)["sign_ins"]]


def stored_files(signs, sign_in_id: str) -> dict[str, bytes]:
    """The blobs as the Sign-in store persisted them, read straight from SQLite."""
    with signs.database.read() as conn:
        raw = conn.execute("SELECT credentials FROM sign_ins WHERE id=?", (sign_in_id,)).fetchone()[0]
    return {name: text.encode("utf-8") for name, text in json.loads(raw).items()}


def lease_kinds(signs, sign_in_id: str, card_id: str) -> list[tuple[str, str]]:
    """(consumer kind, state) of every lease on one Sign-in of a card."""
    sign_in = next(s for s in signs.account(card_id)["sign_ins"] if s["id"] == sign_in_id)
    return [(lease["kind"], lease["state"]) for lease in sign_in["leases"]]


class EpochClock:
    """The Sign-in store's clock, in epoch seconds, so a test can move it past a lease's time limit."""

    def __init__(self, moment: datetime = NOW) -> None:
        self.now = moment.timestamp()

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds
