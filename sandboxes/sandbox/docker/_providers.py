"""Stage and save Provider credentials in a Docker Cloud sandbox (ADR 0206).

The Factory Host owns the Sign-ins; Codex and Claude are leased and written into
the sandbox over the Docker files API, while Antigravity, OpenCode, Exa and
Context7 arrive in the launch environment. The Provider Plan is secret-free and
is applied by ``shared/provider_setup.py`` before T3 Code starts.
"""

from __future__ import annotations

import base64
import posixpath
import shlex
from typing import Any, Callable

from sandbox.openshell._providers import (
    HOME,
    READY_MARKER,
    ProviderPlan,
    attachment_records,
    attachments_for,
    build_plan,
    claim_host_signins,
    hold_all,
    host_signin_service,
    release_host_signins,
    release_saved,
)
from sandbox.providers import get as get_provider
from sandbox.providers import host_signin_files

from ._errors import DockerError

__all__ = [
    "HOME",
    "READY_MARKER",
    "ProviderPlan",
    "attachment_records",
    "attachments_for",
    "build_plan",
    "claim_host_signins",
    "hold_all",
    "host_signin_service",
    "release_host_signins",
    "release_saved",
    "save_signins",
    "stage_signins",
]


def _provider_home(provider: str) -> str:
    row = get_provider(provider)
    if row.pool is None:
        raise DockerError(f"Provider {provider!r} has no credential home")
    return HOME + row.pool.home.removeprefix("/root")


def _credential_path(provider: str, filename: str) -> str:
    return posixpath.join(_provider_home(provider), filename)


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
) -> None:
    """Write each leased credential and Provider Plan file, then release the startup gate."""
    for lease in plan.leases:
        expected = host_signin_files().get(lease.provider, set())
        for filename, content in lease.files.items():
            if filename not in expected:
                raise DockerError(f"Unexpected {lease.provider} credential file")
            path = _credential_path(lease.provider, filename)
            _write(client, sandbox, path, bytes(content), 0o600)
    for relative, content in (plan.plan.get("files") or {}).items():
        clean = posixpath.normpath(str(relative))
        if clean.startswith("/") or clean == ".." or clean.startswith("../"):
            raise DockerError("A Provider Plan file must stay under the sandbox home")
        _write(client, sandbox, posixpath.join(HOME, clean), _plan_bytes(content), 0o644)
    if plan.waits_for_staging:
        result = client.exec(sandbox, ["/bin/sh", "-lc", f"touch {shlex.quote(READY_MARKER)}"])
        if result.exit_code != 0:
            raise DockerError(f"Provider credentials are staged, but the startup gate could not be released: {result.output[-400:]}")
        if log:
            log("factory: Provider credentials are ready")


def save_signins(
    client,
    sandbox: str,
    leases: list[Any],
    *,
    release: bool = True,
    log: Callable[[str], None] | None = None,
) -> dict[str, list[str]]:
    """Read rotated credentials back into their leases; an unreadable lease stays reserved.

    With ``release=False`` the caller keeps the lease until it has confirmed the sandbox is
    gone; otherwise a new launch could claim the Sign-in while this sandbox still runs.
    """
    saved: list[str] = []
    held: list[str] = []
    for lease in leases:
        files: dict[str, bytes] = {}
        try:
            for filename in sorted(host_signin_files().get(lease.provider, set())):
                files[filename] = client.read_file(sandbox, _credential_path(lease.provider, filename))
            lease.save(files)
            if release:
                lease.release()
            saved.append(lease.provider)
        except Exception as exc:  # noqa: BLE001 - keep the reservation rather than reuse a stale credential
            try:
                lease.hold()
            except Exception:  # noqa: BLE001, S110
                pass
            held.append(lease.provider)
            if log:
                log(f"factory: {lease.provider} credential changes could not be saved; the Sign-in stays reserved ({exc})")
    return {"saved": saved, "held": held}
