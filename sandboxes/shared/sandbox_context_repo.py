"""Repository identity and launch-commit helpers for the sandbox context report (ADR 0190)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit


def repository_identity(remote_url: str | None) -> str | None:
    """The ``owner/name`` named by a Git remote URL, without exposing credentials or a local path."""
    text = (remote_url or "").strip()
    if not text:
        return None
    if "://" in text:
        parsed = urlsplit(text)
        if parsed.scheme not in ("http", "https", "ssh", "git"):
            return None
        path = parsed.path
    elif ":" in text and "@" in text.split(":", 1)[0]:
        path = text.split(":", 1)[1]
    else:
        return None
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = [part for part in path.split("/") if part]
    if len(parts) < 2:
        return None
    owner, name = parts[-2], parts[-1]
    if any(character.isspace() or character in "\\?#" for part in (owner, name) for character in part):
        return None
    return f"{owner}/{name}"


def launch_commit(version: Mapping[str, Any]) -> str | None:
    """The recorded commit of the current launch (a snapshot resume names its resumed commit)."""
    for key in ("resumed_commit", "commit", "resumed_commit_short", "commit_short"):
        value = version.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None
