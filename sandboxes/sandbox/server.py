"""Factory Host FastAPI + SQLite + in-process worker server entrypoint (`uvicorn sandbox.server:app`)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from pathlib import Path
import sys
from typing import Any

# Ensure sandboxes/ takes precedence over editable installs during container or worktree runs.
_EXECUTION_ROOT = str(Path(__file__).resolve().parent.parent)
if sys.path[:1] != [_EXECUTION_ROOT]:
    sys.path.insert(0, _EXECUTION_ROOT)

from fastapi import FastAPI

from sandbox.apps import (
    FactoryStateStore,
    LaunchCoordinator,
    get_default_store,
    set_default_store,
    set_launch_dispatcher,
)
from sandbox.codex_login import execute_login, set_login_dispatcher
from sandbox.deployments._admission import start_background
from sandbox.drive_backup import start_drive_backup_worker
from sandbox.quotas import execute_refresh, set_refresh_dispatcher, start_quota_scheduler
from sandbox.web import create_app
from sandbox.t3_connect import start_worker as start_t3_connect_worker
from sandbox.device_signins import start_worker as start_device_signins_worker
from sandbox.antigravity import recover_interrupted_logins
from sandbox.automation_runtime._integration import automation_store


def seed_modal_environment_from_tokens() -> None:
    """Make the stored default Modal Profile the process's Modal credentials, importing MODAL_TOKENS once first.

    The Host Configuration store wins over any MODAL_TOKEN_ID, MODAL_TOKEN_SECRET, or MODAL_ENVIRONMENT already in the
    environment; with no stored profile the environment is left as it is.
    """
    from sandbox.host_config import ModalProfiles

    ModalProfiles().apply_to_environment()


def background_workers_enabled() -> bool:
    """Host-wide reconcilers run in the Live Factory; a Staging Factory must opt in explicitly."""
    role = (os.environ.get("FACTORY_INSTANCE_ROLE") or "live").strip().lower()
    if role != "staging":
        return True
    return (os.environ.get("FACTORY_STAGING_BACKGROUND_WORKERS") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _run_launch_request(request_id: str) -> dict[str, Any]:
    return LaunchCoordinator(store=get_default_store()).execute_launch_request(request_id).model_dump()


def _run_quota_refresh(run: Any) -> dict[str, Any]:
    return execute_refresh(get_default_store(), run).model_dump(mode="json")


def _dispatch_quota_refresh(run: Any):
    return start_background(_run_quota_refresh, "Quota refresh", run)


def _run_codex_login(scope: dict, label: str, attempt_id: str) -> None:
    execute_login(get_default_store(), scope, label, attempt_id)


def configure_host_backend(*, db_path: Path | str | None = None) -> FactoryStateStore:
    """Initializes local WAL SQLite state, Modal credentials, and in-process workers."""
    os.environ["FACTORY_BACKEND_LOCAL"] = "1"
    os.environ["FACTORY_MAINTENANCE_TRACKING"] = "1"

    store = FactoryStateStore(db_path=db_path)
    # Automation definitions, checks, and private host Sign-ins share the Factory DB;
    # only the separate automation worker is allowed to open Docker.
    automation_store(store)
    set_default_store(store)
    seed_modal_environment_from_tokens()
    recover_interrupted_logins(store)
    set_launch_dispatcher(
        lambda request_id: start_background(_run_launch_request, "Launch Request", request_id)
    )
    set_refresh_dispatcher(_dispatch_quota_refresh)
    set_login_dispatcher(
        lambda scope, label, attempt_id: start_background(
            _run_codex_login, "Codex profile login", scope, label, attempt_id
        )
    )
    return store


def create_server_app(*, db_path: Path | str | None = None) -> FastAPI:
    """Builds the Factory Backend ASGI app with startup wiring for uvicorn `--workers 1`."""

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        store = configure_host_backend(db_path=db_path)
        workers = background_workers_enabled()
        if workers:
            stop_connect = start_t3_connect_worker(store)
            stop_quota_timer = start_quota_scheduler(store, _dispatch_quota_refresh)
            stop_drive_backup = start_drive_backup_worker(store)
        else:
            # A Staging Factory owns no host-wide reconciliation: the Live Factory refreshes quotas,
            # backs up T3 usage, and serves T3 Connect. See ADR 0184.
            stop_connect = stop_quota_timer = stop_drive_backup = lambda: None
        stop_device_signins = start_device_signins_worker(store)
        try:
            yield
        finally:
            import asyncio
            await asyncio.to_thread(stop_drive_backup)
            await asyncio.to_thread(stop_quota_timer)
            await asyncio.to_thread(stop_device_signins)
            await asyncio.to_thread(stop_connect)

    return create_app(lifespan=_lifespan)


app = create_server_app()


def main() -> None:
    import uvicorn

    host = os.environ.get("FACTORY_BACKEND_HOST", "0.0.0.0")
    port = int(os.environ.get("FACTORY_BACKEND_PORT", "8000"))
    # Single worker process is required to serialize SQLite WAL and local maintenance tickets.
    uvicorn.run("sandbox.server:app", host=host, port=port, workers=1)


if __name__ == "__main__":
    main()
