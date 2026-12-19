"""T3 Code Pairing URLs for Docker Cloud sandboxes (ADR 0210, decision 7).

The Modal path reads and mints links through the sandbox's Modal handle. A Docker Cloud sandbox runs the same
``t3 auth pairing create`` command through its own exec, and the Factory Host's launch record keeps the links it
has minted. A link is ``active`` until its expiry and ``expired`` after it. Docker's exec cannot tell whether a
link was consumed, so no Docker link is reported ``used``.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status

from sandbox.apps._models import utc_now_iso
from sandbox.apps._store import get_default_store
from sandbox.docker import _launch_store
from sandbox.docker._access import HOME, PATH, T3_BASE_DIR, DockerSandbox
from sandbox.docker._errors import DockerError
from sandbox.docker._startup import PAIR_LABEL

from ._service import (
    DEFAULT_PAIRING_LABEL,
    DEFAULT_PAIRING_TTL,
    SandboxT3LinksResponse,
    T3PairingLinkEntry,
    _build_pairing_url,
    _parse_iso_dt,
)

T3_CLI = "/usr/local/bin/t3"
_LINK_LIFETIME = timedelta(hours=24)


def _record(store, sandbox_id: str):
    record = _launch_store.find_by_sandbox(store, sandbox_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Sandbox '{sandbox_id}' not found.")
    return record


def _checked(call):
    """Run one Docker Cloud call; a Docker failure reaches the Dashboard as a bad gateway, not a server error."""
    try:
        return call()
    except DockerError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


def _t3_url(record) -> str | None:
    url = (record.response or {}).get("t3_url")
    return url if isinstance(url, str) and url else None


def _entry(
    link_id: str | None,
    url: str,
    *,
    label: str | None,
    created_at: str | None,
    expires_at: str | None,
    now: datetime,
) -> T3PairingLinkEntry:
    expiry = _parse_iso_dt(expires_at)
    state = "expired" if expiry is not None and expiry <= now else "active"
    return T3PairingLinkEntry(
        id=link_id, url=url, status=state, label=label, created_at=created_at, expires_at=expires_at,
    )


def list_docker_t3_links(sandbox_id: str) -> SandboxT3LinksResponse:
    """The Pairing URLs of a running Docker Cloud sandbox: the launch's own link first, then those minted since."""
    record = _record(get_default_store(), sandbox_id)
    sandbox = _checked(lambda: DockerSandbox(sandbox_id))
    if _checked(sandbox.state) != "running":
        return SandboxT3LinksResponse(sandbox_id=sandbox_id, available=False, reason="Sandbox is not running.", links=[])
    t3_url = _t3_url(record)
    if t3_url is None:
        return SandboxT3LinksResponse(
            sandbox_id=sandbox_id,
            available=False,
            reason="T3 Code Server is not running or tunnel unavailable.",
            links=[],
        )
    now = datetime.now(timezone.utc)
    links: list[T3PairingLinkEntry] = []
    launch_url = (record.response or {}).get("t3_pair_url")
    if isinstance(launch_url, str) and launch_url:
        # The launch link lives as long as the sandbox: Docker's deadline and its 24-hour pairing TTL end together.
        links.append(_entry(
            None, launch_url, label=PAIR_LABEL, created_at=record.created_at, expires_at=record.expires_at, now=now,
        ))
    for recorded in record.pairing_links:
        links.append(_entry(
            recorded.get("id"),
            str(recorded.get("url") or ""),
            label=recorded.get("label"),
            created_at=recorded.get("created_at"),
            expires_at=recorded.get("expires_at"),
            now=now,
        ))
    return SandboxT3LinksResponse(sandbox_id=sandbox_id, available=True, t3_url=t3_url, links=links)


def _payload(text: str) -> dict[str, Any]:
    """The JSON object the pairing CLI printed, even when a banner precedes it."""
    value = (text or "").strip()
    try:
        parsed = json.loads(value)
    except ValueError:
        start, end = value.find("{"), value.rfind("}")
        if start < 0 or end <= start:
            return {}
        try:
            parsed = json.loads(value[start:end + 1])
        except ValueError:
            return {}
    return parsed if isinstance(parsed, dict) else {}


def generate_docker_t3_link(sandbox_id: str) -> T3PairingLinkEntry:
    """Mint a 24-hour one-time Pairing URL inside a running Docker Cloud sandbox and record it on the launch."""
    store = get_default_store()
    record = _record(store, sandbox_id)
    sandbox = _checked(lambda: DockerSandbox(sandbox_id))
    if _checked(sandbox.state) != "running":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot generate pairing link for a stopped sandbox.",
        )
    t3_url = _t3_url(record)
    if t3_url is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="T3 Code Server is not running or tunnel unavailable.",
        )
    completed = _checked(lambda: sandbox.exec(
        T3_CLI, "auth", "pairing", "create", "--base-dir", T3_BASE_DIR,
        "--ttl", DEFAULT_PAIRING_TTL, "--label", DEFAULT_PAIRING_LABEL, "--json",
        env={"HOME": HOME, "PATH": PATH},
    ))
    output = completed.stdout.read()
    exit_code = completed.wait()
    if exit_code != 0:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed generating T3 pairing link: the pairing command exited with status {exit_code}.",
        )
    created = _payload(output)
    credential = created.get("credential")
    if not isinstance(credential, str) or not credential.strip():
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="T3 pairing CLI did not return a pairing credential.",
        )
    now = datetime.now(timezone.utc)
    link_id = str(created["id"]).strip() if created.get("id") else None
    label = str(created.get("label") or DEFAULT_PAIRING_LABEL).strip()
    created_at = utc_now_iso()
    expires_at = str(created["expiresAt"]).strip() if created.get("expiresAt") else (now + _LINK_LIFETIME).isoformat()
    url = _build_pairing_url(t3_url, credential.strip())
    _launch_store.add_pairing_link(
        store,
        sandbox_id,
        {"id": link_id, "url": url, "label": label, "created_at": created_at, "expires_at": expires_at},
    )
    return T3PairingLinkEntry(
        id=link_id, url=url, status="active", label=label, created_at=created_at, expires_at=expires_at,
    )
