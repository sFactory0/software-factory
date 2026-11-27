"""Durable local receipts for retrying inventory writes without repeating scaffolding."""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_RECEIPT_ID = re.compile(r"^[a-f0-9]{12}$")


def default_receipt_dir() -> Path:
    state_home = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")).expanduser()
    return state_home / "software-factory" / "project-retries"


@dataclass(frozen=True)
class InventoryReceipt:
    receipt_id: str
    owner: str
    repo: str
    feature_id: str | None
    entry: dict[str, Any] | None
    expected_feature: dict[str, Any] | None
    project_commit: str | None
    default_branch: str | None

    @classmethod
    def create(cls, *, owner: str, repo: str, feature_id: str | None,
               entry: dict[str, Any] | None, expected_feature: dict[str, Any] | None,
               project_commit: str | None = None, default_branch: str | None = None) -> InventoryReceipt:
        return cls(secrets.token_hex(6), owner, repo, feature_id, entry, expected_feature,
                   project_commit, default_branch)


class InventoryReceiptStore:
    def __init__(self, directory: Path | None = None):
        self.directory = directory or default_receipt_dir()

    def _path(self, receipt_id: str) -> Path:
        if not _RECEIPT_ID.fullmatch(receipt_id):
            raise ValueError("Inventory retry receipt ID must be 12 lowercase hexadecimal characters.")
        return self.directory / f"{receipt_id}.json"

    def save(self, receipt: InventoryReceipt) -> None:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.directory, 0o700)
        payload = {
            "schema_version": 1,
            "receipt_id": receipt.receipt_id,
            "owner": receipt.owner,
            "repo": receipt.repo,
            "feature_id": receipt.feature_id,
            "entry": receipt.entry,
            "expected_feature": receipt.expected_feature,
            "project_commit": receipt.project_commit,
            "default_branch": receipt.default_branch,
        }
        fd, temp_name = tempfile.mkstemp(prefix=".pending-", dir=self.directory)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, sort_keys=True)
                stream.write("\n")
            os.replace(temp_name, self._path(receipt.receipt_id))
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise

    def load(self, receipt_id: str) -> InventoryReceipt:
        path = self._path(receipt_id)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("schema_version") != 1 or payload.get("receipt_id") != receipt_id:
                raise ValueError("Unsupported or mismatched inventory retry receipt.")
            return InventoryReceipt(
                receipt_id=receipt_id,
                owner=str(payload["owner"]),
                repo=str(payload["repo"]),
                feature_id=payload.get("feature_id"),
                entry=payload.get("entry"),
                expected_feature=payload.get("expected_feature"),
                project_commit=payload.get("project_commit"),
                default_branch=payload.get("default_branch"),
            )
        except FileNotFoundError:
            raise FileNotFoundError(f"Inventory retry receipt '{receipt_id}' was not found at {path}.") from None
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise ValueError(f"Inventory retry receipt '{receipt_id}' is malformed: {exc}") from exc

    def remove(self, receipt_id: str) -> None:
        self._path(receipt_id).unlink(missing_ok=True)
