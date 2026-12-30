"""REST routes for Provider accounts, Sign-ins, login attempts and eligibility.

Every response is a public view. No route returns a blob, a token, an attempt secret or key text.
Errors map as follows: KeyError to 404, ValueError to 400, RuntimeError to 409.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Callable, Iterator

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ._flows import flow_for as default_flow_for
from ._service import SignIns, sign_ins
from ._views import providers

NOT_FOUND = "Not found"


class CreateBody(BaseModel):
    provider: str
    name: str


class NameBody(BaseModel):
    name: str


class CodeBody(BaseModel):
    code: str


class KeyBody(BaseModel):
    key: str


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except KeyError:
        raise HTTPException(404, NOT_FOUND) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None


def create_router(service: SignIns | Callable[[], SignIns] | None = None, *,
                  flow_for: Callable[[str], object] = default_flow_for,
                  before_read: Callable[[], None] | None = None) -> APIRouter:
    """The router over a service, a service getter, or (by default) the process service.

    ``before_read`` is an optional host hook that runs before the account and eligibility reads.
    It is never given a request.
    """
    def settle_before_read() -> None:
        if before_read is not None:
            before_read()

    if service is None:
        get = sign_ins
    elif isinstance(service, SignIns):
        def get() -> SignIns:
            return service
    else:
        get = service

    def flow_of(sign_in_id: str):
        signs = get()
        context = signs.sign_in(sign_in_id)
        return signs, flow_for(context["provider"]), context

    router = APIRouter(prefix="/api", tags=["Sign-ins"])

    @router.get("/sign-in-accounts")
    def list_accounts(provider: str | None = None):
        settle_before_read()
        with _errors():
            return {"accounts": get().accounts(provider), "providers": providers()}

    @router.post("/sign-in-accounts", status_code=201)
    def create_account(body: CreateBody):
        with _errors():
            return get().create_account(body.provider, body.name)

    @router.patch("/sign-in-accounts/{account_id}")
    def rename_account(account_id: str, body: NameBody):
        with _errors():
            return get().rename_account(account_id, body.name)

    @router.post("/sign-in-accounts/{account_id}/primary")
    def set_primary(account_id: str):
        with _errors():
            return get().set_primary(account_id)

    @router.delete("/sign-in-accounts/{account_id}")
    def remove_account(account_id: str):
        with _errors():
            return get().remove_account(account_id)

    @router.post("/sign-in-accounts/{account_id}/sign-ins")
    def add_sign_in(account_id: str):
        with _errors():
            return get().add_sign_in(account_id)

    @router.patch("/sign-in-accounts/sign-ins/{sign_in_id}")
    def rename_sign_in(sign_in_id: str, body: NameBody):
        with _errors():
            return get().rename_sign_in(sign_in_id, body.name)

    @router.delete("/sign-in-accounts/sign-ins/{sign_in_id}")
    def remove_sign_in(sign_in_id: str):
        with _errors():
            return get().remove_sign_in(sign_in_id)

    @router.post("/sign-in-accounts/sign-ins/{sign_in_id}/login", status_code=202)
    def begin_login(sign_in_id: str):
        with _errors():
            signs, flow, context = flow_of(sign_in_id)
            return flow.begin(signs, context)

    @router.get("/sign-in-accounts/sign-ins/{sign_in_id}/login")
    def poll_login(sign_in_id: str):
        with _errors():
            signs, flow, context = flow_of(sign_in_id)
            return {"attempt": flow.poll(signs, context)}

    @router.post("/sign-in-accounts/sign-ins/{sign_in_id}/login/code")
    def submit_code(sign_in_id: str, body: CodeBody):
        with _errors():
            signs, flow, context = flow_of(sign_in_id)
            return {"attempt": flow.submit_code(signs, context, body.code)}

    @router.delete("/sign-in-accounts/sign-ins/{sign_in_id}/login")
    def cancel_login(sign_in_id: str):
        with _errors():
            signs, flow, context = flow_of(sign_in_id)
            return {"attempt": flow.cancel(signs, context)}

    @router.put("/sign-in-accounts/sign-ins/{sign_in_id}/credentials")
    def set_key(sign_in_id: str, body: KeyBody):
        with _errors():
            signs = get()
            context = signs.sign_in(sign_in_id)
            if context["provider"] != "opencode":
                raise ValueError("This Provider signs in through its login flow")
            key = body.key.strip()
            if not key:
                raise ValueError("Enter the OpenCode Go API key")
            flow = flow_for("opencode")
            writer = getattr(flow, "set_key", None)
            if writer is None:
                raise ValueError("This Provider has no key entry")
            return writer(signs, context, key)

    @router.post("/sign-in-accounts/sign-ins/{sign_in_id}/check")
    def check(sign_in_id: str):
        with _errors():
            signs, flow, context = flow_of(sign_in_id)
            flow.check(signs, context)
            return signs.account(context["account_id"])

    @router.post("/sign-in-accounts/sign-ins/{sign_in_id}/recover")
    def recover(sign_in_id: str):
        with _errors():
            return get().recover(sign_in_id)

    @router.get("/sign-ins/eligibility")
    def eligibility(provider: str):
        settle_before_read()
        with _errors():
            return {"sign_ins": get().eligibility(provider)}

    @router.api_route("/sign-in-accounts/{unmatched:path}", methods=["POST"], include_in_schema=False)
    def unmatched_account_post(unmatched: str):
        raise HTTPException(404, NOT_FOUND)

    return router
