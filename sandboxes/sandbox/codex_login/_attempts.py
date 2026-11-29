"""Attempt transitions and fenced publication, independent of profile discovery."""

import hashlib
import io
import json
from urllib.parse import urlsplit

from sandbox.codex_profiles import AUTH_FILE
from ._models import now

PENDING = {"starting", "pending"}


def save(store, record_key: str, row) -> None:
    """Atomically commits one Codex Record row so upload intents are durable before Modal I/O."""
    with store._tx() as conn:
        store._db_put_codex_record(conn, record_key, row)


def clear_attempt(attempt, status, error=None):
    attempt.status, attempt.error, attempt.finished_at = status, error, now()
    attempt.verification_url = attempt.user_code = None


def expire(store, record_key: str, row, current):
    if row.lease and row.lease_until and current >= row.lease_until:
        if row.attempt and row.attempt.status in PENDING:
            clear_attempt(row.attempt, "expired")
        row.lease = row.lease_until = None
        save(store, record_key, row)


def transition(store, action, row, record_key: str, volume, params):
    attempt = row.attempt
    if not attempt or attempt.id != params.get("attempt_id"):
        raise ValueError("Codex login attempt is no longer current")
    if action == "poll":
        return attempt.model_dump(mode="json")
    if action == "cancel":
        if attempt.status in PENDING:
            clear_attempt(attempt, "cancelled")
            row.lease = row.lease_until = None
            save(store, record_key, row)
        return attempt.model_dump(mode="json")
    if attempt.status not in PENDING or row.lease != "login:" + attempt.id:
        return False
    if action == "worker_claim":
        if attempt.worker_started:
            return False
        attempt.worker_started = True
    elif action == "device":
        url = urlsplit(params["verification_url"])
        if url.scheme != "https" or url.hostname not in {"auth.openai.com", "chatgpt.com"} or url.username or url.password:
            raise ValueError("Codex returned an unsupported sign-in URL")
        attempt.status = "pending"
        attempt.verification_url, attempt.user_code = params["verification_url"], params["user_code"]
    elif action == "fail":
        clear_attempt(attempt, "failed", "Sign-in could not complete. Check device-code login is enabled, then retry.")
        row.lease = row.lease_until = None
    elif action == "publish":
        auth = params["auth"]
        tokens = json.loads(auth).get("tokens", {})
        if not tokens.get("access_token") or not tokens.get("refresh_token"):
            raise ValueError("Codex did not save a ChatGPT sign-in")
        row.publication_kind = "login"
        row.publication_digest = hashlib.sha256(auth).hexdigest()
        row.publication_account = params.get("account")
        row.lease_until = None
        clear_attempt(attempt, "saving")
        save(store, record_key, row)  # Durable intent fences recovery after an ambiguous upload.
        try:
            upload_auth(volume, auth)
        except Exception:
            clear_attempt(attempt, "unknown", "Credential save could not be confirmed; this profile remains reserved.")
            save(store, record_key, row)
            return False
        row.account, row.last_login_at = row.publication_account, now()
        row.publication_kind = row.publication_digest = row.publication_account = row.lease = row.lease_until = None
        clear_attempt(attempt, "succeeded")
    else:
        raise ValueError("Unsupported Codex profile operation")
    save(store, record_key, row)
    return True


def upload_auth(volume, auth: bytes):
    if not isinstance(auth, bytes) or len(auth) > 100_000:
        raise ValueError("Invalid Codex credential file")
    with volume.batch_upload(force=True) as upload:
        upload.put_file(io.BytesIO(auth), AUTH_FILE, mode=0o600)
