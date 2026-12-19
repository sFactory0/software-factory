"""Codex login test data: synthetic tokens only, a controllable clock, a scripted codex CLI and worker stand-ins."""

from __future__ import annotations

import json
import sys
from pathlib import Path

SYNTHETIC_ACCESS = "synthetic-codex-access"
SYNTHETIC_REFRESH = "synthetic-codex-refresh"
DEVICE_URL = "https://auth.openai.com/codex/device"
USER_CODE = "ABCD-1234"


class Clock:
    """A controllable ``time.time`` for the login hold and expiry rules."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def auth_file(access: str = SYNTHETIC_ACCESS, refresh: str = SYNTHETIC_REFRESH) -> bytes:
    return json.dumps({"tokens": {"access_token": access, "refresh_token": refresh}}).encode()


def run_now(target, *args) -> None:
    """A worker start that runs the worker to its end before ``begin`` returns."""
    target(*args)


class Recorder:
    """A worker start that only records the call; the test decides when, and whether, the worker runs."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def __call__(self, target, *args) -> None:
        self.calls.append((target, args))

    def run(self) -> None:
        """Run every recorded worker now, as a thread would once the request had returned."""
        pending, self.calls = self.calls, []
        for target, args in pending:
            target(*args)


def stored_files(signs, sign_in_id: str, provider: str = "codex") -> dict[str, bytes]:
    """What a consumer would receive now: lease the Sign-in, read its blobs, release it."""
    lease = signs.lease(provider, consumer_kind="host_refresh", consumer_label="test probe",
                        selection=sign_in_id, ttl_seconds=60)
    try:
        return dict(lease.files)
    finally:
        lease.release()


# The worker starts this script as ``codex app-server`` with only HOME, CODEX_HOME and PATH in its environment.
# It refuses to run if the parent's API key leaked in, so every successful login also proves that boundary.
_SCRIPT_BODY = '''
import json, os, sys
from pathlib import Path

if "OPENAI_API_KEY" in os.environ or "CODEX_HOME" not in os.environ:
    sys.exit(3)
home = Path(os.environ["CODEX_HOME"])
if CONFIG["mode"] == "exit":
    sys.exit(1)
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method == "initialized":
        continue
    if method == "initialize":
        reply = {}
    elif method == "account/login/start":
        if CONFIG["mode"] == "rpc-error":
            print(json.dumps({"id": message["id"], "error": {"code": -32000, "message": "sensitive provider detail"}}), flush=True)
            continue
        tokens = {"access_token": CONFIG["access"]}
        if CONFIG["mode"] != "no-tokens":
            tokens["refresh_token"] = "synthetic-codex-refresh"
        (home / "auth.json").write_text(json.dumps({"tokens": tokens}))
        print(json.dumps({"method": "account/login/completed", "params": {"loginId": "login-1", "success": True}}), flush=True)
        reply = {"verificationUrl": CONFIG["url"], "userCode": "ABCD-1234", "loginId": "login-1"}
    elif method == "account/read":
        reply = {"account": {"type": "chatgpt", "email": CONFIG["email"]}}
    else:
        reply = {}
    print(json.dumps({"id": message["id"], "result": reply}), flush=True)
'''


def write_fake_codex(bin_dir: Path, *, mode: str = "complete", email: str = "alice@example.test",
                     access: str = SYNTHETIC_ACCESS, url: str = DEVICE_URL) -> Path:
    """Write a scripted ``codex`` executable. Modes: complete, no-tokens, rpc-error, exit."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    config = {"mode": mode, "email": email, "access": access, "url": url}
    script = bin_dir / "codex"
    script.write_text(f"#!{sys.executable}\nCONFIG = {config!r}\n" + _SCRIPT_BODY)
    script.chmod(0o755)
    return script
