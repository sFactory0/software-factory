"""Maintenance gate and in-flight activity tracking for Factory Backend and Deployment Backend."""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
import os
import threading
import uuid

from starlette.responses import JSONResponse

_current = contextvars.ContextVar("backend_activity", default=None)


class LocalMaintenanceTracker:
    """In-process activity tracker paired with SQLite-durable maintenance gate ownership."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: dict[str, str] = {}

    @staticmethod
    def _store():
        from sandbox.apps._store import get_default_store

        return get_default_store()

    def reset(self) -> None:
        with self._lock:
            self._active.clear()

    def admit(self, token: str, label: str, *, parent: str | None = None) -> None:
        with self._lock:
            if token in self._active:
                return
            owner = self._store().get_maintenance_owner()
            if owner and parent not in self._active:
                raise RuntimeError("Factory Backend maintenance is in progress.")
            self._active[token] = label

    def start_activity(self, token: str, label: str) -> None:
        self.admit(token, label)

    def release(self, token: str) -> None:
        with self._lock:
            self._active.pop(token, None)

    def close_admission(self, owner: str) -> dict[str, str]:
        with self._lock:
            self._store().close_maintenance_gate(owner)
            return dict(self._active)

    def open_admission(self, owner: str) -> None:
        with self._lock:
            self._store().open_maintenance_gate(owner)

    def admission_status(self) -> dict[str, object]:
        with self._lock:
            return {
                "owner": self._store().get_maintenance_owner(),
                "active": dict(self._active),
            }

    def dispatch(self, operation: str, *args, **kwargs):
        ops = {
            "admit": self.admit,
            "start_activity": self.start_activity,
            "release": self.release,
            "close_admission": self.close_admission,
            "open_admission": self.open_admission,
            "admission_status": self.admission_status,
        }
        fn = ops.get(operation)
        if fn is None:
            raise ValueError(f"Unsupported local maintenance operation: {operation}")
        return fn(*args, **kwargs)


local_tracker = LocalMaintenanceTracker()


def send(operation, *args, **kwargs):
    return local_tracker.dispatch(operation, *args, **kwargs)


def enabled():
    return (
        os.environ.get("FACTORY_MAINTENANCE_TRACKING") == "1"
        or os.environ.get("FACTORY_BACKEND_LOCAL") == "1"
    )


def reserve(label, *, parent=None):
    if not enabled():
        return None
    token = uuid.uuid4().hex
    send("admit", token, label, parent=parent or _current.get())
    return token


@contextmanager
def activity(label, *, token=None, parent=None):
    ticket = token or reserve(label, parent=parent)
    if token and enabled():
        send("start_activity", token, label)
    ctx = _current.set(ticket)
    try:
        yield
    finally:
        _current.reset(ctx)
        if ticket:
            send("release", ticket)


def spawn(worker, label, *args):
    ticket = reserve(label)
    try:
        return worker.spawn(*args, activity_token=ticket)
    except BaseException:
        if ticket:
            send("release", ticket)
        raise


def start_background(target_fn, label: str, *args) -> threading.Thread:
    """Runs an in-process background worker thread under an admitted maintenance ticket."""
    ticket = reserve(label)

    def _run() -> None:
        with activity(label, token=ticket):
            target_fn(*args)

    try:
        thread = threading.Thread(target=_run, daemon=True)
        thread.start()
        return thread
    except BaseException:
        if ticket:
            send("release", ticket)
        raise


_READ_ONLY_EXACT_PATHS = frozenset({
    "/",
    "/favicon.ico",
    "/health",
    "/api/version",
    "/api/profiles",
    "/api/providers",
    "/api/launch-options",
    "/api/decisions",
    "/api/projects",
    "/api/models",
    "/api/sandboxes",
    "/api/t3-connect",
    "/api/sandboxes/costs",
    "/api/billing/summary",
    "/api/snapshots",
    "/api/apps",
    "/api/quotas",
    "/api/github/repos",
    "/api/scratchpad/notes",
    "/api/codex/profiles",
    "/api/codex-admin",
    "/api/claude-admin",
    "/api/claude/profiles",
    "/api/dashboard/deploy",
    "/api/docs/deploy",
    "/api/internal/maintenance/status",
    "/api/t3-usage/manifest",
    "/api/t3-usage/bundle",
    "/api/t3-usage/status",
    "/api/drive-backup/status",
    "/api/drive-backup/archives",
})

_READ_ONLY_SINGLE_SEGMENT_PREFIXES = (
    "/api/apps/",
    "/api/decisions/",
    "/api/launches/",
    "/api/projects/",
    "/api/dashboard/deploy/",
    "/api/docs/deploy/",
)


def is_read_only_http_request(method: str, path: str) -> bool:
    """Returns True for strictly read-only GET/HEAD routes that never mutate factory state."""
    if method.upper() not in ("GET", "HEAD"):
        return False
    if path in _READ_ONLY_EXACT_PATHS:
        return True
    for prefix in _READ_ONLY_SINGLE_SEGMENT_PREFIXES:
        if path.startswith(prefix):
            rest = path[len(prefix):]
            if rest and "/" not in rest:
                return True
    for suffix in ("/detail", "/status"):
        if path.startswith("/api/projects/") and path.endswith(suffix):
            middle = path[len("/api/projects/") : -len(suffix)]
            return bool(middle) and "/" not in middle
    if path.startswith("/api/t3-usage/files/") and len(path) > len("/api/t3-usage/files/"):
        return True
    for suffix in ("/t3-links", "/context"):
        if path.startswith("/api/sandboxes/") and path.endswith(suffix):
            middle = path[len("/api/sandboxes/") : -len(suffix)]
            return bool(middle) and "/" not in middle
    return False


class MaintenanceMiddleware:
    """Hold admission through state-mutating ASGI responses, including streaming."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, reply):
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or not enabled()
            or path.startswith("/api/internal/maintenance/")
            or is_read_only_http_request(scope.get("method", "GET"), path)
        ):
            return await self.app(scope, receive, reply)
        import asyncio
        try:
            ticket = await asyncio.to_thread(reserve, f"HTTP {scope['method']} {path}")
        except Exception:
            response = JSONResponse(
                {"detail": "Factory Backend is undergoing maintenance; retry shortly."},
                status_code=503,
                headers={"Retry-After": "30"},
            )
            return await response(scope, receive, reply)
        ctx = _current.set(ticket)
        try:
            await self.app(scope, receive, reply)
        finally:
            _current.reset(ctx)
            await asyncio.to_thread(send, "release", ticket)
