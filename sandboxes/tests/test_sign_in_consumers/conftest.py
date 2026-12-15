"""Consumer lease fixtures: a real SQLite file in a temporary directory, a controlled clock, synthetic blobs."""

from __future__ import annotations

import pytest

from sandbox.sign_ins import SignIns

SYNTHETIC_FILES = {
    "codex": {"auth.json": b'{"tokens":{"access_token":"synthetic-access","refresh_token":"synthetic-refresh"}}'},
    "claude": {
        ".credentials.json": b'{"claudeAiOauth":{"accessToken":"synthetic-claude"}}',
        ".claude.json": b'{"oauthAccount":{"emailAddress":"synthetic"}}',
    },
    "antigravity": {"credentials.json": b'{"access_token":"","refresh_token":"synthetic-antigravity","expires_at":0}'},
    "opencode": {"key": b"synthetic-opencode-key-0001"},
}


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def signs(tmp_path, clock) -> SignIns:
    return SignIns(str(tmp_path / "factory.db"), clock=clock)


@pytest.fixture
def add_signed_in(signs):
    """Create a card and complete its first login. Returns the sign-in id."""

    def make(provider: str = "codex", *, identity: str | None = "user@example.test", name: str = "Work") -> str:
        account = signs.create_account(provider, name)
        sign_in_id = account["sign_ins"][0]["id"]
        if provider in ("codex", "claude"):
            attempt = signs.begin_login(sign_in_id)
            signs.publish_login(sign_in_id, attempt["id"], SYNTHETIC_FILES[provider], identity, identity)
        else:
            signs.set_credentials(sign_in_id, SYNTHETIC_FILES[provider], identity=identity)
        return sign_in_id

    return make
