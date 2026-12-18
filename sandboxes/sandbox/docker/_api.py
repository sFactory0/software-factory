"""Tracked Docker Cloud launches and their Dashboard routes (ADR 0210)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from sandbox.core import LaunchRequest
from sandbox.deployments._admission import start_background

from . import _cancel, _control, _launch, _launch_store

router = APIRouter(prefix="/api/docker-launches", tags=["docker"])
_NO_STORE = {"Cache-Control": "no-store"}
_LAUNCH_API = "/api/docker-launches"


def start(store, req: LaunchRequest, *, launch_id: str | None = None, t3_connect: bool = False) -> str:
    """Create the durable record and begin one tracked Docker Cloud launch.

    ``t3_connect`` asks for a T3 Connect link once the sandbox runs, as a Sandboxes-section launch does (ADR 0114).
    """
    import re

    launch_id = (launch_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", launch_id):
        launch_id = uuid4().hex
    if _launch_store.get(store, launch_id) is not None:
        raise HTTPException(409, "This launch was already submitted.", headers=_NO_STORE)
    record = _launch_store.DockerLaunchRecord(launch_id=launch_id)
    _launch_store.create(store, record)
    control = _control.register(launch_id)
    recorder = _launch_store.LaunchRecorder(store, launch_id)

    def run() -> None:
        try:
            running = _launch.launch(
                req,
                store=store,
                launch_id=launch_id,
                recorder=recorder,
                control=control,
                defer_success=True,
            )
            _record_features(req, running.response, recorder.log)
            _auto_link(running.response, enabled=t3_connect, log=recorder.log)
            recorder.succeed(running.response)
        except _launch.DockerCancelled:
            pass
        except Exception as exc:  # noqa: BLE001
            recorder.fail(str(exc))
        finally:
            _control.unregister(launch_id)

    try:
        start_background(run, f"Docker launch {launch_id[:8]}")
    except Exception:
        _control.unregister(launch_id)
        _launch_store.update(
            store,
            launch_id,
            status="failed",
            phase="failed",
            label="Launch failed",
            error="The Factory Backend could not start the launch worker.",
        )
        raise
    return launch_id


def get(store, launch_id: str) -> dict[str, Any]:
    record = _launch_store.get(store, launch_id)
    if record is None:
        raise HTTPException(404, "This launch is no longer available.", headers=_NO_STORE)
    return record.model_dump()


def active(store) -> dict[str, Any]:
    return {"launches": [record.model_dump() for record in _launch_store.active(store)]}


def cancel(store, launch_id: str) -> dict[str, Any]:
    try:
        record = _cancel.request(store, launch_id)
    except _cancel.CancelError as exc:
        raise HTTPException(exc.status_code, str(exc), headers=_NO_STORE) from None
    return record.model_dump()


def events(store, launch_id: str) -> StreamingResponse:
    return StreamingResponse(event_lines(store, launch_id), media_type="text/event-stream", headers=_NO_STORE)


def event_lines(store, launch_id: str) -> Iterator[str]:
    """SSE lines for one launch, replaying its transcript before following it."""
    yield from _event_stream(store, launch_id)


def _event_stream(store, launch_id: str) -> Iterator[str]:
    yield _event("started", launch_id=launch_id, launch_api=_LAUNCH_API)
    index = 0
    deadline = time.monotonic() + 3600
    last_keepalive = time.monotonic()
    while time.monotonic() < deadline:
        record = _launch_store.get(store, launch_id)
        if record is None:
            yield _event("error", detail="This launch is no longer available.")
            return
        if len(record.logs) < index:
            index = 0
        if len(record.logs) > index:
            for line in record.logs[index:]:
                yield _event("log", message=line)
            index = len(record.logs)
        if record.status == "ready":
            yield _event("done", response=record.response)
            return
        if record.status == "failed":
            yield _event("error", detail=record.error or "The Docker Cloud launch failed.")
            return
        if record.status == "cancelled":
            yield _event("cancelled", detail=record.error or "Launch cancelled.")
            return
        if record.status == "cleanup_pending":
            yield _event("cleanup_pending", detail=record.error or "Cancellation requested; cleanup is pending on Docker Cloud.")
            return
        if time.monotonic() - last_keepalive >= 15:
            yield ": keepalive\n\n"
            last_keepalive = time.monotonic()
        time.sleep(0.5)
    yield _event("error", detail="The launch stream timed out. Reopen the launch to see its latest state.")


def _event(kind: str, **fields: Any) -> str:
    return f"data: {json.dumps({'type': kind, **fields})}\n\n"


def _auto_link(response, *, enabled: bool, log) -> None:
    """Request the launch's T3 Connect link; a Docker Cloud sandbox is recorded with no Modal Profile."""
    from sandbox.t3_connect import auto_link_launch

    auto_link_launch(response, enabled=enabled, profile=None, log_cb=log, backend="docker")


def _record_features(req: LaunchRequest, response, log) -> None:
    try:
        from sandbox._outcomes import _record_features as record

        record(req, response, profile=None, origin="sandboxes", log_cb=log)
    except Exception:  # noqa: BLE001, S110 - the sandbox is running; features are a separate record
        pass


@router.get("/active")
def list_active_launches():
    from sandbox.apps._store import get_default_store

    return active(get_default_store())


@router.get("/{launch_id}")
def get_launch(launch_id: str):
    from sandbox.apps._store import get_default_store

    return get(get_default_store(), launch_id)


@router.get("/{launch_id}/stream")
def stream_launch(launch_id: str):
    from sandbox.apps._store import get_default_store

    return events(get_default_store(), launch_id)


@router.post("/{launch_id}/cancel")
def cancel_launch(launch_id: str):
    from sandbox.apps._store import get_default_store

    return cancel(get_default_store(), launch_id)
