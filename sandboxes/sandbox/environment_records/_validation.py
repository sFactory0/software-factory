"""Repository name validation shared by environment record callers."""

from __future__ import annotations

import re

_REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")


class RecordPathError(ValueError):
    """A repository or record path is invalid for the environment record store."""


def validate_repo_name(repo: str) -> str:
    clean = repo.strip()
    if not _REPO_NAME.fullmatch(clean) or clean in (".", ".."):
        raise RecordPathError("Use a bare GitHub repository name without an owner or path.")
    return clean


__all__ = ["RecordPathError", "validate_repo_name"]
