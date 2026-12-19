"""Durable state and redacted logs for one tracked Modal launch."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from sandbox.openshell._launch_store import MAX_LOGS, RETENTION, now_iso, redact

TERMINAL_STATUSES = frozenset({"ready", "failed"})
_MILESTONES = (
    ("▶ Validating launch request...", "validating", "Validating launch request"),
    ("🚀 Instantiating Modal Sandbox container...", "instantiating", "Instantiating Modal Sandbox container"),
    ("📦 Modal Sandbox container created:", "created", "Modal Sandbox container created"),
    (
        "🌐 Resolving network tunnels and connection endpoints...",
        "tunnels",
        "Resolving network tunnels and connection endpoints",
    ),
    ("✓ T3 Code server ready:", "t3_ready", "T3 Code server ready"),
    ("✨ Sandbox launched successfully! All background services active.", "success", "Sandbox launched successfully"),
)


class ModalLaunchRecord(BaseModel):
    """The states and transcript a Dashboard can replay after a refresh."""

    launch_id: str
    status: str = "queued"
    phase: str = "queued"
    label: str = "Queued launch"
    logs: list[str] = Field(default_factory=list)
    response: dict[str, Any] | None = None
    error: str | None = None
    error_detail: str | dict[str, Any] | None = None
    profile: str | None = None
    sandbox_id: str | None = None
    sandbox_name: str | None = None
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)

    @property
    def terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    def with_logs(self, lines: list[str]) -> ModalLaunchRecord:
        if not lines:
            return self
        return self.model_copy(update={
            "logs": [*self.logs, *lines][-MAX_LOGS:],
            "updated_at": now_iso(),
        })


def create(store, record: ModalLaunchRecord) -> ModalLaunchRecord:
    prune(store)
    with store._tx() as conn:
        conn.execute(
            "INSERT INTO modal_launches (launch_id, status, updated_at, data_json) VALUES (?, ?, ?, ?)",
            (record.launch_id, record.status, record.updated_at, record.model_dump_json()),
        )
    return record


def create_if_absent(store, record: ModalLaunchRecord) -> bool:
    """Inserts the first record for a launch id, returning whether this call created it."""
    prune(store)
    with store._tx() as conn:
        row = conn.execute(
            "SELECT launch_id FROM modal_launches WHERE launch_id = ?", (record.launch_id,)
        ).fetchone()
        if row is not None:
            return False
        conn.execute(
            "INSERT INTO modal_launches (launch_id, status, updated_at, data_json) VALUES (?, ?, ?, ?)",
            (record.launch_id, record.status, record.updated_at, record.model_dump_json()),
        )
    return True


def get(store, launch_id: str) -> ModalLaunchRecord | None:
    if not launch_id:
        return None
    with store._tx(read_only=True) as conn:
        row = conn.execute(
            "SELECT data_json FROM modal_launches WHERE launch_id = ?", (launch_id,)
        ).fetchone()
    if row is None:
        return None
    try:
        return ModalLaunchRecord.model_validate_json(row[0])
    except Exception:  # noqa: BLE001
        return None


def update(store, launch_id: str, **fields: Any) -> ModalLaunchRecord | None:
    with store._tx() as conn:
        row = conn.execute(
            "SELECT data_json FROM modal_launches WHERE launch_id = ?", (launch_id,)
        ).fetchone()
        if row is None:
            return None
        current = ModalLaunchRecord.model_validate_json(row[0])
        updated = current.model_copy(update={**fields, "updated_at": now_iso()})
        conn.execute(
            "UPDATE modal_launches SET status = ?, updated_at = ?, data_json = ? WHERE launch_id = ?",
            (updated.status, updated.updated_at, updated.model_dump_json(), launch_id),
        )
    return updated


def append(store, launch_id: str, lines: list[str], *, limit: int = MAX_LOGS) -> ModalLaunchRecord | None:
    if not lines:
        return get(store, launch_id)
    with store._tx() as conn:
        row = conn.execute(
            "SELECT data_json FROM modal_launches WHERE launch_id = ?", (launch_id,)
        ).fetchone()
        if row is None:
            return None
        current = ModalLaunchRecord.model_validate_json(row[0])
        updated = current.model_copy(update={
            "logs": [*current.logs, *[redact(line) for line in lines]][-limit:],
            "updated_at": now_iso(),
        })
        conn.execute(
            "UPDATE modal_launches SET updated_at = ?, data_json = ? WHERE launch_id = ?",
            (updated.updated_at, updated.model_dump_json(), launch_id),
        )
    return updated


def active(store) -> list[ModalLaunchRecord]:
    return [row for row in _all(store) if not row.terminal]


def _all(store) -> list[ModalLaunchRecord]:
    with store._tx(read_only=True) as conn:
        rows = conn.execute(
            "SELECT data_json FROM modal_launches ORDER BY updated_at DESC"
        ).fetchall()
    records = []
    for (raw,) in rows:
        try:
            records.append(ModalLaunchRecord.model_validate_json(raw))
        except Exception:  # noqa: BLE001, S112
            continue
    return records


def prune(store, *, now: datetime | None = None) -> int:
    cutoff = ((now or datetime.now(UTC)) - RETENTION).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with store._tx() as conn:
        cur = conn.execute(
            "DELETE FROM modal_launches WHERE updated_at < ? AND status IN ('ready','failed')",
            (cutoff,),
        )
    return cur.rowcount


def redact_error_detail(value: Any) -> Any:
    """Removes secrets from a structured or textual error detail without changing its shape."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {key: redact_error_detail(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_error_detail(item) for item in value]
    return value


class LaunchRecorder:
    """Persist and publish one launch's transcript without blocking the Modal API."""

    def __init__(self, store, launch_id: str, *, publish=None) -> None:
        self._store = store
        self._launch_id = launch_id
        self._publish = publish

    def log(self, line: str) -> None:
        value = redact(line)
        if self._publish is not None:
            try:
                self._publish(value)
            except Exception:  # noqa: BLE001, S110
                pass
        append(self._store, self._launch_id, [value])
        for marker, phase, label in _MILESTONES:
            if marker in value:
                self.phase(phase, label)
                break

    def flush(self) -> None:
        """Logs are persisted as they are emitted; kept for recorder interface parity."""
        return None

    def phase(self, phase: str, label: str) -> None:
        current = get(self._store, self._launch_id)
        if current is not None and current.terminal:
            return
        update(self._store, self._launch_id, status="running", phase=phase, label=label)

    def succeed(self, response: Any) -> None:
        self.flush()
        current = get(self._store, self._launch_id)
        if current is not None and current.terminal:
            return
        data = response.model_dump() if hasattr(response, "model_dump") else dict(response)
        update(
            self._store,
            self._launch_id,
            status="ready",
            phase="ready",
            label="Ready",
            response=data,
            error=None,
            error_detail=None,
            sandbox_id=data.get("sandbox_id"),
            sandbox_name=data.get("sandbox_name"),
        )

    def fail(self, detail: str, *, error_detail: Any = None) -> None:
        self.flush()
        current = get(self._store, self._launch_id)
        if current is not None and current.terminal:
            return
        update(
            self._store,
            self._launch_id,
            status="failed",
            phase="failed",
            label="Launch failed",
            error=redact(detail),
            error_detail=None if error_detail is None else redact_error_detail(error_detail),
        )
