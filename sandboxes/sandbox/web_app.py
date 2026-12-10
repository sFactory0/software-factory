"""FastAPI application assembly for the Factory Backend, separated from `web.py` for its line budget."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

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
    app_instance.include_router(web_module.codex_router)
    app_instance.include_router(web_module.claude_router)
    app_instance.add_middleware(MaintenanceMiddleware)
    return app_instance
