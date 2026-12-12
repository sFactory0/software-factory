"""Vercel Hosting records: the link between a Factory Project and a Vercel project.

The link is a Project Store record at ``projects/<repo>/vercel.yml`` (ADR 0180), so the CLI can read it
through the same store as the Project Feature Manifest. Deployment facts are kept in ``factory.db`` and are
never part of the link; losing them only loses display history for one project.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

import yaml

HOSTING_SCHEMA_VERSION = 1
_COMMIT = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")


class VercelRecordError(ValueError):
    """A Vercel Hosting record is invalid or cannot be written."""


def valid_commit(value: str) -> str:
    clean = value.strip().lower()
    if not _COMMIT.fullmatch(clean):
        raise VercelRecordError("Use a full 40-character commit SHA.")
    return clean


def parse_hosting(content: bytes) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(content.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise VercelRecordError(f"Vercel Hosting record is not valid UTF-8 YAML: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("schema_version") != HOSTING_SCHEMA_VERSION:
        raise VercelRecordError(f"Vercel Hosting record must use schema_version: {HOSTING_SCHEMA_VERSION}.")
    project_id = raw.get("project_id")
    project_name = raw.get("project_name")
    if not isinstance(project_id, str) or not project_id:
        raise VercelRecordError("Vercel Hosting record needs a project_id.")
    if not isinstance(project_name, str) or not project_name:
        raise VercelRecordError("Vercel Hosting record needs a project_name.")
    team_id = raw.get("team_id")
    if team_id is not None and not isinstance(team_id, str):
        raise VercelRecordError("Vercel Hosting record team_id must be a string or null.")
    return {
        "schema_version": HOSTING_SCHEMA_VERSION,
        "project_id": project_id,
        "project_name": project_name,
        "repo_id": str(raw.get("repo_id") or ""),
        "team_id": team_id or None,
        "team_slug": str(raw.get("team_slug") or "") or None,
        "branch": str(raw.get("branch") or "main"),
        "automatic_deployments": raw.get("automatic_deployments") is not False,
        "linked_at": str(raw.get("linked_at") or ""),
    }


def serialize_hosting(record: dict[str, Any]) -> bytes:
    project_id = str(record.get("project_id") or "").strip()
    project_name = str(record.get("project_name") or "").strip()
    if not project_id or not project_name:
        raise VercelRecordError("A Vercel Hosting record needs a project id and name.")
    data = {
        "schema_version": HOSTING_SCHEMA_VERSION,
        "project_id": project_id,
        "project_name": project_name,
        "repo_id": str(record.get("repo_id") or ""),
        "team_id": record.get("team_id") or None,
        "team_slug": record.get("team_slug") or None,
        "branch": str(record.get("branch") or "main"),
        "automatic_deployments": record.get("automatic_deployments") is not False,
        "linked_at": str(record.get("linked_at") or datetime.now(UTC).isoformat()),
    }
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True).encode("utf-8")


def hosting_public(record: dict[str, Any] | None) -> dict[str, Any] | None:
    """The link as the Dashboard sees it; the record holds no secret."""
    if record is None:
        return None
    return {
        "project_id": record["project_id"],
        "project_name": record["project_name"],
        "repo_id": record.get("repo_id"),
        "team_id": record.get("team_id"),
        "team_slug": record.get("team_slug"),
        "branch": record.get("branch") or "main",
        "automatic_deployments": record.get("automatic_deployments") is not False,
        "linked_at": record.get("linked_at") or "",
    }
