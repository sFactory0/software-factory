"""Antigravity's numeric quota API and an isolated native Hydrogen Low ping."""

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time

import httpx
from pydantic import ValidationError

from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET
from sandbox.antigravity import _host as antigravity_host
from sandbox.antigravity import _models as antigravity_models
from sandbox.antigravity import _oauth as antigravity_oauth

from ._models import QuotaError, QuotaNumbers, Window, utc_now

MODEL = "gemini-4-hydrogen-low"
QUOTA_ORIGINS = ("https://daily-cloudcode-pa.googleapis.com", "https://cloudcode-pa.googleapis.com")
# The blob name in the Sign-in store: JSON with access_token, refresh_token, expires_at (epoch seconds), client_id, client_secret.
CREDENTIALS_FILE = antigravity_models.BLOB
TOKEN_URL = antigravity_oauth.TOKEN_URL
REFRESH_SKEW_SECONDS = antigravity_host.REFRESH_MARGIN_SECONDS


def _window(bucket: dict) -> Window:
    fraction = bucket.get("remainingFraction")
    if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
        raise ValueError
    window = Window(remaining_pct=fraction * 100, reset_at=bucket.get("resetTime"))
    if window.remaining_pct < 100 and window.reset_at is None:
        raise ValueError
    return window


def parse_numbers(summary: dict) -> QuotaNumbers:
    """Never substitute a weekly bucket or model-catalog estimate for five-hour data."""
    try:
        groups = [g for g in summary["groups"] if "gemini" in g["displayName"].lower()]
        if len(groups) != 1:
            raise ValueError
        buckets = groups[0]["buckets"]
        five = [b for b in buckets if b.get("bucketId") == "gemini-5h" or b.get("window") == "5h"]
        week = [b for b in buckets if b.get("bucketId") == "gemini-weekly" or b.get("window") == "weekly"]
        if len(five) != 1 or len(week) != 1 or five[0] is week[0]:
            raise ValueError
        return QuotaNumbers(five_hour=_window(five[0]), weekly=_window(week[0]))
    except (KeyError, TypeError, AttributeError, ValueError, ValidationError):
        raise QuotaError("Antigravity did not return valid, separate Gemini five-hour and weekly quota numbers") from None


class AntigravityProfile:
    def __init__(self, refresh_token):
        self.source = refresh_token if hasattr(refresh_token, "access_token") else None
        self.refresh_token = refresh_token if isinstance(refresh_token, str) else None
        self.token = None

    def _access_token(self):
        if self.source:
            try:
                self.token = self.source.access_token()
                return
            except (ValueError, KeyError) as exc:
                raise QuotaError(str(exc)) from None
        credentials = antigravity_models.Credentials(
            refresh_token=self.refresh_token, client_id=ANTIGRAVITY_CLIENT_ID,
            client_secret=ANTIGRAVITY_CLIENT_SECRET)
        try:
            self.token = antigravity_oauth.refresh(credentials).access_token
        except (ValueError, KeyError, TypeError):
            raise QuotaError("Antigravity OAuth token refresh failed") from None

    def fetch_numbers(self) -> QuotaNumbers:
        self._access_token()
        with httpx.Client(timeout=15) as client:
            for origin in QUOTA_ORIGINS:
                try:
                    response = client.post(f"{origin}/v1internal:retrieveUserQuotaSummary", json={}, headers={
                        "Authorization": f"Bearer {self.token}",
                        "User-Agent": "antigravity/hub/2.9.1 linux/amd64",
                    })
                    response.raise_for_status()
                    return parse_numbers(response.json())
                except (httpx.HTTPError, ValueError, QuotaError):
                    continue
        raise QuotaError("Antigravity quota fetch failed: five-hour and weekly numbers are unavailable")

    def ping(self) -> None:
        # Native CLI resolves Hydrogen Low correctly; no guessed internal model IDs.
        self._run_cli("Reply hi only. Do not use tools.", "Antigravity Hydrogen Low dummy request failed")

    def generate(self, prompt: str, model: str = MODEL, effort: str = "low") -> str:
        """One tool-less completion for the Writing Model."""
        if self.token is None:
            self._access_token()
        return self._run_cli(prompt, "Antigravity Writing Model request failed", model=model, effort=effort)

    def _run_cli(self, prompt: str, failure: str, *, model: str = MODEL, effort: str = "low") -> str:
        try:
            with self.source.runtime() if self.source else nullcontext((None, None)) as (credentials, save):
                return self._run_with_credentials(prompt, failure, credentials, save, model=model, effort=effort)
        except (ValueError, KeyError):
            raise QuotaError("Antigravity credentials changed or need a new sign-in. Open Settings → Providers.") from None

    def _run_with_credentials(self, prompt, failure, credentials, save, *, model: str = MODEL, effort: str = "low"):
        with TemporaryDirectory(prefix="quota-antigravity-") as directory:
            home = Path(directory)
            auth_dir = home / ".gemini" / "antigravity-cli"
            auth_dir.mkdir(parents=True, mode=0o700)
            auth = auth_dir / "antigravity-oauth-token"
            auth.write_text(json.dumps({"auth_method": "consumer", "token": {
                "access_token": credentials.access_token if credentials else self.token,
                "refresh_token": credentials.refresh_token if credentials else self.refresh_token,
                "token_type": "Bearer", "expiry": (utc_now() + timedelta(minutes=5)).isoformat(),
            }}))
            auth.chmod(0o600)
            try:
                result = subprocess.run([
                    "antigravity", "--model", model, "--effort", effort, "--mode", "plan",
                    "--disable-slash-commands", "--print-timeout", "60s", "--print", prompt,
                ], cwd=home, env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                                 "HOME": str(home), "AGY_CLI_DISABLE_AUTO_UPDATE": "1"},
                    stdin=subprocess.DEVNULL, capture_output=True, timeout=75, check=False)
                if result.returncode:
                    raise QuotaError(failure)
                return result.stdout.decode("utf-8", "replace")
            except (OSError, subprocess.TimeoutExpired):
                raise QuotaError("Antigravity request could not complete within its timeout") from None
            finally:
                if save:
                    try:
                        save(json.loads(auth.read_text()))
                    except (OSError, ValueError, KeyError, TypeError):
                        raise QuotaError("Antigravity runtime credentials could not be saved safely. Retry or sign in again.") from None


