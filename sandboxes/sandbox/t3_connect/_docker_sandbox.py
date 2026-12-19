"""T3 Connect for Docker Cloud sandboxes (ADR 0114, ADR 0210).

The Factory Host brokers a sandbox's T3 Connect link, and the sandbox-side scripts run inside the sandbox. A Modal
sandbox runs them through its Modal exec; a Docker Cloud sandbox runs the same text through Docker's exec, with its
own T3 directory. The account's OAuth credentials stay on the Factory Host: the sandbox receives only the scoped
session and relay configuration the scripts request, as a Modal sandbox does.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from sandbox.docker._access import HOME, PATH, T3_BASE_DIR, DockerSandbox
from sandbox.docker._errors import DockerError, DockerNotFound

from ._sandbox import _DESCRIBE, _MANAGE, SandboxAccessError

_ENV = {"HOME": HOME, "PATH": PATH}
# The relay payload reaches the script on stdin through a 0600 file, because Docker's exec takes no stdin. The file is
# removed whatever the script's outcome, and no credential appears in the command line or the environment.
_REDIRECT = (
    'python3 -c "$FACTORY_CONNECT_SCRIPT" "$FACTORY_CONNECT_BASE" "$FACTORY_CONNECT_OPERATION"'
    ' < "$FACTORY_CONNECT_PAYLOAD"; code=$?; rm -f "$FACTORY_CONNECT_PAYLOAD"; exit $code'
)


class DockerSandboxAdapter:
    """Operates one Docker Cloud sandbox for T3 Connect.

    ``is_running`` is False only when Docker reports the sandbox missing or stopped. Any other failure raises
    SandboxAccessError, which the reconciler treats as "try again later", so a Docker outage never unlinks a live
    sandbox.
    """

    def __init__(self, client: Any = None) -> None:
        self._client = client

    def _sandbox(self, sandbox_id: str) -> DockerSandbox:
        return DockerSandbox(sandbox_id, client=self._client)

    def is_running(self, sandbox_id: str, profile: str | None = None) -> bool:
        del profile  # Docker Cloud sandboxes have no Modal Profile.
        try:
            return self._sandbox(sandbox_id).state() == "running"
        except DockerNotFound:
            return False
        except DockerError:
            raise SandboxAccessError("Cannot determine whether the sandbox is running.") from None

    def describe(self, sandbox_id: str, profile: str | None = None) -> dict:
        del profile
        sandbox = self._sandbox(sandbox_id)
        if sandbox.state() != "running":
            raise SandboxAccessError("The sandbox has stopped.")
        description = self._run(sandbox, _DESCRIBE)
        description["profile"] = None
        return description

    def link_proof(self, sandbox_id: str, profile: str | None, payload: dict) -> str:
        del profile
        return self._run(self._sandbox(sandbox_id), _MANAGE, "proof", payload)

    def apply_config(self, sandbox_id: str, profile: str | None, config: dict) -> None:
        del profile
        self._run(self._sandbox(sandbox_id), _MANAGE, "config", config)

    def clear_config(self, sandbox_id: str, profile: str | None) -> None:
        del profile
        self._run(self._sandbox(sandbox_id), _MANAGE, "unlink", {})

    @staticmethod
    def _run(sandbox: DockerSandbox, script: str, operation: str | None = None, payload: dict | None = None) -> Any:
        try:
            if payload is None:
                completed = sandbox.exec("python3", "-c", script, T3_BASE_DIR, env=_ENV)
            else:
                path = f"{T3_BASE_DIR}/factory-connect-{uuid4().hex}.json"
                sandbox.write_file(path, json.dumps(payload).encode("utf-8"), mode=0o600)
                completed = sandbox.exec(
                    "/bin/sh", "-c", _REDIRECT,
                    env={
                        **_ENV,
                        "FACTORY_CONNECT_SCRIPT": script,
                        "FACTORY_CONNECT_BASE": T3_BASE_DIR,
                        "FACTORY_CONNECT_OPERATION": operation or "",
                        "FACTORY_CONNECT_PAYLOAD": path,
                    },
                )
            output = completed.stdout.read()
            if completed.wait() != 0:
                raise SandboxAccessError("T3 Code Server is unavailable or rejected the Connect request.")
            return json.loads(output)
        except SandboxAccessError:
            raise
        except Exception:
            raise SandboxAccessError("Could not complete the sandbox's T3 Connect request.") from None
