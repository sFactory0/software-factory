"""HTTP boundary for the authenticated Issue workspace and verification sessions."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field

from sandbox._route_helpers import authorize_dashboard, invoke_route

from ._action_routes import create_action_router
from ._models import (
    ImplementationBlocked,
    InvalidModel,
    IssueAccessDenied,
    IssueDetail,
    IssueNotFound,
    IssueUnavailable,
    ReceiptNotFound,
    SessionConflict,
    SessionNotFound,
    SessionProgress,
    VerificationSession,
)


class SessionBody(BaseModel):
    repo: str = Field(min_length=1, max_length=200)
    number: int = Field(ge=1)
    model: dict[str, Any]


class AnswerItem(BaseModel):
    question_id: str = Field(min_length=1, max_length=200)
    mode: Literal["yes", "custom"]
    custom_answer: str | None = Field(default=None, max_length=4000)


class AnswersBody(BaseModel):
    round: int = Field(ge=1)
    answers: list[AnswerItem] = Field(default_factory=list, max_length=50)


class QuestionBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ImplementBody(BaseModel):
    orchestrator: dict[str, Any]
    subagent: dict[str, Any]
    brief: str | None = Field(default=None, max_length=20000)


def create_router(
    service_getter: Callable, *, management_permission: Callable | None
) -> APIRouter:
    router = APIRouter()

    def authorized(request: Request) -> None:
        authorize_dashboard(request, management_permission)

    def invoke(fn):
        return invoke_route(
            fn,
            (
                (IssueAccessDenied, 403, str),
                (IssueNotFound, 404, str),
                (SessionNotFound, 404, str),
                (ReceiptNotFound, 404, str),
                (ImplementationBlocked, 409, str),
                (SessionConflict, 409, str),
                (InvalidModel, 400, str),
                (IssueUnavailable, 502, str),
                (ValueError, 400, str),
                (RuntimeError, 502, str),
            ),
        )

    @router.get("/api/issue-workspace/issue", response_model=IssueDetail)
    def get_issue(
        request: Request,
        response: Response,
        repo: str = Query(min_length=1, max_length=200),
        number: int = Query(ge=1),
    ):
        authorized(request)
        detail = invoke(lambda: service_getter().issue(repo, number))
        response.headers["Cache-Control"] = "no-store"
        return detail

    @router.post("/api/issue-workspace/sessions", response_model=VerificationSession)
    def start_session(request: Request, response: Response, payload: SessionBody):
        authorized(request)
        session = invoke(
            lambda: service_getter().start_session(
                payload.repo, payload.number, payload.model
            )
        )
        response.headers["Cache-Control"] = "no-store"
        return session

    @router.get(
        "/api/issue-workspace/sessions", response_model=VerificationSession | None
    )
    def active_session(
        request: Request,
        response: Response,
        repo: str = Query(min_length=1, max_length=200),
        number: int = Query(ge=1),
    ):
        authorized(request)
        session = invoke(lambda: service_getter().active_session(repo, number))
        response.headers["Cache-Control"] = "no-store"
        return session

    @router.get(
        "/api/issue-workspace/sessions/{session_id}/progress",
        response_model=SessionProgress,
    )
    def session_progress(request: Request, response: Response, session_id: str):
        authorized(request)
        progress = invoke(lambda: service_getter().progress(session_id))
        response.headers["Cache-Control"] = "no-store"
        return progress

    @router.post(
        "/api/issue-workspace/sessions/{session_id}/answers",
        response_model=VerificationSession,
    )
    def submit_answers(
        request: Request,
        response: Response,
        session_id: str,
        payload: AnswersBody,
    ):
        authorized(request)
        session = invoke(
            lambda: service_getter().answer_round(
                session_id,
                payload.round,
                [item.model_dump() for item in payload.answers],
            )
        )
        response.headers["Cache-Control"] = "no-store"
        return session

    @router.post(
        "/api/issue-workspace/sessions/{session_id}/questions",
        response_model=VerificationSession,
    )
    def ask_question(
        request: Request,
        response: Response,
        session_id: str,
        payload: QuestionBody,
    ):
        authorized(request)
        session = invoke(
            lambda: service_getter().ask_question(session_id, payload.text)
        )
        response.headers["Cache-Control"] = "no-store"
        return session

    @router.post(
        "/api/issue-workspace/sessions/{session_id}/implement",
        response_model=SessionProgress,
    )
    def implement_session(
        request: Request,
        response: Response,
        session_id: str,
        payload: ImplementBody,
    ):
        authorized(request)
        progress = invoke(
            lambda: service_getter().implement(
                session_id,
                payload.orchestrator,
                payload.subagent,
                payload.brief,
            )
        )
        response.headers["Cache-Control"] = "no-store"
        return progress

    @router.post(
        "/api/issue-workspace/sessions/{session_id}/restart",
        response_model=VerificationSession,
    )
    def restart_session(request: Request, response: Response, session_id: str):
        authorized(request)
        session = invoke(lambda: service_getter().restart_session(session_id))
        response.headers["Cache-Control"] = "no-store"
        return session

    @router.get(
        "/api/issue-workspace/sessions/{session_id}",
        response_model=VerificationSession,
    )
    def session_detail(request: Request, response: Response, session_id: str):
        authorized(request)
        session = invoke(lambda: service_getter().session(session_id))
        response.headers["Cache-Control"] = "no-store"
        return session

    router.include_router(
        create_action_router(service_getter, authorized=authorized, invoke=invoke)
    )
    return router
