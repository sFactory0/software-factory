"""Stage and save Provider Sign-ins in a Docker Cloud sandbox (ADR 0206, unified Sign-ins).

The Factory Host owns the Sign-ins. Codex and Claude are exclusive: each leased Sign-in is written into the
sandbox over the Docker files API and read back before the sandbox is removed. Antigravity and OpenCode are
shared: they reach the sandbox only through the launch environment and are never written back. The Provider
Plan is secret-free and is applied by ``shared/provider_setup.py`` before T3 Code starts.
"""

from __future__ import annotations

import base64
import posixpath
import shlex
from collections.abc import Mapping
from typing import Any, Callable

from sandbox.openshell._providers import (
    HOME,
    PROVIDER_IDS,
    READY_MARKER,
    ProviderPlan,
    acquire,
    attachment_records,
    attachments_for,
    build_plan,
    credential_path,
    indexed,
    launch_environment,
    preview,
    reattach,
)
from sandbox.providers import sign_in_blob_names
from sandbox.sign_in_consumers import AccountLease, settle_removed

from ._errors import DockerError

__all__ = [
    "HOME",
    "PROVIDER_IDS",
    "READY_MARKER",
    "ProviderPlan",
    "acquire",
    "attachment_records",
    "attachments_for",
    "build_plan",
    "indexed",
    "launch_environment",
    "preview",
    "reattach",
    "settle_sandbox",
    "stage_signins",
]


def _write(client, sandbox: str, path: str, content: bytes, mode: int) -> None:
    parent = posixpath.dirname(path)
    if parent:
        try:
            client.mkdir(sandbox, parent, parents=True)
        except DockerError as exc:
            if exc.status != 409:  # an existing directory is the normal case
                raise
    client.write_file(sandbox, path, content, mode=mode)


def _plan_bytes(content: Any) -> bytes:
    """Provider Plan files are base64 so the launch environment stays printable."""
    if isinstance(content, bytes):
        return content
    try:
        return base64.b64decode(str(content), validate=True)
    except Exception as exc:  # noqa: BLE001 - a malformed plan file must not reach a path
        raise DockerError(f"A Provider Plan file is not valid base64: {exc}") from None


def stage_signins(
    client,
    sandbox: str,
    plan: ProviderPlan,
    *,
    log: Callable[[str], None] | None = None,
    extra_files: Mapping[str, bytes] | None = None,
) -> None:
    """Write each leased account's credential, plan files and extra files, then release the startup gate."""
    if extra_files:
        client.exec(sandbox, ["/bin/sh", "-lc", f"rm -rf {shlex.quote(HOME + '/.agents/skills')}"])
    for index, lease in plan.staged:
        expected = sign_in_blob_names(lease.provider)
        for filename, content in lease.files.items():
            if filename not in expected:
                raise DockerError(f"Unexpected {lease.provider} credential file")
            _write(client, sandbox, credential_path(lease.provider, filename, index), bytes(content), 0o600)
    for relative, content in (plan.plan.get("files") or {}).items():
        clean = posixpath.normpath(str(relative))
        if clean.startswith("/") or clean == ".." or clean.startswith("../"):
            raise DockerError("A Provider Plan file must stay under the sandbox home")
        _write(client, sandbox, posixpath.join(HOME, clean), _plan_bytes(content), 0o644)
    for relative, content in sorted((extra_files or {}).items()):
        clean = posixpath.normpath(str(relative))
        if clean.startswith("/") or clean == ".." or clean.startswith("../"):
            raise DockerError("A Shared Agent Skills file must stay under the sandbox home")
        _write(client, sandbox, posixpath.join(HOME, clean), bytes(content), 0o644)
    if plan.waits_for_staging or extra_files:
        result = client.exec(sandbox, ["/bin/sh", "-lc", f"touch {shlex.quote(READY_MARKER)}"])
        if result.exit_code != 0:
            raise DockerError(f"Provider credentials are staged, but the startup gate could not be released: {result.output[-400:]}")
        if log:
            log("factory: Provider credentials are ready")


def _confirmed_delete(client, sandbox: str) -> None:
    if not client.delete_sandbox(sandbox):
        raise DockerError("Docker Cloud did not confirm the sandbox was removed.")


def settle_sandbox(
    client, sandbox: str, accounts: list[AccountLease], *, attempted: bool, log: Callable[[str], None] | None = None,
) -> dict[str, list[str]]:
    """Read each account's Sign-in back from its own home, delete the Docker sandbox, then release or hold every lease."""
    return settle_removed(
        accounts,
        read_blob=lambda provider, filename, index: client.read_file(sandbox, credential_path(provider, filename, index)),
        remove=lambda: _confirmed_delete(client, sandbox),
        attempted=attempted,
        log=log,
    )
