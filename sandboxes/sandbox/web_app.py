"""FastAPI application assembly for the Factory Backend, separated from `web.py` for its line budget."""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from sandbox._auth import check_authentication
from sandbox.automations import create_router as create_automations_router
from sandbox.deployments._admission import MaintenanceMiddleware
from sandbox.drive_backup import create_router as create_drive_backup_router
from sandbox.issue_workspace import create_router as create_issue_workspace_router


def create_app(
    *, lifespan: Any | None = None, web_module: Any | None = None
) -> FastAPI:
    """Constructs the Factory Backend FastAPI application with maintenance middleware and host routes."""
    if web_module is None:
        from sandbox import web as web_module
    app_instance = FastAPI(
        title="Factory Backend",
        description="Web UI and REST API for managing Modal sandboxes, snapshots, and Factory Apps.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app_instance.include_router(web_module.host_router)
    app_instance.include_router(web_module.router)
    # Trusted-device delivery authenticates with its own short-lived or device-bound Bearer token;
    # Caddy routes /api/device-access/* straight to this backend, so it must not inherit Basic Auth.
    from sandbox.trusted_devices import device_router as trusted_device_router

    app_instance.include_router(trusted_device_router)
    # A launch capability authenticates the sandbox's Git credential helper; it has no Basic login.
    from sandbox.github_app._routes import device_router as github_app_device_router

    app_instance.include_router(github_app_device_router)
    # Automation registration owns request-aware dashboard/scoped auth and must
    # not inherit the global dashboard Basic-auth dependency.
    app_instance.include_router(
        create_automations_router(
            web_module._automation_service, management_permission=check_authentication
        )
    )
    app_instance.include_router(
        create_issue_workspace_router(
            web_module._issue_workspace_service, management_permission=check_authentication
        )
    )
    # T3 usage sync routes accept only writer-scoped Bearer tokens; management endpoints use Basic Auth.
    from sandbox.t3_usage import create_router as create_t3_usage_router

    app_instance.include_router(
        create_t3_usage_router(management_permission=check_authentication)
    )
    # Drive backup and restore: management routes use Basic Auth; Google's callback uses its one-time OAuth state.
    app_instance.include_router(
        create_drive_backup_router(management_permission=check_authentication)
    )
    from sandbox.github_app._client import GitHubAppError

    @app_instance.exception_handler(GitHubAppError)
    async def _github_connection_error(_request, exc: GitHubAppError):
        code = exc.status if exc.status in (400, 401, 403, 404, 409, 422) else (
            503 if exc.status is None else 400
        )
        return JSONResponse({"detail": str(exc)}, status_code=code, headers={"Cache-Control": "no-store"})

    app_instance.add_middleware(MaintenanceMiddleware)
    origins = dashboard_origins()
    if origins:
        app_instance.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Accept"],
            expose_headers=["Content-Disposition", "Content-Type"],
            max_age=600,
        )
    return app_instance


def dashboard_origins() -> list[str]:
    """Browser origins allowed to call the host API directly for bulk transfers.

    Only exact origins are listed. Vercel preview deployments must be named explicitly
    in ``FACTORY_DASHBOARD_ORIGINS``; they never receive a wildcard grant.
    """
    explicit = [item.strip().rstrip("/") for item in os.environ.get("FACTORY_DASHBOARD_ORIGINS", "").split(",")]
    origins = [item for item in explicit if item.startswith(("https://", "http://"))]
    base = (os.environ.get("APPS_BASE_DOMAIN") or "").strip().lower().strip(".")
    if base:
        origins.extend(f"https://{prefix}{base}" for prefix in ("", "deploy.", "staging."))
    result: list[str] = []
    for origin in origins:
        if origin and origin not in result:
            result.append(origin)
    return result
