"""Shared test data for the Sign-in store: a controllable clock and synthetic credentials only."""


class Clock:
    """A controllable ``time.time`` for expiry rules."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


# Synthetic blobs only: the store never inspects their content, and no test calls a provider.
SYNTHETIC_FILES = {
    "codex": {"auth.json": b'{"tokens":{"access_token":"synthetic-access","refresh_token":"synthetic-refresh"}}'},
    "claude": {
        ".credentials.json": b'{"claudeAiOauth":{"accessToken":"synthetic-claude"}}',
        ".claude.json": b'{"oauthAccount":{"emailAddress":"synthetic"}}',
    },
    "antigravity": {"credentials.json": b'{"access_token":"","refresh_token":"synthetic-antigravity","expires_at":0}'},
    "opencode": {"key": b"synthetic-opencode-key-0001"},
}
