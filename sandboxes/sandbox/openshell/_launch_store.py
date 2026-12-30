"""Durable state and redacted logs for one tracked OpenShell launch (ADR 0205)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field

from sandbox._time import now_iso

MAX_LOGS = 4000
RETENTION = timedelta(hours=48)

_SECRETS = (
    re.compile(r"(pair#token=|token=|secret=)[A-Za-z0-9_-]{4,}"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"(FACTORY_GITHUB_TOKEN_URL=|FACTORY_GITHUB_CAPABILITY=|FACTORY_API_TOKEN=)[^\s]+"),
    re.compile(r"(\"credential\"\s*:\s*\")[^\"]+(\")"),
)


def redact(text: str) -> str:
    """Remove launch credentials from one log line or error message."""
    value = str(text or "")
    for pattern in _SECRETS:
        value = pattern.sub(_replacement, value)
    return value


def _replacement(match: re.Match[str]) -> str:
    if match.lastindex is None:
        return "…"
    if match.lastindex >= 2:
        return f"{match.group(1)}…{match.group(2)}"
    return f"{match.group(1)}…"


class _Recorder:
    """The recorder interface when a launch is not tracked by the Dashboard."""

    def __init__(self, log_cb=None) -> None:
        self._log_cb = log_cb

    def log(self, line: str) -> None:
        if self._log_cb:
            self._log_cb(redact(line))

    def phase(self, phase: str, label: str, *, transport: str | None = None) -> None:
        self.log(label)

    def sandbox_id(self, sandbox_id: str) -> None:
        return None

    def sandbox(self, name: str, port: int | None = None, *, sandbox_id: str | None = None) -> None:
        return None

    def provider_leases(self, leases: list[dict[str, Any]]) -> None:
        return None

    def succeed(self, response: Any) -> None:
        return None

    def fail(self, detail: str) -> None:
        return None

    def cancelled(self, detail: str = "Launch cancelled.") -> None:
        return None


class OpenShellLaunchRecord(BaseModel):
    """The states and transcript a Dashboard can replay after a refresh."""

    launch_id: str
    device_id: str
    device_name: str
    status: str = "queued"
    phase: str = "queued"
    label: str = "Queued launch"
    transport: str | None = None
    logs: list[str] = Field(default_factory=list)
    response: dict[str, Any] | None = None
    error: str | None = None
    sandbox_name: str | None = None
    sandbox_id: str | None = None
    device_port: int | None = None
    provider_leases: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)

    @property
    def terminal(self) -> bool:
        return self.status in {"ready", "failed", "cancelled", "cleanup_pending"}

    def with_logs(self, lines: list[str]) -> OpenShellLaunchRecord:
        if not lines:
            return self
        return self.model_copy(update={"logs": [*self.logs, *lines][-MAX_LOGS:], "updated_at": now_iso()})


def create(store, record: OpenShellLaunchRecord) -> OpenShellLaunchRecord:
    prune(store)
    with store._tx() as conn:
        conn.execute(
            "INSERT INTO openshell_launches (launch_id, device_id, status, updated_at, data_json) VALUES (?, ?, ?, ?, ?)",
            (record.launch_id, record.device_id, record.status, record.updated_at, record.model_dump_json()),
        )
    return record


def get(store, launch_id: str) -> OpenShellLaunchRecord | None:
    if not launch_id:
        return None
    with store._tx(read_only=True) as conn:
        row = conn.execute(
            "SELECT data_json FROM openshell_launches WHERE launch_id = ?", (launch_id,)
        ).fetchone()
    if row is None:
        return None
    try:
        return OpenShellLaunchRecord.model_validate_json(row[0])
    except Exception:  # noqa: BLE001
        return None


def update(store, launch_id: str, **fields: Any) -> OpenShellLaunchRecord | None:
    with store._tx() as conn:
        row = conn.execute(
            "SELECT data_json FROM openshell_launches WHERE launch_id = ?", (launch_id,)
        ).fetchone()
        if row is None:
            return None
        current = OpenShellLaunchRecord.model_validate_json(row[0])
        updated = current.model_copy(update={**fields, "updated_at": now_iso()})
        conn.execute(
            "UPDATE openshell_launches SET status = ?, updated_at = ?, data_json = ? WHERE launch_id = ?",
            (updated.status, updated.updated_at, updated.model_dump_json(), launch_id),
        )
    return updated


def append(store, launch_id: str, lines: list[str], *, limit: int = MAX_LOGS) -> OpenShellLaunchRecord | None:
    if not lines:
        return get(store, launch_id)
    with store._tx() as conn:
        row = conn.execute(
            "SELECT data_json FROM openshell_launches WHERE launch_id = ?", (launch_id,)
        ).fetchone()
        if row is None:
            return None
        current = OpenShellLaunchRecord.model_validate_json(row[0])
        updated = current.model_copy(update={
            "logs": [*current.logs, *[redact(line) for line in lines]][-limit:],
            "updated_at": now_iso(),
        })
        conn.execute(
            "UPDATE openshell_launches SET updated_at = ?, data_json = ? WHERE launch_id = ?",
            (updated.updated_at, updated.model_dump_json(), launch_id),
        )
    return updated


def active(store) -> list[OpenShellLaunchRecord]:
    return [row for row in _all(store) if not row.terminal]


def _all(store) -> list[OpenShellLaunchRecord]:
    with store._tx(read_only=True) as conn:
        rows = conn.execute(
            "SELECT data_json FROM openshell_launches ORDER BY updated_at DESC"
        ).fetchall()
    records = []
    for (raw,) in rows:
        try:
            records.append(OpenShellLaunchRecord.model_validate_json(raw))
        except Exception:  # noqa: BLE001, S112
            continue
    return records


def prune(store, *, now: datetime | None = None) -> int:
    cutoff = ((now or datetime.now(UTC)) - RETENTION).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with store._tx() as conn:
        cur = conn.execute(
            "DELETE FROM openshell_launches WHERE updated_at < ? AND status IN ('ready','failed','cancelled')",
            (cutoff,),
        )
    return cur.rowcount


class LaunchRecorder:
    """Persist and publish one launch's transcript without blocking the device stream."""

    def __init__(self, store, launch_id: str, *, publish=None) -> None:
        self._store = store
        self._launch_id = launch_id
        self._publish = publish
        self._buffer: list[str] = []

    def log(self, line: str) -> None:
        value = redact(line)
        self._buffer.append(value)
        if self._publish is not None:
            try:
                self._publish(value)
            except Exception:  # noqa: BLE001, S110
                pass
        if len(self._buffer) >= 16:
            self.flush()

    def flush(self) -> None:
        if not self._buffer:
            return
        lines, self._buffer = self._buffer, []
        append(self._store, self._launch_id, lines)

    def phase(self, phase: str, label: str, *, transport: str | None = None) -> None:
        self.flush()
        current = get(self._store, self._launch_id)
        if current is not None and current.status in {"cancelling", "cancelled", "cleanup_pending"}:
            self.log(label)
            return
        fields: dict[str, Any] = {"status": "running", "phase": phase, "label": label}
        if transport:
            fields["transport"] = transport
        update(self._store, self._launch_id, **fields)
        self.log(label)

    def sandbox_id(self, sandbox_id: str) -> None:
        """Record the launch id before any capability is issued, so cancel can revoke it."""
        if sandbox_id:
            self.flush()
            update(self._store, self._launch_id, sandbox_id=sandbox_id)

    def sandbox(self, name: str, port: int | None = None, *, sandbox_id: str | None = None) -> None:
        self.flush()
        update(
            self._store,
            self._launch_id,
            sandbox_name=name,
            device_port=port,
            **({"sandbox_id": sandbox_id} if sandbox_id else {}),
        )

    def provider_leases(self, leases: list[dict[str, Any]]) -> None:
        """Persist the Sign-in reservations before any credentials reach the sandbox."""
        self.flush()
        update(self._store, self._launch_id, provider_leases=leases)

    def succeed(self, response: Any) -> None:
        self.flush()
        current = get(self._store, self._launch_id)
        if current is not None and current.status in {"cancelling", "cancelled", "cleanup_pending"}:
            return
        update(
            self._store,
            self._launch_id,
            status="ready",
            phase="ready",
            label="Ready",
            response=response.model_dump() if hasattr(response, "model_dump") else dict(response),
            error=None,
        )

    def fail(self, detail: str) -> None:
        self.flush()
        current = get(self._store, self._launch_id)
        if current is not None and current.status in {"cancelling", "cancelled", "cleanup_pending"}:
            return
        update(self._store, self._launch_id, status="failed", phase="failed", label="Launch failed", error=redact(detail)[:1000])

    def cancelled(self, detail: str = "Launch cancelled.") -> None:
        self.flush()
        update(self._store, self._launch_id, status="cancelled", phase="cancelled", label="Cancelled", error=redact(detail)[:1000])

    def cleanup_pending(self, detail: str) -> None:
        self.flush()
        update(
            self._store,
            self._launch_id,
            status="cleanup_pending",
            phase="cleanup",
            label="Cleanup pending",
            error=redact(detail)[:1000],
        )
