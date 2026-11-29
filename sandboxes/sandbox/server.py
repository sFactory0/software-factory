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
from sandbox.profiles import get_active_profile_name, load_profiles_config
from sandbox.quotas import execute_refresh, set_refresh_dispatcher
from sandbox.web import create_app


def seed_modal_environment_from_tokens() -> None:
    """Seeds MODAL_TOKEN_ID/MODAL_TOKEN_SECRET/MODAL_ENVIRONMENT from MODAL_TOKENS if unset."""
    if os.environ.get("MODAL_TOKEN_ID") and os.environ.get("MODAL_TOKEN_SECRET"):
        return
    profiles = load_profiles_config()
    target = get_active_profile_name()
    creds = profiles.get(target) if target else None
    if not creds or not creds.get("token_id") or not creds.get("token_secret"):
        return
    os.environ.setdefault("MODAL_TOKEN_ID", str(creds["token_id"]))
    os.environ.setdefault("MODAL_TOKEN_SECRET", str(creds["token_secret"]))
    env_name = creds.get("environment")
    if env_name and not os.environ.get("MODAL_ENVIRONMENT"):
        os.environ["MODAL_ENVIRONMENT"] = str(env_name)


def _run_launch_request(request_id: str) -> dict[str, Any]:
    return LaunchCoordinator(store=get_default_store()).execute_launch_request(request_id).model_dump()


def _run_quota_refresh(run: Any) -> dict[str, Any]:
    return execute_refresh(get_default_store(), run).model_dump(mode="json")


def _run_codex_login(scope: dict, label: str, attempt_id: str) -> None:
    execute_login(get_default_store(), scope, label, attempt_id)


def configure_host_backend(*, db_path: Path | str | None = None) -> FactoryStateStore:
    """Initializes local WAL SQLite state, Modal credentials, and in-process workers."""
    os.environ["FACTORY_BACKEND_LOCAL"] = "1"
    os.environ["FACTORY_MAINTENANCE_TRACKING"] = "1"
    seed_modal_environment_from_tokens()

    store = FactoryStateStore(db_path=db_path)
    set_default_store(store)
    set_launch_dispatcher(
        lambda request_id: start_background(_run_launch_request, "Launch Request", request_id)
    )
    set_refresh_dispatcher(
        lambda run: start_background(_run_quota_refresh, "Quota refresh", run)
    )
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
        configure_host_backend(db_path=db_path)
        yield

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
