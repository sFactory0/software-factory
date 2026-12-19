"""Shared synthetic key values, the scripted usage endpoint, and a stored-key reader for OpenCode Sign-in tests."""

import json

KEY = "sk-live-0123456789abcd"
OTHER = "sk-live-9876543210wxyz"


class FakeUsage:
    """Injectable stand-in for ``fetch_usage``: records each key and replays the scripted outcome."""

    def __init__(self):
        self.outcome = {"usage": {"rolling": {"percent": 5}}}
        self.calls = []

    def __call__(self, key):
        self.calls.append(key)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def stored_key(signs, sign_in_id: str) -> str:
    """The key as the store holds it, read from the store itself (a Sign-in that needs its key again has no lease)."""
    with signs.database.read() as conn:
        raw = conn.execute("SELECT credentials FROM sign_ins WHERE id=?", (sign_in_id,)).fetchone()["credentials"]
    return json.loads(raw)["key"]
