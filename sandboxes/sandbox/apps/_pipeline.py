"""4-stage Launch Request execution pipeline with checkpointed post-boot resume."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import time
from typing import Any, Callable

from sandbox.core import LaunchRequest, LaunchResponse

from ._models import (
    RESUMABLE_STEPS,
    FactoryAppRecord,
    LaunchRequestRecord,
    LaunchStatus,
    LaunchStatusResponse,
    build_direct_chat_url,
)
from ._hosting import SANDBOX_POLL_INTERVAL_SECS, SANDBOX_WAIT_TIMEOUT_SECS, acquire_sandbox_for_app
from ._ports import listening_ports
from ._sandbox_t3 import (
    ensure_worktree_or_app_thread,
    prepare_app_workspace,
    resolve_provider_model,
    wait_for_t3_ready,
)
from ._workspace import shared_repo_base_dir
from ._store import FactoryStateStore
from ._stages import stage, stage_follows

logger = logging.getLogger(__name__)

_SCAFFOLD = stage("scaffolding_workspace")
_WAIT_T3 = stage("waiting_t3")
_THREAD = stage("starting_thread")

class _BufferedLogFlusher:
    """Coalesces launcher log callbacks so SQLite writes happen at most every interval_secs."""

    def __init__(self, store: FactoryStateStore, request_id: str, *, interval_secs: float = 2.0) -> None:
        self._store = store
        self._request_id = request_id
        self._interval_secs = interval_secs
        self._pending: list[str] = []
        self._last_flush = time.monotonic()

    def append(self, line: str) -> None:
        self._pending.append(line)
        if time.monotonic() - self._last_flush >= self._interval_secs:
            self.flush()

    def flush(self) -> None:
        if not self._pending:
            return
        batch = list(self._pending)
        self._pending.clear()
        self._last_flush = time.monotonic()
        try:
            self._store.append_launch_logs(self._request_id, batch)
        except Exception as exc:
            logger.debug("Skipping buffered log commit for %s: %s", self._request_id, exc)


@dataclass(frozen=True)
class PipelineDeps:
    """Injected cloud and sandbox collaborators used by the Launch Request pipeline."""

    store: FactoryStateStore
    launch_fn: Callable[..., Any]
    terminate_quietly: Callable[..., None]
    get_running_sandbox: Callable[[str | None, str | None], Any | None]
    effective_env: Callable[[], dict[str, str]]
    sandbox_wait_timeout_secs: float = SANDBOX_WAIT_TIMEOUT_SECS
    sandbox_poll_interval_secs: float = SANDBOX_POLL_INTERVAL_SECS
    resolve_bundle_fn: Callable[..., Any] | None = None


def _record_progress(
    store: FactoryStateStore,
    request_id: str,
    status: LaunchStatus,
    label: str,
    log_line: str | None = None,
) -> None:
    store.record_launch_stage(request_id, status, label, log_lines=[log_line] if log_line else None)


def _assert_request_active(store: FactoryStateStore, app_id: str, request_id: str) -> None:
    store.assert_request_active(app_id, request_id)


def _handle_pipeline_failure(
    deps: PipelineDeps,
    app: FactoryAppRecord,
    launch: LaunchRequestRecord,
    *,
    current_step: LaunchStatus,
    sandbox_id: str | None,
    t3_url: str | None,
    exc: Exception,
) -> LaunchStatusResponse:
    err_msg = str(exc)
    logger.error("Launch Request %s failed at %s: %s", launch.request_id, current_step, err_msg)
    response, terminate = deps.store.fail_launch_request(
        app, launch, current_step=current_step, sandbox_id=sandbox_id, t3_url=t3_url,
        error=err_msg,
    )
    if terminate:
        deps.terminate_quietly(sandbox_id, profile=app.profile, reason="launch_failure")
    return response


def run_launch_pipeline(
    deps: PipelineDeps,
    app: FactoryAppRecord,
    launch: LaunchRequestRecord,
) -> LaunchStatusResponse:
    """Executes the 4-stage Launch Request pipeline: host the workspace in its sandbox, scaffold, wait for T3, start the thread."""
    request_id = launch.request_id
    app_dir = shared_repo_base_dir(app.repo) if app.repo else f"/root/{app.slug}"
    repo_base_path = app_dir if app.repo else None
    current_step: LaunchStatus = "launching_sandbox"
    sandbox_id: str | None = None
    t3_url: str | None = None
    flusher = _BufferedLogFlusher(deps.store, request_id)
    try:
        acquired = acquire_sandbox_for_app(
            store=deps.store,
            app=app,
            launch=launch,
            resumable_steps=RESUMABLE_STEPS,
            get_running_sandbox=deps.get_running_sandbox,
            launch_fn=deps.launch_fn,
            terminate_quietly=deps.terminate_quietly,
            log_cb=flusher.append,
            record_progress=lambda st, lbl, log_line: _record_progress(deps.store, request_id, st, lbl, log_line),
            assert_active=lambda: _assert_request_active(deps.store, app.app_id, request_id),
            wait_timeout_secs=deps.sandbox_wait_timeout_secs,
            poll_interval_secs=deps.sandbox_poll_interval_secs,
        )
        flusher.flush()
        sb = acquired.sandbox
        launch_resp = acquired.response
        sandbox_id = launch_resp.sandbox_id
        t3_url = launch_resp.t3_url
        reused = acquired.reused_app_sandbox
        effective_resume = acquired.resume_step
        _assert_request_active(deps.store, app.app_id, request_id)

        dev_port = app.dev_port
        if app.web_app:
            if dev_port is None or not reused:
                dev_port = deps.store.reserve_dev_port(
                    sandbox_id, request_id=request_id, skip=listening_ports(sb)
                )
        else:
            dev_port = None
        app = app.model_copy(update={"dev_port": dev_port, "repo_base_path": repo_base_path})
        deps.store.update_app_if_current_request(
            app.app_id,
            request_id,
            sandbox_id=sandbox_id,
            sandbox_name=launch_resp.sandbox_name,
            t3_url=t3_url,
            requested_sandbox_id=sandbox_id,
            dev_port=dev_port,
            repo_base_path=repo_base_path,
        )

        workspace_ready = app.workspace_ready if reused else False
        db_name = app.database_name if reused else None
        if not (reused and stage_follows(effective_resume, _SCAFFOLD.status) and workspace_ready):
            current_step = _SCAFFOLD.status
            port_note = f" (port {dev_port})" if dev_port is not None else ""
            _record_progress(
                deps.store,
                request_id,
                _SCAFFOLD.status,
                _SCAFFOLD.progress_label_for(app.repo),
                f"Sandbox {sandbox_id} online; preparing {app_dir}{port_note}...",
            )
            prepare_app_workspace(
                sb,
                app,
                app_dir,
                force=reused and not workspace_ready,
                dev_port=dev_port,
                env=deps.effective_env(),
                resolve_bundle_fn=deps.resolve_bundle_fn,
                log_cb=flusher.append,
            )
            flusher.flush()
            workspace_ready = True
            deps.store.update_app_if_current_request(
                app.app_id, request_id, workspace_ready=True, database_name=db_name
            )

        if reused and effective_resume == _THREAD.status and app.environment_id and app.provider_instance_id:
            environment_id = app.environment_id
            instance_id = app.provider_instance_id
            chosen_model = app.model
            thought_level = app.thought_level
        else:
            current_step = _WAIT_T3.status
            _record_progress(
                deps.store, request_id, _WAIT_T3.status, _WAIT_T3.progress_label, "Checking T3 server & model readiness..."
            )
            t3_meta = acquired.t3_meta or wait_for_t3_ready(sb)
            environment_id = t3_meta["environment_id"]
            instance_id, chosen_model, thought_level = resolve_provider_model(
                t3_meta, app.provider, app.model, app.thought_level
            )
            if acquired.is_new:
                deps.store.update_launch(request_id, published_sandbox_id=sandbox_id)
            deps.store.update_app_if_current_request(
                app.app_id, request_id, environment_id=environment_id, provider_instance_id=instance_id, model=chosen_model
            )

        current_step = _THREAD.status
        port_desc = f", port {dev_port}" if dev_port is not None else ""
        _record_progress(
            deps.store,
            request_id,
            _THREAD.status,
            _THREAD.progress_label,
            f"Registering workspace and opening thread ({instance_id}/{chosen_model}{port_desc})...",
        )
        thread_id, project_id, workspace_path, worktree_branch = ensure_worktree_or_app_thread(
            sb,
            app,
            app_dir,
            instance_id=instance_id,
            model=chosen_model,
            thought_level=thought_level,
            log_cb=flusher.append,
        )
        flusher.flush()
        chat_url = build_direct_chat_url(t3_url, environment_id, thread_id)

        fallback_error = None
        if app.fallback_sequence:
            from sandbox.model_fallback._service import start_for_launch
            enrolled = app.model_copy(update={"thread_id": thread_id, "sandbox_id": sandbox_id})
            try:
                start_for_launch(deps.store, sb, enrolled, deps.store.get_sandbox_features(sandbox_id))
            except Exception:
                fallback_error = "Recovery runtime could not be installed; apply Automatic fallback to retry"
        return deps.store.complete_launch_request(
            app.app_id, request_id,
            updates={
                "fallback_error": fallback_error,
                "workspace_ready": True, "provider_instance_id": instance_id, "model": chosen_model,
                "sandbox_id": sandbox_id, "sandbox_name": launch_resp.sandbox_name,
                "environment_id": environment_id, "project_id": project_id, "thread_id": thread_id,
                "t3_url": t3_url, "chat_url": chat_url, "database_name": db_name,
                "dev_port": dev_port, "requested_sandbox_id": sandbox_id,
                "workspace_path": workspace_path, "repo_base_path": repo_base_path,
                "worktree_branch": worktree_branch,
            },
        )
    except Exception as exc:
        flusher.flush()
        return _handle_pipeline_failure(
            deps,
            app,
            launch,
            current_step=current_step,
            sandbox_id=sandbox_id,
            t3_url=t3_url,
            exc=exc,
        )
