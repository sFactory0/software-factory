"""In-memory Modal sandbox and Sign-in harness for the Modal Sign-in tests (ADR 0214)."""

from __future__ import annotations

import base64
import json
from typing import Any

from sandbox.apps._store import FactoryStateStore
from sandbox.modal_signins._providers import FILE_SCRIPT
from sandbox.sign_ins import SignIns


class Clock:
    def __init__(self, now: float = 2_000_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def synthetic_files(provider: str, identity: str = "user@example.test") -> dict[str, bytes]:
    if provider == "codex":
        auth = {"tokens": {"access_token": "synthetic-access", "refresh_token": "synthetic-refresh",
                           "id_token": identity}}
        return {"auth.json": json.dumps(auth).encode()}
    if provider == "claude":
        return {
            ".credentials.json": json.dumps({"claudeAiOauth": {"accessToken": "synthetic-claude"}}).encode(),
            ".claude.json": json.dumps({"oauthAccount": {"emailAddress": identity}}).encode(),
        }
    if provider == "antigravity":
        return {"credentials.json": json.dumps({
            "access_token": "", "refresh_token": "synthetic-antigravity", "expires_at": 0,
            "client_id": "synthetic-client", "client_secret": "synthetic-secret",
        }).encode()}
    return {"key": b"synthetic-opencode-key-0001"}


class FakeSandbox:
    """A Modal sandbox double for the in-sandbox staging and save-back helpers."""

    def __init__(self, object_id: str = "sb-test") -> None:
        self.object_id = object_id
        self.files: dict[str, tuple[bytes, int]] = {}
        self.terminate_calls: list[bool] = []
        self.poll_code: Any = None
        self.unconfirmed = False
        self.read_errors: set[str] = set()

    def poll(self):
        if isinstance(self.poll_code, BaseException):
            raise self.poll_code
        return self.poll_code

    def terminate(self, *, wait: bool = False):
        self.terminate_calls.append(wait)
        if self.unconfirmed:
            return None
        if isinstance(self.poll_code, BaseException):
            return None
        self.poll_code = 0
        return 0

    def exec(self, *args, **kwargs):
        sandbox = self
        is_helper = len(args) > 4 and args[2] == FILE_SCRIPT

        class Stream:
            def __init__(self):
                self.data = ""

            def write(self, value):
                self.data += value

            def write_eof(self):
                pass

            def drain(self):
                pass

            def read(self):
                return self.data

        class Process:
            def __init__(self):
                self.stdin = Stream()
                self.stdout = Stream()
                self.stderr = Stream()
                self.returncode = 0

            def wait(self):
                return self.returncode

        process = Process()
        if not is_helper:
            return process
        action, path = args[3], args[4]
        if action == "write":
            class WriteProcess(Process):
                def wait(inner):
                    sandbox.files[path] = (base64.b64decode(inner.stdin.data.strip()), int(args[5]))
                    return 0
            process = WriteProcess()
        elif action == "read":
            if path in sandbox.read_errors or path not in sandbox.files:
                process.returncode = 1
                process.stderr.data = "not found"
            else:
                process.stdout.data = base64.b64encode(sandbox.files[path][0]).decode("ascii")
        return process


class Harness:
    def __init__(self, tmp_path) -> None:
        self.clock = Clock()
        self.store = FactoryStateStore(tmp_path)
        self.signs = SignIns(self.store.database, clock=self.clock)

    def sign_in(self, provider: str = "codex", identity: str | None = "user@example.test",
                name: str = "Work") -> str:
        account = self.signs.create_account(provider, name)
        sign_in_id = account["sign_ins"][0]["id"]
        if provider in ("codex", "claude"):
            attempt = self.signs.begin_login(sign_in_id)
            self.signs.publish_login(sign_in_id, attempt["id"], synthetic_files(provider, identity or "user@example.test"),
                                     identity, identity)
        else:
            self.signs.set_credentials(sign_in_id, synthetic_files(provider), identity=identity)
        return sign_in_id

    def account_of(self, sign_in_id: str) -> str:
        return self.signs.sign_in(sign_in_id)["account_id"]

    def lease(self, provider: str, sign_in_id: str | None = None, *, label: str = "sandbox-1",
              ref: str = "sandbox-1", ttl_seconds: float = 3600):
        return self.signs.lease(
            provider, consumer_kind="modal_sandbox", consumer_label=label, selection=sign_in_id,
            ttl_seconds=ttl_seconds, external_ref=ref,
        )

    def lease_rows(self) -> int:
        with self.signs.database.read() as conn:
            return conn.execute("SELECT COUNT(*) FROM sign_in_leases").fetchone()[0]

    def assert_no_working_copy_table(self) -> None:
        with self.signs.database.read() as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "sign_in_working_copies" not in tables
