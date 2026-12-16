"""FastAPI app for the local Official Release onboarding wizard."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict

from ._page import ONBOARDING_HTML
from ._service import OnboardingConflict, OnboardingService

_NO_STORE = {"Cache-Control": "no-store"}


class DraftBody(BaseModel):
    model_config = ConfigDict(extra="allow")


def create_onboarding_app(service: OnboardingService | None = None) -> FastAPI:
    onboarding = service or OnboardingService()
    app = FastAPI(title="Software Factory Official Release Onboarding")

    @app.get("/", response_class=HTMLResponse)
    def page():
        return HTMLResponse(ONBOARDING_HTML, headers=_NO_STORE)

    @app.get("/api/onboarding/state")
    def state():
        return JSONResponse(onboarding.status(), headers=_NO_STORE)

    @app.get("/api/onboarding/releases")
    def releases():
        try:
            return JSONResponse({"releases": onboarding.list_releases()}, headers=_NO_STORE)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(503, f"Official Releases could not be loaded: {exc}") from None

    @app.api_route("/api/onboarding/draft", methods=["PUT", "POST"])
    def update_draft(body: dict[str, Any]):
        try:
            return JSONResponse(onboarding.update_draft(body), headers=_NO_STORE)
        except OnboardingConflict as exc:
            raise HTTPException(409, str(exc), headers=_NO_STORE) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc), headers=_NO_STORE) from None

    @app.post("/api/onboarding/install", status_code=202)
    def install():
        try:
            return JSONResponse(onboarding.start_install(), status_code=202, headers=_NO_STORE)
        except OnboardingConflict as exc:
            raise HTTPException(409, str(exc), headers=_NO_STORE) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc), headers=_NO_STORE) from None

    @app.post("/api/onboarding/reset")
    def reset():
        try:
            return JSONResponse(onboarding.reset(), headers=_NO_STORE)
        except OnboardingConflict as exc:
            raise HTTPException(409, str(exc), headers=_NO_STORE) from None

    return app
