"""Cross-revision activity tracking; deployment state owns admission atomically."""

import contextvars
from contextlib import contextmanager
import os
import threading
import uuid

import modal
from starlette.responses import JSONResponse

from ._configuration import APP_NAME

_current = contextvars.ContextVar("backend_activity", default=None)
_send_override = None


def _operation():
    return modal.Function.from_name(APP_NAME, "deployment_state_operation")


def send(operation, *args, **kwargs):
    if _send_override:
        return _send_override(operation, *args, **kwargs)
    return _operation().remote(operation, args, kwargs)


def current_activity():
    return _current.get()


def enabled():
    return os.environ.get("FACTORY_MAINTENANCE_TRACKING") == "1"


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


def start_thread(target, label):
    ticket = reserve(label)
    def run():
        with activity(label, token=ticket):
            target()
    try:
        threading.Thread(target=run, daemon=True).start()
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
    "/api/models",
    "/api/sandboxes",
    "/api/sandboxes/costs",
    "/api/snapshots",
    "/api/apps",
    "/api/primes",
    "/api/quotas",
    "/api/github/repos",
    "/api/scratchpad/notes",
    "/api/codex/profiles",
    "/api/codex-admin",
    "/api/dashboard/deploy",
    "/api/docs/deploy",
})

_READ_ONLY_SINGLE_SEGMENT_PREFIXES = (
    "/api/apps/",
    "/api/launches/",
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
            return bool(rest) and "/" not in rest
    if path.startswith("/api/sandboxes/") and path.endswith("/t3-links"):
        middle = path[len("/api/sandboxes/") : -len("/t3-links")]
        return bool(middle) and "/" not in middle
    return False


class MaintenanceMiddleware:
    """Hold admission through state-mutating ASGI responses, including streaming."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, reply):
        if (
            scope["type"] != "http"
            or not enabled()
            or is_read_only_http_request(scope.get("method", "GET"), scope["path"])
        ):
            return await self.app(scope, receive, reply)
        import asyncio
        try:
            ticket = await asyncio.to_thread(reserve, f"HTTP {scope['method']} {scope['path']}")
        except Exception:
            response = JSONResponse({"detail": "Factory Backend is undergoing maintenance; retry shortly."},
                                    status_code=503, headers={"Retry-After": "30"})
            return await response(scope, receive, reply)
        ctx = _current.set(ticket)
        try:
            await self.app(scope, receive, reply)
        finally:
            _current.reset(ctx)
            await asyncio.to_thread(send, "release", ticket)
