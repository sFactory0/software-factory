"""Factory Host T3 Code Server pairing links, independent of any sandbox."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from ._service import T3PairingLinkEntry, _build_pairing_url, _classify_link_status

logger = logging.getLogger(__name__)

DEFAULT_HOST_BASE_DIR = "/var/lib/t3-host"
DEFAULT_HOST_LINK_TTL = "24h"
DEFAULT_HOST_LINK_LABEL = "Factory Host Pairing"

host_t3_router = APIRouter(tags=["t3-pairing"])


class HostT3LinksResponse(BaseModel):
    """Response payload for `GET /api/host/t3-links`."""

    available: bool
    reason: str | None = None
    t3_url: str | None = None
    links: list[T3PairingLinkEntry] = Field(default_factory=list)


def host_base_dir() -> Path:
    """The Factory Host's persistent T3 Code data directory mounted into the backend."""
    return Path(os.environ.get("T3_HOST_BASE_DIR") or DEFAULT_HOST_BASE_DIR)


def host_public_url() -> str | None:
    """The Factory Host T3 Code Server's public HTTPS origin."""
    explicit = (os.environ.get("T3_HOST_PUBLIC_URL") or "").strip()
    if explicit:
        return explicit.rstrip("/")
    domain = (os.environ.get("APPS_BASE_DOMAIN") or "").strip()
    if domain:
        return f"https://t3.{domain.strip().rstrip('/')}"
    return None


def _host_t3_disabled() -> str | None:
    """The Factory Host T3 server belongs to the Live Factory, not a Staging Factory (ADR 0184)."""
    if (os.environ.get("FACTORY_INSTANCE_ROLE") or "").strip().lower() == "staging":
        return "Factory Host T3 is disabled in the Staging Factory."
    return None


def _database_path(base_dir: Path) -> Path:
    return base_dir / "userdata" / "statev2.sqlite"


def _read_rows(base_dir: Path) -> list[dict[str, object]] | None:
    database = _database_path(base_dir)
    if not database.is_file():
        return None
    try:
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=2.0)
        connection.row_factory = sqlite3.Row
        try:
            cursor = connection.execute(
                "SELECT id, credential, label, created_at, expires_at, consumed_at, revoked_at "
                "FROM auth_pairing_links ORDER BY created_at ASC"
            )
            return [dict(row) for row in cursor.fetchall()]
        finally:
            connection.close()
    except sqlite3.Error as exc:
        logger.debug("Failed reading Factory Host T3 pairing links: %s", exc)
        return None


def _entry_from_row(
    t3_url: str, row: dict[str, object], now_dt: datetime
) -> T3PairingLinkEntry | None:
    token = str(row.get("credential") or "").strip()
    if not token:
        return None
    label = row.get("label")
    return T3PairingLinkEntry(
        id=str(row["id"]) if row.get("id") else None,
        url=_build_pairing_url(t3_url, token),
        status=_classify_link_status(
            entry_id=str(row["id"]) if row.get("id") else None,
            consumed_at=row.get("consumed_at")
            if isinstance(row.get("consumed_at"), str)
            else None,
            revoked_at=row.get("revoked_at")
            if isinstance(row.get("revoked_at"), str)
            else None,
            expires_at=row.get("expires_at")
            if isinstance(row.get("expires_at"), str)
            else None,
            now_dt=now_dt,
            active_cli_ids=None,
        ),
        label=str(label) if isinstance(label, str) and label.strip() else None,
        created_at=str(row["created_at"]) if row.get("created_at") else None,
        expires_at=str(row["expires_at"]) if row.get("expires_at") else None,
    )


def list_host_t3_links() -> HostT3LinksResponse:
    """Lists Pairing URLs recorded by the Factory Host's T3 Code Server."""
    disabled = _host_t3_disabled()
    if disabled:
        return HostT3LinksResponse(available=False, reason=disabled, links=[])
    base_dir = host_base_dir()
    t3_url = host_public_url()
    if t3_url is None:
        return HostT3LinksResponse(
            available=False,
            reason="Factory Host T3 Code URL is not configured.",
            links=[],
        )
    rows = _read_rows(base_dir)
    if rows is None:
        return HostT3LinksResponse(
            available=False,
            reason="Factory Host T3 Code Server is not deployed or has not started yet.",
            t3_url=t3_url,
            links=[],
        )
    now_dt = datetime.now(timezone.utc)
    links = [
        entry
        for row in rows
        if (entry := _entry_from_row(t3_url, row, now_dt)) is not None
    ]
    return HostT3LinksResponse(available=True, t3_url=t3_url, links=links)


def _run_pairing_create(base_dir: Path, t3_url: str) -> dict[str, object]:
    binary = shutil.which("t3") or "/opt/t3/t3"
    command = [
        binary,
        "auth",
        "pairing",
        "create",
        "--base-dir",
        str(base_dir),
        "--ttl",
        DEFAULT_HOST_LINK_TTL,
        "--label",
        DEFAULT_HOST_LINK_LABEL,
        "--base-url",
        t3_url,
        "--json",
    ]
    result = subprocess.run(
        command, capture_output=True, text=True, timeout=30, check=False
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed creating Factory Host T3 pairing link: {detail or 't3 CLI failed'}",
        )
    try:
        parsed = json.loads(result.stdout)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Factory Host T3 pairing CLI returned invalid JSON.",
        ) from exc
    if not isinstance(parsed, dict) or not parsed.get("credential"):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Factory Host T3 pairing CLI did not return a pairing credential.",
        )
    return parsed


def generate_host_t3_link() -> T3PairingLinkEntry:
    """Mints a fresh single-use 24h Pairing URL for the Factory Host's T3 Code Server."""
    disabled = _host_t3_disabled()
    if disabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=disabled)
    base_dir = host_base_dir()
    t3_url = host_public_url()
    if t3_url is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Factory Host T3 Code URL is not configured.",
        )
    if not _database_path(base_dir).is_file():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Factory Host T3 Code Server is not deployed.",
        )

    created = _run_pairing_create(base_dir, t3_url)
    token = str(created["credential"]).strip()
    return T3PairingLinkEntry(
        id=str(created["id"]).strip() if created.get("id") else None,
        url=_build_pairing_url(t3_url, token),
        status="active",
        label=str(created.get("label") or DEFAULT_HOST_LINK_LABEL).strip(),
        created_at=datetime.now(timezone.utc).isoformat(),
        expires_at=str(created["expiresAt"]).strip()
        if created.get("expiresAt")
        else None,
    )


@host_t3_router.get("/api/host/t3-links", response_model=HostT3LinksResponse)
def api_list_host_t3_links() -> HostT3LinksResponse:
    """Lists the Factory Host's T3 Code Server Pairing URLs."""
    return list_host_t3_links()


@host_t3_router.post("/api/host/t3-links", response_model=T3PairingLinkEntry)
def api_generate_host_t3_link() -> T3PairingLinkEntry:
    """Generates a new single-use 24h Pairing URL for the Factory Host's T3 Code Server."""
    return generate_host_t3_link()
