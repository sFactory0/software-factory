"""Tables, record kinds and name rules for the Secrets Store (ADR 0241)."""

from __future__ import annotations

import re

SCHEMA_NAME = "secrets-store-v1"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS repositories (
    repository TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS records (
    repository TEXT NOT NULL,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    ciphertext BLOB NOT NULL,
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (repository, kind, path)
);
CREATE TABLE IF NOT EXISTS change_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repository TEXT NOT NULL,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    at TEXT NOT NULL,
    detail TEXT NOT NULL
);
"""

# env: KEY=VALUE file, names listed and values revealed one at a time.
# map: plaintext destination manifest (env.map) kept encrypted like every other record.
# file: a mapped text file such as a key, delivered whole and never listed by name.
# prompt and script: repository-scoped text, injected into agent instructions and the terminal PATH.
KINDS: tuple[str, ...] = ("env", "map", "file", "prompt", "script")
TEXT_VIEWABLE_KINDS: tuple[str, ...] = ("map", "prompt", "script")

_OWNER_OR_REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_RECORD_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


class InvalidName(ValueError):
    """A repository, record name or kind fails the naming rule."""


def repository_id(owner: str, repo: str) -> str:
    """The full `owner/repo` identity (ADR 0194 decision 3); bare names are never keys."""
    for part in (owner, repo):
        if not _OWNER_OR_REPO.fullmatch(part) or part in {".", ".."}:
            raise InvalidName("A repository is named by its owner and repository name.")
    return f"{owner}/{repo}"


def record_name(name: str) -> str:
    if not _RECORD_NAME.fullmatch(name) or name in {".", ".."}:
        raise InvalidName("A record name uses letters, digits, dots, dashes and underscores.")
    return name


def record_kind(kind: str) -> str:
    if kind not in KINDS:
        raise InvalidName(f"Record kind must be one of: {', '.join(KINDS)}.")
    return kind
