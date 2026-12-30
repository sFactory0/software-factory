"""CLI Sign-in routes: lease before create, stage after bind, and settle on release.

Authenticated like the other admin routes. Responses carry names, account rows and lease tokens, never blobs.
Errors map as the Sign-in routes do: KeyError to 404, ValueError to 400, RuntimeError (state conflicts) to 409.
A selected account that cannot be leased maps to 409 with the ``sign_in_unavailable`` body.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from sandbox._auth import check_authentication
from sandbox.sign_ins import SelectedAccountUnavailable

from ._service import ModalSignInsService, unavailable_detail

logger = logging.getLogger(__name__)


class LaunchBody(BaseModel):
    modal_profile: str | None = None
    sandbox_name: str
    app_name: str
    sign_ins: dict[str, str | list[str]] | None = None


class BindBody(BaseModel):
    sandbox_name: str
    sandbox_id: str
    modal_profile: str | None = None
    stage_token: str | None = None
    from_snapshot: bool = False
    provider_leases: list[dict[str, Any]] = Field(default_factory=list)


class ReleaseBody(BaseModel):
    sandbox_name: str | None = None
    sandbox_id: str | None = None
    modal_profile: str | None = None


class TerminateBody(BaseModel):
    sandbox_id: str
    modal_profile: str | None = None


def _service() -> ModalSignInsService:
    return ModalSignInsService()


def _run(call: Callable[[ModalSignInsService], Any]) -> Any:
    try:
        return call(_service())
    except SelectedAccountUnavailable as exc:
        raise HTTPException(409, detail=unavailable_detail(exc)) from None
    except KeyError:
        raise HTTPException(404, "Not found") from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None
    except Exception:  # noqa: BLE001 - an outage fails closed; its detail stays in the log
        logger.exception("Sign-in coordination is unavailable")
        raise HTTPException(503, "Sign-in coordination is unavailable. Try again.") from None


def create_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(check_authentication)])

    @router.post("/api/sign-ins/sandbox/launch")
    def launch_sandbox(body: LaunchBody) -> dict[str, Any]:
        return _run(lambda service: service.claim_for_cli(body.model_dump()))

    @router.post("/api/sign-ins/sandbox/{token}/bind")
    def bind_sandbox(token: str, body: BindBody) -> dict[str, Any]:
        return {"bound": _run(lambda service: service.bind(token, body.model_dump()))}

    @router.post("/api/sign-ins/sandbox/{token}/release")
    def release_sandbox(token: str, body: ReleaseBody) -> dict[str, Any]:
        return {"result": _run(lambda service: service.release(token, body.model_dump())),
                "sandbox": body.sandbox_name}

    @router.post("/api/sign-ins/sandbox/terminate")
    def terminate_sandbox(body: TerminateBody) -> dict[str, Any]:
        return _run(lambda service: service.terminate(body.model_dump()))

    return router
