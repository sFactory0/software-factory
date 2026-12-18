"""One Docker Cloud sandbox after launch: its liveness and its exec surface (ADR 0210, decision 7).

Routes that read or change a running sandbox (the Workstation Context, T3 pairing links and T3 Connect) reach it
through the same management client that launched and terminates it. Docker's exec runs one command to completion,
so the handle offers the ``poll``/``exec`` shape the Modal handle offers those readers.
"""

from __future__ import annotations

import io
from collections.abc import Mapping

from ._client import DockerClient
from ._errors import DockerNotFound

PREFIX = "docker-"
RUNNING = "running"
HOME = "/sandbox"
T3_BASE_DIR = "/sandbox/.t3"
PATH = "/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin"


def uid_of(sandbox_id: str) -> str:
    """The Docker resource uid behind a Factory sandbox ID (``docker-<uid>``)."""
    uid = sandbox_id.removeprefix(PREFIX).strip() if sandbox_id.startswith(PREFIX) else ""
    if not uid:
        raise DockerNotFound(f"{sandbox_id!r} is not a Docker Cloud sandbox ID.")
    return uid


def docker_client() -> DockerClient:
    """The Factory Host's Docker management client, built from the saved Docker connection."""
    from ._auth import token_source

    return DockerClient(token_source())


class Completed:
    """A finished exec: ``wait`` gives the exit code, and ``stdout``/``stderr`` read like a Modal process."""

    def __init__(self, exit_code: int, stdout: str, stderr: str) -> None:
        self._exit_code = exit_code
        self.stdout = io.StringIO(stdout)
        self.stderr = io.StringIO(stderr)

    def wait(self) -> int:
        return self._exit_code


class DockerSandbox:
    """A Docker Cloud sandbox addressed by its Factory sandbox ID.

    Docker's exec takes no timeout, so each request is bounded by the management client; ``timeout`` is accepted
    so the Workstation Context reader can call the handle the way it calls a Modal sandbox.
    """

    def __init__(self, sandbox_id: str, *, client: DockerClient | None = None) -> None:
        self.sandbox_id = sandbox_id
        self.uid = uid_of(sandbox_id)
        self._client = client or docker_client()

    def state(self) -> str:
        """``running``, ``stopped`` or ``missing``. Only a confirmed 404 is ``missing``; other failures raise."""
        try:
            resource = self._client.get_sandbox(self.uid)
        except DockerNotFound:
            return "missing"
        core = resource.get("core") or {}
        return RUNNING if str(core.get("status") or "") == RUNNING else "stopped"

    def poll(self) -> int | None:
        """``None`` while the sandbox runs, as a Modal handle's ``poll`` reports it."""
        return None if self.state() == RUNNING else 1

    def exec(
        self,
        *args: str,
        timeout: int | None = None,
        workdir: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> Completed:
        del timeout
        result = self._client.exec(
            self.uid,
            list(args),
            env=dict(env) if env else {"HOME": HOME, "PATH": PATH},
            working_dir=workdir,
        )
        return Completed(result.exit_code, result.stdout, result.stderr)

    def write_file(self, path: str, content: bytes, *, mode: int = 0o600) -> None:
        self._client.write_file(self.uid, path, content, mode=mode)
