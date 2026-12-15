"""Synthetic Antigravity material: a Google fake at the HTTP seam and a native CLI stand-in that never reaches Google.

Every token and identity here is made up. The OAuth client is the repository's published constant, as in production.
"""

import json
import sys
import time
from urllib.parse import urlencode

import httpx

from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET

SUBJECT = "google-sub-0001"
EMAIL = "operator@example.invalid"
REFRESH = "synthetic-refresh-0001"
NATIVE_REFRESH = "synthetic-native-refresh-0001"
ROTATED = "synthetic-rotated-0001"
ACCESS = "synthetic-access-0001"
REDIRECT = "https://antigravity.google/oauth-callback"


class Clock:
    """A controllable wall clock for lease expiry; it starts at the real time so token expiries line up with it."""

    def __init__(self, now: float | None = None) -> None:
        self.now = time.time() if now is None else now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def stored_blobs(signs, sign_in_id: str) -> dict:
    """The stored blobs, read from the store itself: a Sign-in that needs signing in again has no lease to read."""
    with signs.database.read() as conn:
        raw = conn.execute("SELECT credentials FROM sign_ins WHERE id=?", (sign_in_id,)).fetchone()["credentials"]
    return json.loads(raw)


def stored_refresh(signs, sign_in_id: str) -> str:
    return json.loads(stored_blobs(signs, sign_in_id)["credentials.json"])["refresh_token"]


def stored_version(signs, sign_in_id: str) -> int:
    with signs.database.read() as conn:
        return conn.execute("SELECT version FROM sign_ins WHERE id=?", (sign_in_id,)).fetchone()["version"]


def credentials_file(refresh: str = REFRESH, access: str = ACCESS, expires_at: float | None = None) -> dict[str, bytes]:
    """The Sign-in's one blob, exactly as the store holds it. Valid for an hour unless an expiry is given."""
    body = {
        "access_token": access, "refresh_token": refresh,
        "expires_at": time.time() + 3600 if expires_at is None else expires_at,
        "client_id": ANTIGRAVITY_CLIENT_ID, "client_secret": ANTIGRAVITY_CLIENT_SECRET,
    }
    return {"credentials.json": json.dumps(body).encode("utf-8")}


class FakeGoogle:
    """Scripted Google endpoints: the token exchange and the identity lookup. Every request is recorded."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.token_status = 200
        self.token_body: dict = {"access_token": ACCESS, "expires_in": 3600, "refresh_token": ROTATED}
        self.identity_status = 200
        self.identity_body: dict = {"sub": SUBJECT, "email": EMAIL, "verified_email": True}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(self.token_status, json=self.token_body)
        if request.url.host == "www.googleapis.com":
            return httpx.Response(self.identity_status, json=self.identity_body)
        raise AssertionError(f"Unscripted Google host: {request.url.host}")

    def token_requests(self) -> list[httpx.Request]:
        return [request for request in self.requests if request.url.host == "oauth2.googleapis.com"]


def authorization_url(state: str = "attempt-state") -> str:
    """The sign-in URL the pinned CLI prints, with the parameters the worker checks."""
    query = urlencode({
        "client_id": ANTIGRAVITY_CLIENT_ID, "redirect_uri": REDIRECT,
        "code_challenge_method": "S256", "state": state,
    })
    return f"https://accounts.google.com/o/oauth2/auth?{query}"


_CLI = '''#!{python}
import json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
root = Path(sys.argv[sys.argv.index("--app-data-dir") + 1])
print({url!r}, flush=True)
code = sys.stdin.readline().strip()
if code == "fail":
    print("diagnostic that must never be published", flush=True)
    sys.exit(1)
expiry = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
(root / "antigravity-oauth-token").write_text(json.dumps({{
    "auth_method": "consumer",
    "token": {{"access_token": {access!r}, "refresh_token": {refresh!r}, "expiry": expiry}},
}}))
'''


def write_cli(directory) -> str:
    """A synthetic ``antigravity`` binary: it prints the sign-in URL, takes one code, and saves a native token."""
    path = directory / "synthetic-antigravity"
    path.write_text(_CLI.format(python=sys.executable, url=authorization_url(), access=ACCESS, refresh=NATIVE_REFRESH))
    path.chmod(0o700)
    return str(path)
