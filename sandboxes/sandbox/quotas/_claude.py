"""Claude Profile B OAuth quota polling and isolated credential write-back."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

import httpx
import modal

from sandbox.claude_profiles import AUTH_FILE, CONFIG_FILE, REFRESHER_LABEL
from sandbox.claude_login._oauth import refresh_credentials
from ._models import QuotaError, QuotaNumbers, Window

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
ANTHROPIC_BETA = "oauth-2025-04-20"
PING_MODEL = "haiku"
REFRESH_SKEW_MS = 5 * 60 * 1000
SIGNED_OUT = "Claude B is not signed in. Use Claude Profiles -> B -> Login."


def parse_numbers(payload: dict) -> QuotaNumbers:
    try:
        if not isinstance(payload, dict):
            raise ValueError

        def window(key):
            item = payload[key]
            if not isinstance(item, dict):
                raise ValueError
            used = item["utilization"]
            if isinstance(used, bool) or not isinstance(used, (int, float)) or not math.isfinite(used) or not 0 <= used <= 100:
                raise ValueError
            reset = item.get("resets_at")
            if reset is None:
                reset_at = None
            elif isinstance(reset, bool):
                raise ValueError
            elif isinstance(reset, (int, float)):
                if not math.isfinite(reset):
                    raise ValueError
                reset_at = datetime.fromtimestamp(reset, timezone.utc)
            elif isinstance(reset, str):
                reset_at = datetime.fromisoformat(reset.replace("Z", "+00:00"))
                if reset_at.tzinfo is None:
                    raise ValueError
            else:
                raise ValueError
            return Window(remaining_pct=round(100.0 - float(used), 2), reset_at=reset_at)

        return QuotaNumbers(five_hour=window("five_hour"), weekly=window("seven_day"))
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        raise QuotaError("Claude did not return valid, separate five-hour and weekly quota numbers") from None


def _ping_env(home: Path) -> dict:
    allowed = ("PATH", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS")
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    env.update(HOME=str(home), CLAUDE_CONFIG_DIR=str(home))
    return env


class ClaudeQuotaProfile:
    def __init__(self, creds_bytes: bytes, config_bytes: bytes | None = None):
        self.initial_creds = creds_bytes
        self.creds_bytes = creds_bytes
        self.config_bytes = config_bytes
        self.latest_creds: bytes | None = None
        self.ping_model = PING_MODEL
        self.quota_data: QuotaNumbers | None = None

    def _access_token(self) -> str:
        try:
            oauth = json.loads(self.creds_bytes).get("claudeAiOauth")
            token = oauth.get("accessToken") if isinstance(oauth, dict) else None
            if not isinstance(token, str) or not token:
                raise ValueError
            return token
        except (ValueError, TypeError, AttributeError):
            raise QuotaError(SIGNED_OUT) from None

    def _refresh(self) -> str:
        try:
            self.creds_bytes = refresh_credentials(self.creds_bytes)
            self.latest_creds = self.creds_bytes
            return self._access_token()
        except Exception:
            raise QuotaError("Claude OAuth credential refresh failed") from None

    def fetch_numbers(self) -> QuotaNumbers:
        token = self._access_token()
        try:
            oauth = json.loads(self.creds_bytes).get("claudeAiOauth", {})
            expiry = oauth.get("expiresAt")
            if isinstance(expiry, bool) or not isinstance(expiry, (int, float)) or expiry <= time.time() * 1000 + REFRESH_SKEW_MS:
                token = self._refresh()
        except (ValueError, TypeError, AttributeError):
            token = self._refresh()

        def request(access):
            return httpx.get(USAGE_URL, headers={"Authorization": f"Bearer {access}", "anthropic-beta": ANTHROPIC_BETA}, timeout=20)

        try:
            response = request(token)
            if response.status_code == 401:
                try:
                    response = request(self._refresh())
                except QuotaError:
                    raise QuotaError(SIGNED_OUT) from None
            if response.status_code == 429:
                raise QuotaError("Claude quota service is rate limited")
            if response.status_code in (401, 403):
                raise QuotaError(SIGNED_OUT)
            if not response.is_success:
                raise QuotaError("Claude quota service request failed")
            data = response.json()
            self.quota_data = parse_numbers(data)
            return self.quota_data
        except QuotaError:
            raise
        except Exception:
            raise QuotaError("Claude quota service request failed") from None

    def _invoke(self, args: list[str], *, timeout: int, text: str | None = None, failure: str):
        """Run the Claude CLI in an isolated profile home and retain any rotated credentials."""
        if not shutil.which("claude"):
            raise QuotaError("Claude CLI is not installed in the Quota Refresher image")
        with tempfile.TemporaryDirectory(prefix="claude-quota-") as directory:
            home = Path(directory)
            auth = home / ".credentials.json"
            baseline = self.latest_creds or self.creds_bytes
            auth.write_bytes(baseline)
            auth.chmod(0o600)
            if self.config_bytes is not None:
                config = home / ".claude.json"
                config.write_bytes(self.config_bytes)
                config.chmod(0o600)
            options = {"input": text} if text is not None else {"stdin": subprocess.DEVNULL}
            try:
                result = subprocess.run(args, env=_ping_env(home), capture_output=True, text=True,
                                        timeout=timeout, check=False, **options)
            except (OSError, subprocess.TimeoutExpired):
                raise QuotaError(f"{failure} could not complete") from None
            finally:
                if auth.exists():
                    updated = auth.read_bytes()
                    if updated != baseline:
                        self.latest_creds = updated
            return result

    def ping(self) -> None:
        result = self._invoke(["claude", "-p", "ping", "--model", self.ping_model,
                               "--no-session-persistence", "--tools", ""], timeout=60, failure="Claude dummy request")
        if result.returncode:
            raise QuotaError("Claude dummy request failed; check profile B's saved login")

    def generate(self, prompt: str, model: str, effort: str = "low") -> str:
        """One tool-less completion on profile B for the Writing Model."""
        result = self._invoke(["claude", "-p", "--model", model, "--effort", effort,
                               "--no-session-persistence", "--tools", ""],
                              timeout=120, text=prompt, failure="Claude request")
        if result.returncode or not (result.stdout or "").strip():
            raise QuotaError("Claude request failed; check profile B's saved login")
        return result.stdout


@contextmanager
def open_profile(store):
    try:
        claim = store.claude_profile_operation("quota_claim", {}, label=REFRESHER_LABEL)
    except ValueError as exc:
        raise QuotaError(str(exc)) from None
    token = claim["token"]
    profile = None
    body_error = False
    try:
        from sandbox.profiles import get_client_for_profile
        client = get_client_for_profile(claim["profile"]) if claim["profile"] else None
        volume = modal.Volume.from_name(f"{claim['prefix']}-b", version=2, client=client, environment_name=claim["environment"])
        volume.hydrate()
        if volume.object_id != claim["volume_id"]:
            raise QuotaError("Claude B reservation targets a different Modal workspace")
        from sandbox import claude_profiles
        state, _ = claude_profiles._owner_state(volume, client, environment=claim["environment"])
        if state != "available":
            raise QuotaError("Claude B still has an active or unknown sandbox owner; release it before refreshing")
        creds = b"".join(volume.read_file(AUTH_FILE))
        try:
            config = b"".join(volume.read_file(CONFIG_FILE))
        except (FileNotFoundError, modal.exception.NotFoundError):
            config = None
        profile = ClaudeQuotaProfile(creds, config)
        yield profile
    except (FileNotFoundError, modal.exception.NotFoundError):
        body_error = True
        raise QuotaError(SIGNED_OUT) from None
    except BaseException:
        body_error = True
        raise
    finally:
        publish_error = None
        if profile and profile.latest_creds is not None and profile.latest_creds != profile.initial_creds:
            try:
                store.claude_profile_operation("quota_publish", {}, label=REFRESHER_LABEL, token=token, credentials=profile.latest_creds)
            except ValueError:
                publish_error = QuotaError("Claude B refreshed credentials could not be saved")
        try:
            store.claude_profile_operation("quota_release", {}, label=REFRESHER_LABEL, token=token)
        except ValueError:
            pass
        if publish_error and not body_error:
            raise publish_error
