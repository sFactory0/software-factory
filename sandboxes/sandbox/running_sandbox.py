"""A created Modal sandbox paired with the launch response the CLI reports."""

from __future__ import annotations

from typing import Any

import modal

from sandbox.core import LaunchResponse


class RunningSandbox:
    """Encapsulated running Modal sandbox instance and its connection metadata."""

    def __init__(self, sandbox: modal.Sandbox, response: LaunchResponse) -> None:
        self.sandbox = sandbox
        self.response = response

    @property
    def sandbox_id(self) -> str: return self.response.sandbox_id
    @property
    def app_name(self) -> str: return self.response.app_name
    @property
    def sandbox_name(self) -> str: return self.response.sandbox_name
    @property
    def ssh_info(self) -> tuple[str, int] | None: return self.response.ssh_info
    @property
    def ssh_command(self) -> str | None: return self.response.ssh_command
    @property
    def stdout(self) -> Any: return self.sandbox.stdout
    @property
    def stderr(self) -> Any: return self.sandbox.stderr
    @property
    def stdin(self) -> Any: return self.sandbox.stdin
    @property
    def returncode(self) -> int | None: return self.sandbox.returncode

    def to_response(self) -> LaunchResponse: return self.response
    def poll(self) -> int | None: return self.sandbox.poll()
    def wait(self, raise_on_error: bool = True) -> int: return self.sandbox.wait(raise_on_error=raise_on_error)
    def terminate(self) -> None: self.sandbox.terminate()
    def exec(self, *cmd: str, **kwargs: Any) -> Any: return self.sandbox.exec(*cmd, **kwargs)
    def tunnels(self) -> dict[int, Any]: return self.sandbox.tunnels()
    def __iter__(self): return iter((self.sandbox, self.response))
    def __getattr__(self, name: str) -> Any: return getattr(self.response, name)
