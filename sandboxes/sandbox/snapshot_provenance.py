"""Repository provenance read from a sandbox's tags or an existing snapshot record."""

from __future__ import annotations

import logging
from typing import Any

import modal

from sandbox.provenance import normalize_factory_commit

logger = logging.getLogger(__name__)


def _dirty_flag(value: Any) -> str | None:
    if value is None:
        return None
    return "1" if value in (1, True, "1", "true", "True") else "0"


def sandbox_creation_provenance(sandbox: modal.Sandbox) -> tuple[str | None, str | None]:
    """Reads the Factory creation commit and dirty flag recorded on a sandbox's Modal tags."""
    try:
        tags = sandbox.get_tags() if hasattr(sandbox, "get_tags") else {}
        if isinstance(tags, dict):
            return (
                normalize_factory_commit(tags.get("software_factory_commit")),
                _dirty_flag(tags.get("software_factory_dirty")),
            )
    except Exception:
        logger.debug("Could not resolve Factory creation provenance from sandbox tags")
    return None, None


def snapshot_creation_provenance(image_id: str) -> tuple[str | None, str | None]:
    """Reads the preserved Factory creation commit and dirty flag from a snapshot record."""
    from sandbox.snapshots import get_snapshot

    record = get_snapshot(image_id)
    if not record:
        return None, None
    return (
        normalize_factory_commit(record.get("software_factory_commit")),
        _dirty_flag(record.get("software_factory_dirty")),
    )


def _normalize_repository_name(value: Any) -> str | None:
    """Returns the stripped bare repository name from an owner/repo or bare string."""
    if not isinstance(value, str):
        return None
    normalized = value.strip().rstrip("/").rsplit("/", 1)[-1]
    return normalized or None


def _source_repository(sandbox: modal.Sandbox) -> str | None:
    """Reads the launch repository from sandbox tags first, then GH_REPO."""
    try:
        tags = sandbox.get_tags() if hasattr(sandbox, "get_tags") else {}
        if isinstance(tags, dict):
            tagged = _normalize_repository_name(tags.get("repository"))
            if tagged:
                return tagged
    except Exception:
        logger.debug("Could not resolve source repository from sandbox tags")
    try:
        proc = sandbox.exec("printenv", "GH_REPO")
        if proc.wait() == 0:
            return _normalize_repository_name(proc.stdout.read())
    except Exception:
        logger.debug("Could not resolve source repository from sandbox environment")
    return None


def _source_repository_owner(sandbox: modal.Sandbox) -> str | None:
    """Reads the owner from the recorded identity, never inferred from the bare name."""
    identity = _source_repository_identity(sandbox)
    if not identity:
        return None
    return identity.split("/", 1)[0]


def _source_repository_identity(sandbox: modal.Sandbox) -> str | None:
    from sandbox.provenance import normalize_repository_identity, qualify_repository

    try:
        tags = sandbox.get_tags() if hasattr(sandbox, "get_tags") else {}
        if isinstance(tags, dict):
            owner = tags.get("repository_owner")
            name = _normalize_repository_name(tags.get("repository"))
            if isinstance(owner, str) and name:
                qualified = qualify_repository(owner, name)
                if qualified:
                    return qualified
            direct = normalize_repository_identity(tags.get("repository"))
            if direct:
                return direct
    except Exception:
        logger.debug("Could not resolve source repository from sandbox tags")
    try:
        proc = sandbox.exec("printenv", "GH_REPO")
        if proc.wait() == 0:
            return normalize_repository_identity(proc.stdout.read())
    except Exception:
        logger.debug("Could not resolve source repository from sandbox environment")
    return None


def snapshot_repository(image_id: str) -> str | None:
    """Returns the source repository recorded for a snapshot, or None for legacy records."""
    from sandbox.snapshots import get_snapshot, parse_launch_configuration

    record = get_snapshot(image_id)
    if not record:
        return None
    direct = _normalize_repository_name(record.get("repository"))
    if direct:
        return direct
    config = parse_launch_configuration(record.get("launch_config"))
    return _normalize_repository_name(config.repo if config else None)


def snapshot_repository_identity(image_id: str) -> str | None:
    """Returns the fully qualified source repository, or None when the owner was not recorded."""
    from sandbox.provenance import normalize_repository_identity, qualify_repository
    from sandbox.snapshots import get_snapshot, parse_launch_configuration

    record = get_snapshot(image_id)
    if not record:
        return None
    owner = record.get("repository_owner")
    direct = _normalize_repository_name(record.get("repository"))
    if isinstance(owner, str) and direct:
        return qualify_repository(owner, direct)
    config = parse_launch_configuration(record.get("launch_config"))
    repo = config.repo if config else None
    return normalize_repository_identity(repo)
