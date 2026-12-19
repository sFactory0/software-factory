"""Sign-in volume routes: the Modal import, the CLI launch transport, and the working-copy status read.

Authenticated like the other admin routes. Responses carry names, slots, counts and lease tokens, never blobs.
Errors map as the Sign-in routes do: KeyError to 404, ValueError to 400, RuntimeError (state conflicts) to 409. A selected
account that cannot be leased maps to 409 with the ``sign_in_unavailable`` body (``unavailable_detail``).
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from sandbox._auth import check_authentication
from sandbox.sign_ins import SelectedAccountUnavailable, sign_ins

from ._modal import ModalAdapter
from ._service import WorkingCopies

logger = logging.getLogger(__name__)


class LaunchBody(BaseModel):
    modal_profile: str | None = None
    sandbox_name: str
    app_name: str
    sign_ins: dict[str, str | list[str]] | None = None


class BindBody(BaseModel):
    sandbox_name: str
    sandbox_id: str


class ReleaseBody(BaseModel):
    sandbox_name: str | None = None


def _service() -> WorkingCopies:
    return WorkingCopies(sign_ins(), ModalAdapter())


def unavailable_detail(exc: SelectedAccountUnavailable) -> dict[str, Any]:
    """The ``detail`` of the 409 for a selected account that cannot be leased (see ``SelectedAccountUnavailable.detail``)."""
    return exc.detail()


def _run(call: Callable[[WorkingCopies], Any]) -> Any:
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
        logger.exception("Sign-in working copies are unavailable")
        raise HTTPException(503, "Sign-in working copies are unavailable. Try again.") from None


def create_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(check_authentication)])

    @router.post("/api/sign-in-accounts/import-modal-volumes")
    def import_modal_volumes() -> dict[str, Any]:
        return _run(lambda service: service.import_logins())

    @router.post("/api/sign-ins/sandbox/launch")
    def launch_sandbox(body: LaunchBody) -> dict[str, Any]:
        return _run(lambda service: service.claim_for_cli(body.model_dump()))

    @router.post("/api/sign-ins/sandbox/{token}/bind")
    def bind_sandbox(token: str, body: BindBody) -> dict[str, Any]:
        return {"bound": _run(lambda service: service.bind(token, body.sandbox_name, body.sandbox_id))}

    @router.post("/api/sign-ins/sandbox/{token}/release")
    def release_sandbox(token: str, body: ReleaseBody) -> dict[str, Any]:
        return {"result": _run(lambda service: service.release(token)), "sandbox": body.sandbox_name}

    @router.get("/api/sign-ins/sandbox/status")
    def sandbox_status() -> dict[str, Any]:
        return {"copies": _run(lambda service: service.status())}

    return router
