"""Claude login test data: synthetic tokens only, a controllable clock, a scripted token endpoint and claude CLI."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

ACCESS = "synthetic-claude-access"
REFRESH = "synthetic-claude-refresh"
EMAIL = "alice@example.test"
# A token reply names the account by UUID only. Its email is never an identity source; the profile is.
TOKEN_REPLY = {
    "access_token": ACCESS,
    "refresh_token": REFRESH,
    "expires_in": 28800,
    "account": {"uuid": "account-1"},
    "subscription_type": "max",
    "rate_limit_tier": "default_claude_max_5x",
}
NOT_JSON = object()


def profile_reply(email: str = EMAIL) -> dict:
    """What the profile endpoint answers for an account whose email is ``email``."""
    return {
        "account": {"uuid": "account-1", "email": email, "display_name": "Alice"},
        "organization": {"uuid": "organization-1"},
    }


class Clock:
    """A controllable ``time.time`` for the login hold and expiry rules."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TokenEndpoint:
    """A scripted Anthropic token endpoint: it records each request and answers with ``reply`` or a refusal."""

    def __init__(self) -> None:
        self.reply = dict(TOKEN_REPLY)
        self.accepts = True
        self.requests: list[dict] = []

    def post(self, url, json=None, timeout=None):
        self.requests.append({"url": url, "body": json})
        if not self.accepts:
            return SimpleNamespace(is_success=False, json=lambda: {"error": "rejected"})
        reply = dict(self.reply)
        return SimpleNamespace(is_success=True, json=lambda: reply)


class ProfileEndpoint:
    """A scripted profile endpoint: it records each request and answers ``reply`` at ``status``, or fails."""

    def __init__(self) -> None:
        self.reply: object = profile_reply()
        self.status = 200
        self.transport_error: Exception | None = None
        self.requests: list[dict] = []

    def get(self, url, headers=None, timeout=None):
        self.requests.append({"url": url, "headers": headers})
        if self.transport_error is not None:
            raise self.transport_error
        reply = self.reply

        def body():
            if reply is NOT_JSON:
                raise ValueError("Expecting value")
            return reply

        return SimpleNamespace(is_success=200 <= self.status < 300, status_code=self.status, json=body)


def claude_blobs(access: str = "previous-access", refresh: str = "previous-refresh") -> dict[str, bytes]:
    """Stored Claude credentials for a Sign-in that signed in before."""
    credentials = {"claudeAiOauth": {"accessToken": access, "refreshToken": refresh}}
    return {".credentials.json": json.dumps(credentials).encode(), ".claude.json": b'{"oauthAccount": {}}'}


def stored_files(signs, sign_in_id: str) -> dict[str, bytes]:
    """What a consumer would receive now: lease the Sign-in, read its blobs, release it."""
    lease = signs.lease("claude", consumer_kind="host_refresh", consumer_label="test probe",
                        selection=sign_in_id, ttl_seconds=60)
    try:
        return dict(lease.files)
    finally:
        lease.release()


# The exchange runs ``claude auth status`` with only PATH, HOME and CLAUDE_CONFIG_DIR, and reads the candidate
# credentials from that directory, so the script checks the same thing the real verification checks.
_CLAUDE_BODY = '''
import json, os, sys
from pathlib import Path

if sys.argv[1:] != ["auth", "status"]:
    sys.exit(2)
credentials = json.loads((Path(os.environ["CLAUDE_CONFIG_DIR"]) / ".credentials.json").read_text())
accepted = VERIFIES and credentials["claudeAiOauth"]["accessToken"] == ACCESS
print(json.dumps({"loggedIn": accepted}))
sys.exit(0 if accepted else 1)
'''


def write_fake_claude(bin_dir: Path, *, verifies: bool = True) -> Path:
    """Write a scripted ``claude`` executable whose status check accepts or refuses the credentials."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / "claude"
    script.write_text(f"#!{sys.executable}\nVERIFIES = {verifies!r}\nACCESS = {ACCESS!r}\n" + _CLAUDE_BODY)
    script.chmod(0o755)
    return script
