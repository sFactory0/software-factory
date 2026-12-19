"""Durable state and redacted logs for one tracked Docker Cloud launch (ADR 0210)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from sandbox.openshell._launch_store import MAX_LOGS, RETENTION, now_iso, redact

TERMINAL_STATUSES = frozenset({"ready", "failed", "cancelled", "cleanup_pending"})
_PROTECTED_STATUSES = frozenset({"cancelling", "cancelled", "cleanup_pending"})


class DockerLaunchRecord(BaseModel):
    """The states and transcript a Dashboard can replay after a refresh."""

    launch_id: str
    status: str = "queued"
    phase: str = "queued"
    label: str = "Queued launch"
    logs: list[str] = Field(default_factory=list)
    response: dict[str, Any] | None = None
    error: str | None = None
    sandbox_name: str | None = None
    sandbox_id: str | None = None
    expires_at: str | None = None
    # T3 Code Pairing URLs minted after launch for this sandbox (the launch's own link is in ``response``).
    pairing_links: list[dict[str, Any]] = Field(default_factory=list)
    provider_leases: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)

    @property
    def terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    def with_logs(self, lines: list[str]) -> DockerLaunchRecord:
        if not lines:
            return self
        return self.model_copy(update={"logs": [*self.logs, *lines][-MAX_LOGS:], "updated_at": now_iso()})


def create(store, record: DockerLaunchRecord) -> DockerLaunchRecord:
    prune(store)
    with store._tx() as conn:
        conn.execute(
            "INSERT INTO docker_launches (launch_id, status, updated_at, data_json) VALUES (?, ?, ?, ?)",
            (record.launch_id, record.status, record.updated_at, record.model_dump_json()),
        )
    return record


def get(store, launch_id: str) -> DockerLaunchRecord | None:
    if not launch_id:
        return None
    with store._tx(read_only=True) as conn:
        row = conn.execute(
            "SELECT data_json FROM docker_launches WHERE launch_id = ?", (launch_id,)
        ).fetchone()
    if row is None:
        return None
    try:
        return DockerLaunchRecord.model_validate_json(row[0])
    except Exception:  # noqa: BLE001
        return None


def update(store, launch_id: str, **fields: Any) -> DockerLaunchRecord | None:
    with store._tx() as conn:
        row = conn.execute(
            "SELECT data_json FROM docker_launches WHERE launch_id = ?", (launch_id,)
        ).fetchone()
        if row is None:
            return None
        current = DockerLaunchRecord.model_validate_json(row[0])
        updated = current.model_copy(update={**fields, "updated_at": now_iso()})
        conn.execute(
            "UPDATE docker_launches SET status = ?, updated_at = ?, data_json = ? WHERE launch_id = ?",
            (updated.status, updated.updated_at, updated.model_dump_json(), launch_id),
        )
    return updated


def append(store, launch_id: str, lines: list[str], *, limit: int = MAX_LOGS) -> DockerLaunchRecord | None:
    if not lines:
        return get(store, launch_id)
    with store._tx() as conn:
        row = conn.execute(
            "SELECT data_json FROM docker_launches WHERE launch_id = ?", (launch_id,)
        ).fetchone()
        if row is None:
            return None
        current = DockerLaunchRecord.model_validate_json(row[0])
        updated = current.model_copy(update={
            "logs": [*current.logs, *[redact(line) for line in lines]][-limit:],
            "updated_at": now_iso(),
        })
        conn.execute(
            "UPDATE docker_launches SET updated_at = ?, data_json = ? WHERE launch_id = ?",
            (updated.updated_at, updated.model_dump_json(), launch_id),
        )
    return updated


def find_by_sandbox(store, sandbox_id: str) -> DockerLaunchRecord | None:
    """The launch record of one Docker Cloud sandbox, or None when no record names it."""
    return next((row for row in _all(store) if row.sandbox_id == sandbox_id), None)


def add_pairing_link(store, sandbox_id: str, link: dict[str, Any]) -> DockerLaunchRecord | None:
    """Append one minted Pairing URL to the sandbox's launch record; None when no record names the sandbox."""
    record = find_by_sandbox(store, sandbox_id)
    if record is None:
        return None
    return update(store, record.launch_id, pairing_links=[*record.pairing_links, link])


def active(store) -> list[DockerLaunchRecord]:
    return [row for row in _all(store) if not row.terminal]


def _all(store) -> list[DockerLaunchRecord]:
    with store._tx(read_only=True) as conn:
        rows = conn.execute(
            "SELECT data_json FROM docker_launches ORDER BY updated_at DESC"
        ).fetchall()
    records = []
    for (raw,) in rows:
        try:
            records.append(DockerLaunchRecord.model_validate_json(raw))
        except Exception:  # noqa: BLE001, S112
            continue
    return records


def prune(store, *, now: datetime | None = None) -> int:
    cutoff = ((now or datetime.now(UTC)) - RETENTION).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with store._tx() as conn:
        cur = conn.execute(
            "DELETE FROM docker_launches WHERE updated_at < ? AND status IN ('ready','failed','cancelled')",
            (cutoff,),
        )
    return cur.rowcount


class LaunchRecorder:
    """Persist and publish one launch's transcript without blocking the Docker API."""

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
        del transport
        self.flush()
        current = get(self._store, self._launch_id)
        if current is not None and current.status in _PROTECTED_STATUSES:
            self.log(label)
            return
        update(self._store, self._launch_id, status="running", phase=phase, label=label)
        self.log(label)

    def sandbox_id(self, sandbox_id: str) -> None:
        """Record the launch id before any capability is issued, so cancel can revoke it."""
        if sandbox_id:
            self.flush()
            update(self._store, self._launch_id, sandbox_id=sandbox_id)

    def sandbox(self, name: str, port: int | None = None, *, sandbox_id: str | None = None) -> None:
        """Record the Docker resource name that later calls must use."""
        del port
        self.flush()
        update(
            self._store,
            self._launch_id,
            sandbox_name=name,
            **({"sandbox_id": sandbox_id} if sandbox_id else {}),
        )

    def provider_leases(self, leases: list[dict[str, Any]]) -> None:
        """Persist the Sign-in reservations before any credentials reach the sandbox."""
        self.flush()
        update(self._store, self._launch_id, provider_leases=leases)

    def succeed(self, response: Any) -> None:
        self.flush()
        current = get(self._store, self._launch_id)
        if current is not None and current.status in _PROTECTED_STATUSES:
            return
        expires_at = getattr(response, "expires_at", None)
        if expires_at is None and isinstance(response, dict):
            expires_at = response.get("expires_at")
        update(
            self._store,
            self._launch_id,
            status="ready",
            phase="ready",
            label="Ready",
            response=response.model_dump() if hasattr(response, "model_dump") else dict(response),
            error=None,
            expires_at=expires_at,
        )

    def fail(self, detail: str) -> None:
        self.flush()
        current = get(self._store, self._launch_id)
        if current is not None and current.status in _PROTECTED_STATUSES:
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
