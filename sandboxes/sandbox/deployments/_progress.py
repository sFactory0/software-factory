"""Durable phase timing, component outcome, and applied-fingerprint tracking for deployment jobs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import threading
import time
from typing import Any, Callable

APPLIED_KEY = "release_fingerprints"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_applied(store) -> dict[str, str]:
    try:
        raw = store.read_control(APPLIED_KEY)
        value = json.loads(raw) if raw else {}
    except (ValueError, TypeError):
        return {}
    return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else {}


class DeploymentProgress:
    """Serializes durable record writes across the main pipeline and the Vercel release thread."""

    def __init__(self, store, deploy_id: str):
        self.store = store
        self.deploy_id = deploy_id
        self._lock = threading.RLock()
        self._record = store.jobs("dashboard").get(deploy_id)

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    @property
    def record(self):
        return self._record

    def update(self, **fields):
        with self._lock:
            self._record = self.store.jobs("dashboard").update(self.deploy_id, **fields)
            return self._record

    def log(self, message: str):
        return self.update(append_logs=[message])

    def phase(self, name: str, fn: Callable[[], Any], *, detail: str | None = None) -> Any:
        started_mono = time.monotonic()
        started_at = _now_iso()
        try:
            result = fn()
        except BaseException as exc:
            self._append_phase(name, "failed", started_at, started_mono, str(exc))
            raise
        self._append_phase(name, "passed", started_at, started_mono,
                           detail if detail is not None else (result if isinstance(result, str) else None))
        return result

    def skip_phase(self, name: str, detail: str):
        now = _now_iso()
        self._append_phase(name, "skipped", now, time.monotonic(), detail, force_zero=True)

    def _append_phase(self, name: str, status: str, started_at: str, started_mono: float,
                      detail: str | None, *, force_zero: bool = False):
        with self._lock:
            record = self.store.jobs("dashboard").get(self.deploy_id)
            timings = [item.model_dump() if hasattr(item, "model_dump") else dict(item)
                       for item in (record.phase_timings if record else [])]
            duration = 0 if force_zero else max(0, int((time.monotonic() - started_mono) * 1000))
            timings.append({
                "phase": name,
                "status": status,
                "started_at": started_at,
                "finished_at": _now_iso(),
                "duration_ms": duration,
                "detail": detail[:500] if detail else None,
            })
            self._record = self.store.jobs("dashboard").update(self.deploy_id, phase_timings=timings)

    def outcome(self, component: str, action: str, *, status: str = "passed", **fields):
        with self._lock:
            record = self.store.jobs("dashboard").get(self.deploy_id)
            outcomes = [item.model_dump() if hasattr(item, "model_dump") else dict(item)
                        for item in (record.component_outcomes if record else [])]
            entry = {"component": component, "action": action, "status": status}
            entry.update({key: value for key, value in fields.items() if value is not None})
            outcomes.append(entry)
            self._record = self.store.jobs("dashboard").update(self.deploy_id, component_outcomes=outcomes)
            return entry

    def outcomes_for(self, component: str) -> list[dict]:
        with self._lock:
            record = self.store.jobs("dashboard").get(self.deploy_id)
            return [
                item.model_dump() if hasattr(item, "model_dump") else dict(item)
                for item in (record.component_outcomes if record else [])
                if (item.component if hasattr(item, "component") else item.get("component")) == component
            ]

    def last_outcome(self, component: str) -> dict | None:
        items = self.outcomes_for(component)
        return items[-1] if items else None

    def artifacts(self, items: list[dict]):
        with self._lock:
            record = self.store.jobs("dashboard").get(self.deploy_id)
            existing = [item.model_dump() if hasattr(item, "model_dump") else dict(item)
                        for item in (record.artifacts if record else [])]
            by_component = {item["component"]: item for item in existing}
            for item in items:
                by_component[item["component"]] = dict(item)
            self._record = self.store.jobs("dashboard").update(
                self.deploy_id, artifacts=[by_component[key] for key in sorted(by_component)],
            )

    def applied(self) -> dict[str, str]:
        return read_applied(self.store)

    def mark_applied(self, component: str, fingerprint: str):
        with self._lock:
            applied = read_applied(self.store)
            applied[component] = fingerprint
            self.store.write_control(APPLIED_KEY, json.dumps(applied, sort_keys=True))