@dataclass(frozen=True)
class CliTokens:
    """The tokens the Antigravity CLI's token file carries."""

    access_token: str
    refresh_token: str


class LeasedCredentials:
    """Antigravity tokens from one leased Sign-in: read from its blob, refreshed in memory, and read back by the caller.

    It offers the two methods AntigravityProfile uses on a credential source, ``access_token()`` and ``runtime()``.
    Refresh is the OAuth refresh-token grant. A token file this object cannot read back raises from
    ``current_blobs()``, so the caller holds the Sign-in instead of releasing a copy that may be stale.
    """

    def __init__(self, blob: bytes) -> None:
        try:
            self._credentials = antigravity_models.credentials_of({CREDENTIALS_FILE: blob})
        except ValueError:
            raise QuotaError("Antigravity credentials are unreadable. Sign in again in Settings → Providers.") from None
        self._original = bytes(blob)
        self._changed = False
        self._unreadable = False

    def access_token(self) -> str:
        credentials = self._credentials
        if credentials.access_token and credentials.expires_at > time.time() + REFRESH_SKEW_SECONDS:
            return credentials.access_token
        self._credentials = antigravity_oauth.refresh(credentials)
        self._changed = True
        return self._credentials.access_token

    @contextmanager
    def runtime(self):
        """The tokens for the CLI's token file, and the callback that records the file the CLI leaves behind."""
        token = self.access_token()
        yield (CliTokens(access_token=token, refresh_token=self._credentials.refresh_token),
               self._record_cli_token)

    def _record_cli_token(self, payload: dict) -> None:
        try:
            token = payload["token"]
            access, refresh = token["access_token"], token["refresh_token"]
            if not (isinstance(access, str) and access and isinstance(refresh, str) and refresh):
                raise ValueError
            if (access, refresh) == (self._credentials.access_token, self._credentials.refresh_token):
                return  # Unchanged tokens: the file's expiry is the one this object wrote, so nothing rotated.
            expires_at = datetime.fromisoformat(token["expiry"].replace("Z", "+00:00")).timestamp()
        except (KeyError, TypeError, ValueError, AttributeError):
            self._unreadable = True
            raise ValueError("Antigravity CLI token file was unreadable") from None
        self._credentials = self._credentials.model_copy(
            update={"access_token": access, "refresh_token": refresh, "expires_at": expires_at})
        self._changed = True

    def current_blobs(self) -> dict[str, bytes]:
        """The blob as it stands: its original bytes when nothing rotated, a fresh encoding when something did."""
        if self._unreadable:
            raise QuotaError("Antigravity credentials could not be read back after the check")
        if not self._changed:
            return {CREDENTIALS_FILE: self._original}
        return antigravity_models.blob_of(self._credentials)


@contextmanager
def open_lease(lease, read_back):
    """Yield an AntigravityProfile over the leased tokens. The tokens the check leaves behind are read back."""
    credentials = LeasedCredentials(lease.files[CREDENTIALS_FILE])
    try:
        yield AntigravityProfile(credentials)
    finally:
        read_back.capture(credentials.current_blobs)
