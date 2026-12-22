"""Factory Backend routes for exchanging and refreshing Agent Sessions (ADR 0232)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from sandbox._auth import agent_session, agent_session_token
from sandbox._route_helpers import no_cache as _no_cache

from ._store import (
    AgentSessionError,
    default_agent_session_store,
)

router = APIRouter(
    prefix="/api/agent-session",
    tags=["agent-session"],
    dependencies=[Depends(_no_cache)],
)


class ExchangeBody(BaseModel):
    # Loosely typed so validation errors never echo a one-time login code.
    code: Any = None


class ExchangeResponse(BaseModel):
    token: str
    workflow_id: str
    expires_at: int
    workflow_deadline: int


class SessionResponse(BaseModel):
    valid: bool = True
    expires_at: int
    workflow_deadline: int


def _store():
    return default_agent_session_store()


def _invalid(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/exchange", response_model=ExchangeResponse)
def exchange_session(body: ExchangeBody, response: Response) -> ExchangeResponse:
    """Exchange a one-time login code for a 30-minute browser session."""
    response.headers["Cache-Control"] = "no-store"
    code = body.code
    if not isinstance(code, str) or not code.strip() or len(code) > 512:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Send the Agent Session login code.",
            headers={"Cache-Control": "no-store"},
        )
    try:
        exchanged = _store().exchange(code)
    except AgentSessionError as exc:
        raise _invalid(str(exc)) from None
    return ExchangeResponse(
        token=exchanged.token,
        workflow_id=exchanged.workflow_id,
        expires_at=int(exchanged.expires_at),
        workflow_deadline=int(exchanged.workflow_deadline),
    )


@router.get("/validate", response_model=SessionResponse)
def validate_session(request: Request, response: Response) -> SessionResponse:
    """Confirm that this request's Agent Session is still active."""
    response.headers["Cache-Control"] = "no-store"
    current = agent_session(request)
    if current is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An Agent Session credential is required.",
        )
    return SessionResponse(
        expires_at=int(current.expires_at),
        workflow_deadline=int(current.workflow_deadline),
    )


@router.post("/refresh", response_model=SessionResponse)
def refresh_session(request: Request, response: Response) -> SessionResponse:
    """Extend the presented session by 30 minutes within its workflow deadline."""
    response.headers["Cache-Control"] = "no-store"
    token = agent_session_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An Agent Session credential is required.",
            headers={"Cache-Control": "no-store"},
        )
    try:
        refreshed = _store().refresh(token)
    except AgentSessionError as exc:
        raise _invalid(str(exc)) from None
    return SessionResponse(
        expires_at=int(refreshed.expires_at),
        workflow_deadline=int(refreshed.workflow_deadline),
    )
