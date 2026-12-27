"""Authenticated Factory Dashboard routes for T3 Connect management."""

from typing import Callable

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, StrictBool

from sandbox.sandbox_backend import sandbox_backend

from . import _service


class LinkRequest(BaseModel):
    enabled: StrictBool
    profile: str | None = None


def _set_docker_link(store, sandbox_id: str, payload: LinkRequest) -> dict:
    """Request or remove a Docker Cloud sandbox's link. It has no Modal Profile, and it is linked only while running."""
    from ._docker_sandbox import DockerSandboxAdapter
    from ._sandbox import SandboxAccessError

    if payload.profile is not None:
        raise HTTPException(status_code=400, detail="Docker Cloud sandboxes have no Modal Profile.")
    if payload.enabled:
        try:
            running = DockerSandboxAdapter().is_running(sandbox_id)
        except SandboxAccessError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if not running:
            raise HTTPException(status_code=409, detail="Sandbox is not running.")
    return _service.request_link(store, sandbox_id, None, payload.enabled, None)


def create_router(store_getter: Callable | None = None, *, management_permission: Callable | None = None, protocol_factory: Callable | None = None, adapter_factory: Callable | None = None) -> APIRouter:
    """Build routes; enclosing web router supplies Basic Auth, this rejects Codex bearer auth."""
    from sandbox.apps import get_default_store

    router = APIRouter(tags=["t3-connect"])
    get_store = store_getter or get_default_store
    def protocol(): return protocol_factory() if protocol_factory else None

    def authorize(request: Request) -> None:
        if request.headers.get("authorization", "").lower().startswith("bearer "):
            raise HTTPException(status_code=403, detail="T3 Connect management requires dashboard authentication.")
        if management_permission is not None:
            try:
                allowed = management_permission(request)
            except Exception:
                allowed = False
            if not allowed:
                raise HTTPException(status_code=403, detail="T3 Connect management is not permitted.")

    def execute(request: Request, fn, *args):
        authorize(request)
        try:
            return fn(get_store(), *args)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/api/t3-connect")
    def get_status(request: Request):
        return execute(request, _service.status)

    @router.get("/api/t3-connect/devices")
    def devices(request: Request):
        authorize(request)
        from . import _devices
        try: return _devices.list_devices(get_store(), protocol=protocol())
        except _devices.DeviceAccessError as exc: raise HTTPException(status_code=exc.status, detail=str(exc)) from exc

    @router.delete("/api/t3-connect/devices/{environment_id}")
    def remove_device(environment_id: str, request: Request):
        authorize(request)
        from . import _devices
        try: return _devices.remove_device(get_store(), environment_id, protocol=protocol(), adapter=adapter_factory() if adapter_factory else None)
        except _devices.DeviceAccessError as exc: raise HTTPException(status_code=exc.status, detail=str(exc)) from exc

    @router.post("/api/t3-connect/login")
    def login(request: Request):
        return execute(request, _service.begin_login)

    @router.delete("/api/t3-connect/login")
    def cancel(request: Request):
        return execute(request, _service.cancel_login)

    @router.post("/api/t3-connect/disconnect")
    def disconnect(request: Request):
        return execute(request, _service.disconnect)

    @router.post("/api/sandboxes/{sandbox_id}/t3-connect")
    def set_link(sandbox_id: str, payload: LinkRequest, request: Request):
        authorize(request)
        if payload.profile == "all":
            raise HTTPException(status_code=400, detail="A specific owning profile is required.")
        try:
            if sandbox_backend(get_store(), sandbox_id) == "docker":
                return _set_docker_link(get_store(), sandbox_id, payload)
            from sandbox.lifecycle import lookup_sandbox
            from sandbox.profiles import get_active_profile_name, load_profiles_config
            from ._profiles import resolve_link_profile
            configured = load_profiles_config()
            profile = resolve_link_profile(payload.profile, configured=configured)
            if profile is not None and (
                profile not in configured
                and not (not configured and profile in {"default", get_active_profile_name()})
            ):
                raise HTTPException(status_code=404, detail="Sandbox profile not found.")
            sb, resolved_profile, error = lookup_sandbox(sandbox_id, profile=profile)
            if sb is None:
                del error
                raise HTTPException(status_code=404, detail="Sandbox not found.")
            if profile is not None and resolved_profile != profile:
                raise HTTPException(status_code=404, detail="Sandbox does not belong to that profile.")
            name = getattr(sb, "name", None)
            if not isinstance(name, str):
                name = None
            details = _service.request_link(
                get_store(), sandbox_id, resolved_profile, payload.enabled,
                name,
            )
            return details
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router

