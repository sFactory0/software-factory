"""Launch capability helpers for Modal Development Sandboxes (ADR 0202, 0219)."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps

from ._client import GitHubAppError
from ._launch import issue_for_launch, revoke_launch
from ._store import default_github_launch_store


def issue_modal_access(
    repository: str | None,
    sandbox_name: str,
    *,
    origin: str | None = None,
    config: dict[str, str] | None = None,
) -> dict[str, str]:
    """Issue one repository-scoped capability, or fail with the connection's operator message."""
    if not repository:
        return {}
    try:
        return issue_for_launch(repository, sandbox_name, origin=origin, config=config, backend="modal")
    except GitHubAppError as exc:
        raise ValueError(str(exc)) from None


def bind_modal_access(sandbox_name: str, sandbox_id: str) -> None:
    """Point the capability at the Modal object id used by termination routes."""
    if sandbox_name and sandbox_id:
        default_github_launch_store().rebind_sandbox(sandbox_name, sandbox_id)


def revoke_modal_access(sandbox_id: str, log: Callable[[str], None] | None = None) -> None:
    """Revoke a failed Modal launch's capability and tokens; failures stay visible."""
    if not sandbox_id:
        return
    try:
        result = revoke_launch(sandbox_id)
    except Exception as exc:  # noqa: BLE001 - cleanup must never hide the launch error
        result = {"pending": 1, "error": str(exc)}
    if result.get("error") and log is not None:
        try:
            log(f"GitHub access cleanup pending: {result['error']}")
        except Exception:
            pass


def guard_modal_access(fn):
    """Ensure a failed Modal launch revokes the capability it issued."""
    @wraps(fn)
    def wrapped(self, req, register_ssh_config: bool = False):
        self._modal_access_id = None
        try:
            result = fn(self, req, register_ssh_config=register_ssh_config)
        except BaseException:
            if self._modal_access_id:
                revoke_modal_access(self._modal_access_id, getattr(self, "_emit_log", None))
                self._modal_access_id = None
            raise
        self._modal_access_id = None
        return result
    return wrapped
