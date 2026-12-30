"""Start T3 Code in a Docker Cloud sandbox and mint its Pairing URL (ADR 0210).

``DockerClient.exec`` has a 30-second HTTP timeout, so readiness is polled with
short ``test -f`` calls from Python and every pairing attempt is its own exec.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any, Mapping

from sandbox.core import LaunchRequest
from sandbox.openshell._errors import OpenShellError
from sandbox.openshell._launch_store import redact
from sandbox.openshell._output import pairing_url as _pairing_from_payload

from ._errors import DockerCancelled, DockerError, DockerNotFound

T3_PORT = 3775
READY_TIMEOUT_SECONDS = 900
READY_POLL_SECONDS = 2.0
PAIR_TIMEOUT_SECONDS = 120
PAIR_POLL_SECONDS = 2.0
PAIR_LABEL = "Docker Cloud Sandbox"
STARTUP_SCRIPT = "/sandbox/.startup/openshell-startup.sh"
STARTUP_LOG = "/sandbox/.factory-startup.log"
STARTUP_BOOT_LOG = "/sandbox/.factory-startup.boot.log"
READY_MARKER = "/sandbox/.factory-ready"
PUBLIC_URL_FILE = "/sandbox/.t3/public_url"
RUNTIME_FILE = "/sandbox/.t3/userdata/server-runtime.json"
STARTUP_COMMAND = f"nohup {STARTUP_SCRIPT} >{STARTUP_BOOT_LOG} 2>&1 &"
_PATH = "/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin"


def _check(control) -> None:
    if control is not None and control.cancelled.is_set():
        raise DockerCancelled


def startup_environment(
    context,
    req: LaunchRequest,
    repository: str | None,
    t3_url: str,
    *,
    access_env: dict[str, str],
    provider_env: dict[str, str],
    admin_env: dict[str, str] | None = None,
    launch_api_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """The environment the shared startup script reads as this sandbox's identity."""
    env = context.environment()
    env.update({
        "HOME": "/sandbox",
        "T3_PORT": str(T3_PORT),
        "T3_PUBLIC_URL": t3_url,
        "WORKSTATION_CONTEXT_B64": base64.b64encode(
            json.dumps(context.document(), separators=(",", ":")).encode("utf-8")
        ).decode("ascii"),
        "WORKSTATION_CONTEXT_MARKDOWN_B64": base64.b64encode(context.markdown().encode("utf-8")).decode("ascii"),
    })
    if access_env:
        env.update(access_env)
    if admin_env:
        env.update(admin_env)
    if launch_api_env:
        env.update(launch_api_env)
    if provider_env:
        env.update(provider_env)
    if repository:
        env["GH_REPO"] = repository
        env["GITHUB_BRANCH"] = req.github_branch or "main"
        if req.full_clone:
            env["FULL_CLONE"] = "1"
    return {key: value for key, value in env.items() if value}


def start(client, sandbox: str, env: Mapping[str, str]) -> None:
    """Launch the shared startup script in the background; readiness is polled separately."""
    client.exec(sandbox, ["/bin/sh", "-lc", STARTUP_COMMAND], env=dict(env), working_dir="/sandbox")


def wait_ready(client, sandbox: str, recorder, control) -> None:
    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    while True:
        _check(control)
        result = client.exec(sandbox, ["/bin/sh", "-lc", f"test -f {READY_MARKER}"])
        if result.exit_code == 0:
            return
        if time.monotonic() >= deadline:
            detail = startup_tail(client, sandbox, recorder)
            raise DockerError(
                "The sandbox started, but T3 Code did not become ready inside it. "
                + (f"Startup log:\n{detail}" if detail else "The startup log is empty.")
            )
        time.sleep(READY_POLL_SECONDS)


def startup_tail(client, sandbox: str, recorder=None) -> str:
    """Read the startup and serve logs; a missing log must not hide the launch error."""
    try:
        result = client.exec(sandbox, ["/bin/sh", "-lc", f"tail -n 60 {STARTUP_LOG} /sandbox/.t3/serve.log 2>/dev/null"])
    except Exception:  # noqa: BLE001 - a missing log must not hide the launch error
        return ""
    text = redact(result.output).strip()
    if recorder is not None and text:
        for line in text.splitlines():
            recorder.log(line)
    return text


def publish_url(client, sandbox: str, t3_url: str, recorder) -> None:
    """Point T3 at its public URL before minting a Pairing URL."""
    client.write_file(sandbox, PUBLIC_URL_FILE, (t3_url + "\n").encode("utf-8"), mode=0o644)
    try:
        raw = client.read_file(sandbox, RUNTIME_FILE)
    except DockerNotFound:
        return
    except DockerError as exc:
        recorder.log(f"factory: the T3 runtime file could not be read ({exc})")
        return
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return
    if not isinstance(data, dict):
        return
    data["devUrl"] = t3_url
    client.write_file(sandbox, RUNTIME_FILE, json.dumps(data, indent=2).encode("utf-8"), mode=0o644)


def _json_payload(text: str) -> dict[str, Any] | None:
    value = (text or "").strip()
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        pass
    start, end = value.find("{"), value.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(value[start:end + 1])
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _pairing_url(text: str, t3_url: str) -> str | None:
    payload = _json_payload(text)
    if payload is None:
        return None
    try:
        return _pairing_from_payload(payload, t3_url)
    except OpenShellError:
        return None


def pairing(client, sandbox: str, t3_url: str, recorder, control) -> str:
    """Mint a Pairing URL, one short exec per attempt so no request outlives its timeout."""
    deadline = time.monotonic() + PAIR_TIMEOUT_SECONDS
    last = ""
    command = [
        "/usr/local/bin/t3", "auth", "pairing", "create", "--base-dir", "/sandbox/.t3", "--ttl", "24h",
        "--label", PAIR_LABEL, "--base-url", t3_url, "--json",
    ]
    while True:
        _check(control)
        result = client.exec(sandbox, command, env={"HOME": "/sandbox", "PATH": _PATH})
        if result.exit_code == 0:
            url = _pairing_url(result.output, t3_url)
            if url:
                return url
        last = result.output[-600:]
        if time.monotonic() >= deadline:
            raise DockerError(
                "Docker Cloud created the sandbox, but T3 did not return a Pairing URL. "
                + (last or "The pairing command returned no output.")
            )
        time.sleep(PAIR_POLL_SECONDS)
