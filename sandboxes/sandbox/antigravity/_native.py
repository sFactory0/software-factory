"""Isolated native CLI login processes; submitted codes never enter persistent state.

``AntigravityFlow.begin`` opens a one-slot code queue for each attempt and starts ``run_login`` in the background.
The worker reports only public fields and the final credential, through the Sign-in store.
"""

from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
import json
import os
import queue
import re
import shutil
import subprocess
import threading

from . import _oauth
from ._models import Credentials, blob_of, now

# Attempt states that still hold a login; the store's own ACTIVE set.
ACTIVE = ("starting", "pending", "saving")
_handles: dict[str, queue.Queue] = {}
_lock = threading.Lock()


def cli_path() -> str:
    binary = shutil.which("antigravity")
    if not binary:
        raise ValueError("The pinned Antigravity CLI is not installed on the Factory Host.")
    return binary


def submitted_code(value: str, authorization_url: str) -> str:
    value = value.strip()
    if not value or len(value) > 8192 or any(c in value for c in "\r\n\x00"):
        raise ValueError("Paste the authorization code or the final Antigravity callback URL.")
    if "://" in value:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or parsed.netloc != "antigravity.google" or parsed.path != "/oauth-callback":
            raise ValueError("Use the final Antigravity Google sign-in callback URL.")
        query = parse_qs(parsed.query)
        expected = parse_qs(urlsplit(authorization_url).query).get("state")
        if expected and query.get("state") != expected:
            raise ValueError("The callback belongs to another login attempt.")
        values = query.get("code", [])
        if len(values) != 1:
            raise ValueError("The callback does not contain one authorization code.")
        value = values[0]
    if not value or len(value) > 4096 or any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError("The authorization code is invalid.")
    return value


def register(attempt_id: str) -> None:
    """Open the code slot before the worker starts, so a code can never arrive before its slot exists."""
    with _lock:
        _handles[attempt_id] = queue.Queue(maxsize=1)


def unregister(attempt_id: str) -> None:
    with _lock:
        _handles.pop(attempt_id, None)


def is_live(attempt_id: str) -> bool:
    """Whether this process still has a worker for the attempt. After a restart none does."""
    with _lock:
        return attempt_id in _handles


def submit(attempt_id: str, code: str) -> None:
    with _lock:
        handle = _handles.get(attempt_id)
    if handle is None:
        raise ValueError("The login worker was interrupted. Start a new login attempt.")
    try:
        handle.put_nowait(code)
    except queue.Full:
        raise ValueError("This login attempt is already completing.") from None


def _read_output(stream, lines):
    try:
        for line in iter(lambda: stream.readline(16384), ""):
            # Discard diagnostics; retain only bounded protocol lines in memory.
            try:
                lines.put(line, timeout=1)
            except queue.Full:
                break
    finally:
        stream.close()


def _authorization_url(line, client_id):
    match = re.search(r"https://accounts\.google\.com/[^\s]+", line)
    if not match:
        return None
    url = match.group(0)
    query = parse_qs(urlsplit(url).query)
    if query.get("client_id") != [client_id]:
        raise ValueError("Configured Antigravity OAuth client ID does not match the pinned CLI.")
    if query.get("code_challenge_method") != ["S256"] or query.get("redirect_uri") != ["https://antigravity.google/oauth-callback"]:
        raise ValueError("The pinned Antigravity login protocol has changed.")
    return url


def _saved_credentials(directory, client_id, secret) -> Credentials:
    path = Path(directory) / "antigravity-oauth-token"
    try:
        raw = json.loads(path.read_text())
        token = raw["token"]
        if raw.get("auth_method") != "consumer":
            raise ValueError
        expiry = datetime.fromisoformat(token["expiry"].replace("Z", "+00:00")).timestamp()
        if not token.get("refresh_token") or not token.get("access_token"):
            raise ValueError
        return Credentials(
            access_token=token["access_token"], refresh_token=token["refresh_token"],
            expires_at=expiry, client_id=client_id, client_secret=secret,
        )
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("The native login did not save compatible Antigravity credentials.") from None


def _stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
    if process.stdin and not process.stdin.closed:
        process.stdin.close()


def _still_live(signs, sign_in_id: str, attempt_id: str) -> bool:
    attempt = signs.login_attempt(sign_in_id)
    return attempt is not None and attempt.get("id") == attempt_id and attempt.get("status") in ACTIVE


def _code_slot(attempt_id: str) -> queue.Queue:
    with _lock:
        return _handles.setdefault(attempt_id, queue.Queue(maxsize=1))


def run_login(signs, sign_in_id: str, attempt_id: str, binary: str, client_id: str, secret: str) -> None:
    """The worker: one native login process per attempt. It reports the URL, takes one code, and publishes or fails."""
    handle = _code_slot(attempt_id)
    process = None
    reader = None
    try:
        with ExitStack() as cleanup:
            directory = cleanup.enter_context(TemporaryDirectory(prefix="factory-antigravity-login-"))
            environment = {
                "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"), "HOME": directory,
                "AGY_CLI_DISABLE_AUTO_UPDATE": "1",
                "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/factory-login",
                "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/nonexistent/factory-login",
            }
            process = subprocess.Popen([
                binary, "acp", "--login", "--gemini-dir", directory, "--app-data-dir", directory,
                "--disable-telemetry",
            ], cwd=directory, env=environment, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            # Terminate before the credential directory is deleted, including on cancellation.
            cleanup.callback(_stop, process)
            lines = queue.Queue(maxsize=64)
            reader = threading.Thread(target=_read_output, args=(process.stdout, lines), daemon=True)
            reader.start()
            started, url, sent = now(), None, False
            while _still_live(signs, sign_in_id, attempt_id):
                try:
                    line = lines.get(timeout=0.1)
                    if url is None:
                        url = _authorization_url(line, client_id)
                        if url:
                            signs.update_login(sign_in_id, attempt_id, status="pending",
                                               detail="Waiting for the Google sign-in code", authorization_url=url)
                except queue.Empty:
                    pass
                if url is None and now() - started > 30:
                    raise ValueError("Antigravity did not provide a sign-in URL. Start a new attempt.")
                if not sent:
                    try:
                        code = handle.get_nowait()
                    except queue.Empty:
                        code = None
                    if code is not None:
                        process.stdin.write(code + "\n")
                        process.stdin.flush()
                        process.stdin.close()
                        sent = True
                if process.poll() is not None:
                    if process.returncode != 0 or not sent:
                        raise ValueError("Google sign-in could not complete. Start a new attempt.")
                    credentials = _oauth.refresh(_saved_credentials(directory, client_id, secret))
                    subject, email = _oauth.identity(credentials.access_token)
                    signs.publish_login(sign_in_id, attempt_id, blob_of(credentials),
                                        identity=subject, identity_label=email)
                    return
    except (ValueError, RuntimeError) as exc:
        # Both classes carry fixed, secret-free text: a login error or a store refusal such as a duplicate account.
        signs.fail_login(sign_in_id, attempt_id, str(exc))
    except Exception:
        signs.fail_login(sign_in_id, attempt_id, "Antigravity sign-in could not complete. Start a new attempt.")
    finally:
        if reader:
            reader.join(timeout=1)
        unregister(attempt_id)
