"""Tracked Modal launches and their Dashboard routes."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import StreamingResponse

from sandbox import _outcomes, t3_connect
from sandbox.core import LaunchRequest
from sandbox.deployments._admission import start_background

from . import _store

router = APIRouter(prefix="/api/modal-launches", tags=["modal"])
_NO_STORE = {"Cache-Control": "no-store"}
_LAUNCH_API = "/api/modal-launches"
KEEPALIVE_SECONDS = 15.0
POLL_SECONDS = 0.5
STREAM_TIMEOUT_SECONDS = 3600.0


def _auto_link_launch(response: Any, *, enabled: bool, profile: str | None, log_cb) -> Any:
    return t3_connect.auto_link_launch(response, enabled=enabled, profile=profile, log_cb=log_cb)


def start(
    store,
    req: LaunchRequest,
    *,
    launch_id: str | None = None,
    profile: str | None = None,
    t3_connect: bool = False,
) -> str:
    """Create the durable record and begin one tracked Modal launch."""
    launch_id = (launch_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", launch_id):
        launch_id = uuid4().hex
    if _store.get(store, launch_id) is not None:
        return launch_id
    record = _store.ModalLaunchRecord(launch_id=launch_id, profile=profile)
    if not _store.create_if_absent(store, record):
        return launch_id
    recorder = _store.LaunchRecorder(store, launch_id)

    def run() -> None:
        recorder.phase("launching", "Launching sandbox")
        try:
            response = _outcomes.launch(req, profile=profile, log_cb=recorder.log, origin="sandboxes")
            recorder.phase("finalizing", "Finalizing launch")
            response = _auto_link_launch(
                response,
                enabled=bool(t3_connect) and req.backend == "modal",
                profile=profile,
                log_cb=recorder.log,
            )
            recorder.succeed(response)
        except HTTPException as exc:
            detail = exc.detail
            if isinstance(detail, dict):
                recorder.fail(str(detail.get("message") or detail), error_detail=detail)
            else:
                text = str(detail)
                recorder.fail(text, error_detail=text)
        except Exception as exc:  # noqa: BLE001
            recorder.fail(f"Failed to launch sandbox: {exc}")

    try:
        start_background(run, f"Modal launch {launch_id[:8]}")
    except Exception:
        _store.update(
            store,
            launch_id,
            status="failed",
            phase="failed",
            label="Launch failed",
            error="The Factory Backend could not start the launch worker.",
            error_detail=None,
        )
        raise
    return launch_id


def get(store, launch_id: str) -> dict[str, Any]:
    record = _store.get(store, launch_id)
    if record is None:
        raise HTTPException(404, "This launch is no longer available.", headers=_NO_STORE)
    return record.model_dump()


def active(store) -> dict[str, Any]:
    return {"launches": [record.model_dump() for record in _store.active(store)]}


def events(store, launch_id: str) -> StreamingResponse:
    return StreamingResponse(
        event_lines(store, launch_id),
        media_type="text/event-stream",
        headers=_NO_STORE,
    )


def event_lines(store, launch_id: str) -> Iterator[str]:
    """SSE lines for one launch, replaying its transcript before following it."""
    yield from _event_stream(store, launch_id)


def _event_stream(store, launch_id: str) -> Iterator[str]:
    yield _event("started", launch_id=launch_id, launch_api=_LAUNCH_API)
    index = 0
    deadline = time.monotonic() + STREAM_TIMEOUT_SECONDS
    last_keepalive = time.monotonic()
    while time.monotonic() < deadline:
        record = _store.get(store, launch_id)
        if record is None:
            yield _event("error", detail="This launch is no longer available.")
            return
        if len(record.logs) < index:
            index = 0
        if len(record.logs) > index:
            for line in record.logs[index:]:
                yield _event("log", message=line)
            index = len(record.logs)
        if time.monotonic() - last_keepalive >= KEEPALIVE_SECONDS:
            yield ": keepalive\n\n"
            last_keepalive = time.monotonic()
        if record.status == "ready":
            yield _event("done", response=record.response)
            return
        if record.status == "failed":
            detail = (
                record.error_detail
                if record.error_detail is not None
                else record.error or "The Modal launch failed."
            )
            yield _event("error", detail=detail)
            return
        time.sleep(POLL_SECONDS)
    yield _event("error", detail="The launch stream timed out. Reopen the launch to see its latest state.")


def _event(kind: str, **fields: Any) -> str:
    return f"data: {json.dumps({'type': kind, **fields})}\n\n"


@router.get("/active")
def list_active_launches(response: Response):
    from sandbox.apps._store import get_default_store

    response.headers["Cache-Control"] = "no-store"
    return active(get_default_store())


@router.get("/{launch_id}")
def get_launch(launch_id: str, response: Response):
    from sandbox.apps._store import get_default_store

    response.headers["Cache-Control"] = "no-store"
    return get(get_default_store(), launch_id)


@router.get("/{launch_id}/stream")
def stream_launch(launch_id: str):
    from sandbox.apps._store import get_default_store

    return events(get_default_store(), launch_id)
