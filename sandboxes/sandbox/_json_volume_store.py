"""Per-record atomic JSON state persistence with optional Modal Volume locking."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
import threading
from typing import Any, Callable, TypeVar

import modal
from pydantic import BaseModel

logger = logging.getLogger(__name__)

_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_TModel = TypeVar("_TModel", bound=BaseModel)

_LOCKS_GUARD = threading.Lock()
_TARGET_LOCKS: dict[str, threading.RLock] = {}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_lock_for_target(volume: Any | None, root_dir: Path) -> threading.RLock:
    """Returns a process-wide reentrant lock shared across stores targeting the same backend."""
    key = f"vol:{id(volume)}" if volume is not None else f"dir:{root_dir.resolve()}"
    with _LOCKS_GUARD:
        lock = _TARGET_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _TARGET_LOCKS[key] = lock
        return lock


class JsonVolumeStore:
    """Thread-safe per-record JSON persistence backed by a directory or Modal Volume."""

    def __init__(
        self,
        root_dir: Path | str | None = None,
        volume: Any | None = None,
        *,
        default_env_var: str | None = None,
        default_mount_path: str | None = None,
        default_local_dir: Path | None = None,
        default_volume_name: str | None = None,
    ) -> None:
        if root_dir is not None:
            self.root_dir = Path(root_dir)
        elif default_env_var and os.environ.get(default_env_var):
            self.root_dir = Path(os.environ[default_env_var])
        elif default_mount_path and Path(default_mount_path).is_dir():
            self.root_dir = Path(default_mount_path)
        else:
            self.root_dir = default_local_dir or (Path.home() / ".modal" / "deployment-state")

        if volume is not None:
            self.volume = volume
        elif default_mount_path and default_volume_name and self.root_dir == Path(default_mount_path):
            try:
                self.volume = modal.Volume.from_name(default_volume_name, create_if_missing=True)
            except Exception as exc:
                logger.debug("Could not bind volume %s: %s", default_volume_name, exc)
                self.volume = None
        else:
            self.volume = None

        self._lock = _get_lock_for_target(self.volume, self.root_dir)

    def _reload_volume(self) -> None:
        if self.volume is not None and hasattr(self.volume, "reload"):
            self.volume.reload()

    def _commit_volume(self) -> None:
        if self.volume is not None and hasattr(self.volume, "commit"):
            self.volume.commit()

    @staticmethod
    def _validate_id(record_id: str) -> str:
        if not record_id or not _ID_PATTERN.fullmatch(record_id):
            raise ValueError(f"Invalid record identifier: {record_id!r}")
        return record_id

    @staticmethod
    def _write_model_file(path: Path, model: BaseModel) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
        tmp_path.write_text(model.model_dump_json(indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_path, path)

    @staticmethod
    def _read_model_file(path: Path, model_cls: type[_TModel]) -> _TModel | None:
        if not path.is_file():
            return None
        try:
            return model_cls.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise RuntimeError(f"Failed parsing state file {path}") from exc

    def _save_record(self, path: Path, record: _TModel) -> _TModel:
        with self._lock:
            self.root_dir.mkdir(parents=True, exist_ok=True)
            updated = record.model_copy(update={"updated_at": _utc_now_iso()})
            self._write_model_file(path, updated)
            self._commit_volume()
            return updated

    def _get_record(self, path: Path, model_cls: type[_TModel], *, reload: bool = True) -> _TModel | None:
        with self._lock:
            if reload:
                self._reload_volume()
            return self._read_model_file(path, model_cls)

    def _modify_record(
        self,
        path: Path,
        model_cls: type[_TModel],
        fn: Callable[[_TModel], _TModel | None],
        missing_error: str,
    ) -> _TModel | None:
        with self._lock:
            self._reload_volume()
            current = self._read_model_file(path, model_cls)
            if current is None:
                raise KeyError(missing_error)
            updated = fn(current)
            if updated is None:
                return None
            if getattr(updated, "updated_at", None) == getattr(current, "updated_at", None):
                updated = updated.model_copy(update={"updated_at": _utc_now_iso()})
            self._write_model_file(path, updated)
            self._commit_volume()
            return updated
