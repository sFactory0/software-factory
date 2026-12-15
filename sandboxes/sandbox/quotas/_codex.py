"""Codex quota reads: isolated auth, native rate-limit RPC, and credential write-back."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
from tempfile import TemporaryDirectory
import threading
import time

from ._models import QuotaError, QuotaNumbers, Window

# The blob name in the Sign-in store, and the file the Codex CLI reads from its home directory.
AUTH_FILE = "auth.json"


def parse_numbers(payload: dict) -> QuotaNumbers:
    try:
        buckets = payload.get("rateLimitsByLimitId")
        bucket = buckets.get("codex") if buckets is not None else payload["rateLimits"]
        if not bucket or bucket.get("limitId") not in (None, "codex"):
            raise ValueError
        windows = {}
        for value in (bucket.get("primary"), bucket.get("secondary")):
            if not isinstance(value, dict):
                continue
            duration = value.get("windowDurationMins")
            if duration not in (300, 10080) or duration in windows:
                raise ValueError
            used = value["usedPercent"]
            reset = value.get("resetsAt")
            if isinstance(used, bool) or not isinstance(used, (int, float)):
                raise ValueError
            if reset is not None and (isinstance(reset, bool) or not isinstance(reset, (int, float))):
                raise ValueError
            if used != 0 and reset is None:
                raise ValueError
            windows[duration] = Window(remaining_pct=100 - used,
                                       reset_at=datetime.fromtimestamp(reset, timezone.utc) if reset is not None else None)
        return QuotaNumbers(five_hour=windows[300], weekly=windows[10080])
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        raise QuotaError("Codex did not return valid, separate five-hour and weekly quota numbers") from None


def read_rate_limits(env: dict, cwd: Path) -> dict:
    """Use app-server's supported RPC so Codex performs its own OAuth refresh."""
    try:
        process = subprocess.Popen(["codex", "app-server"], cwd=cwd, env=env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True)
    except OSError:
        raise QuotaError("Codex app-server could not start") from None
    messages = Queue()

    def collect():
        try:
            for line in process.stdout:
                try:
                    messages.put(json.loads(line))
                except ValueError:
                    continue
        finally:
            messages.put(None)

    reader = threading.Thread(target=collect, daemon=True)
    reader.start()

    def send(message):
        process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()

    def receive(request_id):
        deadline = time.monotonic() + 30
        while True:
            try:
                message = messages.get(timeout=max(0, deadline - time.monotonic()))
            except Empty:
                raise QuotaError("Codex quota RPC timed out") from None
            if message is None:
                raise QuotaError("Codex quota RPC exited before returning numbers")
            if message.get("id") == request_id:
                if "error" in message:
                    raise QuotaError("Codex quota RPC failed; check the Codex Sign-in's saved login")
                return message["result"]

    try:
        send({"id": 0, "method": "initialize", "params": {"clientInfo": {
            "name": "factory_quota_refresher", "version": "1.0.0"}}})
        receive(0)
        send({"method": "initialized"})
        send({"id": 1, "method": "account/rateLimits/read", "params": {}})
        return receive(1)
    except (BrokenPipeError, KeyError, TypeError, ValueError):
        raise QuotaError("Codex quota RPC returned an invalid response") from None
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        reader.join(timeout=2)
        process.stdin.close()
        process.stdout.close()


class CodexProfile:
    def __init__(self, home: Path):
        self.home = home
        self.env = {"HOME": str(home), "CODEX_HOME": str(home),
                    "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")}

    def fetch_numbers(self) -> QuotaNumbers:
        return parse_numbers(read_rate_limits(self.env, self.home))

    def ping(self) -> None:
        try:
            result = subprocess.run([
                "codex", "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
                "Reply hi only. Do not use tools.",
            ], cwd=self.home, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, timeout=75)
            if result.returncode:
                raise QuotaError("Codex dummy request failed; check the Codex Sign-in's saved login")
        except (OSError, subprocess.TimeoutExpired):
            raise QuotaError("Codex dummy request could not complete within its timeout") from None


    def generate(self, prompt: str, model: str, effort: str = "low") -> str:
        """One read-only, tool-free completion with this home's Sign-in, for the Writing Model."""
        try:
            result = subprocess.run([
                "codex", "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
                "-m", model, "-c", f'model_reasoning_effort="{effort}"', "-",
            ], cwd=self.home, env=self.env, input=prompt, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            raise QuotaError("Codex request could not complete within its timeout") from None
        if result.returncode or not (result.stdout or "").strip():
            raise QuotaError("Codex request failed; check the Codex Sign-in's saved login")
        return result.stdout


@contextmanager
def open_lease(lease, read_back):
    """Yield a CodexProfile whose home holds only the leased auth file. What the check leaves there is read back."""
    with TemporaryDirectory(prefix="quota-codex-") as directory:
        home = Path(directory)
        auth = home / AUTH_FILE
        auth.write_bytes(lease.files[AUTH_FILE])
        auth.chmod(0o600)
        try:
            yield CodexProfile(home)
        finally:
            read_back.capture(lambda: {AUTH_FILE: auth.read_bytes()})
