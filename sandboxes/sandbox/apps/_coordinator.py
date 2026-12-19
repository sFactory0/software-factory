"""Durable Launch Coordinator for provisioning Factory Apps into T3 Web Chat."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
import os
from typing import Any, Callable, Literal
import uuid

import modal

from sandbox import host_config
from sandbox.config import default_org, resolve_factory_credentials
from sandbox.deployments import activity
from sandbox.env_store import resolve_gh_token
from sandbox.launcher import launch_sandbox
from sandbox.lifecycle import terminate_sandbox
from sandbox.launch_options import parse_launch_configuration
from sandbox.profiles import get_client_for_profile
from sandbox.snapshots import list_snapshots, snapshot_summary_view
from sandbox.terminations import record_observed_termination

from ._github_repos import (
    CachedGitHubRepo,
    RepositoryCatalogCache,
    fetch_github_org_repos,
    fetch_github_repos_for_connection,
    normalize_repo_spec,
)
from ._models import (
    CreateAppPayload,
    FactoryAppRecord,
    FactoryAppView,
    LaunchRequestRecord,
    LaunchStatus,
    LaunchStatusResponse,
    ModelChoice,
    OpenAppResponse,
    build_direct_chat_url,
    build_factory_app_record,
    initial_launch_steps,
    utc_now_iso,
)
from ._pipeline import RESUMABLE_STEPS, PipelineDeps, run_launch_pipeline
from ._hosting import SandboxObservation, check_sandbox_choice, probe_sandbox_observation
from ._retire import retire_app_workspace
from ._sandbox_t3 import mint_pairing_token
from ._store import FactoryStateStore, get_default_store

logger = logging.getLogger(__name__)


class AppNotFoundError(Exception):
    """Raised when a Factory App or Launch Request does not exist."""


class AppNotReadyError(Exception):
    """Raised when a Factory App has not yet completed provisioning."""


class AppSandboxStoppedError(Exception):
    """Raised when a Factory App's ephemeral sandbox has stopped."""

    def __init__(self, app_id: str, snapshot_image_id: str | None = None, snapshot_name: str | None = None) -> None:
        super().__init__(f"Sandbox for Factory App '{app_id}' is stopped.")
        self.app_id = app_id
        self.snapshot_image_id = snapshot_image_id
        self.snapshot_name = snapshot_name


class LaunchCoordinator:
    """Orchestrates Factory App creation, T3 handoff, step resume, relaunch, and cleanup."""

    def __init__(
        self,
        store: FactoryStateStore | None = None,
        *,
        launch_fn: Callable[..., Any] | None = None,
        terminate_fn: Callable[..., dict[str, Any]] | None = None,
        list_snapshots_fn: Callable[..., list[dict[str, Any]]] | None = None,
        client_for_profile_fn: Callable[[str], Any] | None = None,
        sandbox_from_id_fn: Callable[..., Any] | None = None,
        env: dict[str, str] | None = None,
        sandbox_wait_timeout_secs: float = 300.0,
        sandbox_poll_interval_secs: float = 1.0,
        resolve_bundle_fn: Callable[..., Any] | None = None,
        fetch_github_repos_fn: Callable[[str, str], list[CachedGitHubRepo]] | None = None,
    ) -> None:
        self.store = store or get_default_store()
        self.launch_fn = launch_fn or launch_sandbox
        self.terminate_fn = terminate_fn or terminate_sandbox
        self.list_snapshots_fn = list_snapshots_fn or list_snapshots
        self.client_for_profile_fn = client_for_profile_fn or get_client_for_profile
        self.sandbox_from_id_fn = sandbox_from_id_fn or modal.Sandbox.from_id
        self.env = env
        self.sandbox_wait_timeout_secs = sandbox_wait_timeout_secs
        self.sandbox_poll_interval_secs = sandbox_poll_interval_secs
        self.resolve_bundle_fn = resolve_bundle_fn
        self.fetch_github_repos_fn = fetch_github_repos_fn or fetch_github_repos_for_connection

    def _effective_env(self) -> dict[str, str]:
        if self.env is not None:
            return dict(self.env)
        creds = resolve_factory_credentials(mutate_environ=False)
        # On a Factory Host the saved GitHub access, configuration-store key, and Resource Plane access replace any environment copy.
        return host_config.overlay_connections(host_config.overlay_github({**creds.extra_env, **os.environ}))

    def list_available_models(self) -> list[ModelChoice]:
        """Returns advertised builder model choices: Antigravity is always listed, and other Providers while one of
        their Sign-ins is eligible."""
        from sandbox.sign_ins import SignIns

        configured = self.store.get_agent_config()[0]["models"]["builder"]
        signs = SignIns(self.store.database)

        def offered(provider: str) -> bool:
            return any(row["eligible"] for row in signs.eligibility(provider))

        available = {
            "antigravity": True,
            "opencode": offered("opencode"),
            "codex": offered("codex"),
            "claudeAgent": offered("claude"),
        }
        return [ModelChoice.model_validate(row) for row in configured if available.get(row["provider"], True)]

    def get_repo_catalog(self) -> RepositoryCatalogCache:
        """Returns the persisted Repository Catalog Cache without querying GitHub."""
        return self.store.get_repo_catalog()

    def refresh_repo_catalog(self) -> RepositoryCatalogCache:
        """Fetches accessible GitHub repositories for GH_ORG_NAME and updates the persisted cache."""
        env = self._effective_env()
        org = (env.get("GH_ORG_NAME") or default_org() or "").strip()
        if not org:
            raise ValueError(
                "The GitHub organization is not configured. Connect a GitHub Organization in "
                "Factory Settings > Connections."
            )
        token = resolve_gh_token(env.get("GH_TOKEN") or env.get("GITHUB_TOKEN"))
        if not token:
            raise ValueError(
                "GitHub is not connected. Connect a GitHub Organization in Factory Settings > Connections."
            )
        repos = self.fetch_github_repos_fn(org, token)
        catalog = RepositoryCatalogCache(org=org, refreshed_at=utc_now_iso(), repos=repos)
        return self.store.save_repo_catalog(catalog)

    def create_and_dispatch(
        self,
        payload: CreateAppPayload,
        dispatch_fn: Callable[[str], None] | None = None,
    ) -> tuple[FactoryAppRecord, LaunchRequestRecord]:
        """Persists a new Factory App + queued Launch Request and triggers background execution."""
        repo_full: str | None = None
        if payload.repo:
            env = self._effective_env()
            org = (env.get("GH_ORG_NAME") or default_org() or "").strip() or None
            repo_full, _, _ = normalize_repo_spec(payload.repo, default_org=org)

        app_id = f"app_{uuid.uuid4().hex[:12]}"
        request_id = f"req_{uuid.uuid4().hex[:12]}"
        builder_catalog = self.store.get_agent_config()[0]["models"]["builder"]
        app = build_factory_app_record(payload, app_id=app_id, request_id=request_id, repo_full=repo_full,
                                       builder_catalog=builder_catalog)
        from sandbox.model_fallback import Policy, resolve_sequence
        app = app.model_copy(update={"fallback": payload.fallback, "fallback_sequence": resolve_sequence(
            payload.fallback, Policy.model_validate(self.store.get_agent_config()[0]["fallback"]), app.provider, app.model,
        )})
        if app.requested_sandbox_id:
            check_sandbox_choice(self.store, app, app.requested_sandbox_id)
        launch = LaunchRequestRecord(
            request_id=request_id,
            app_id=app_id,
            kind="create",
            status="queued",
            current_label="Queued launch request",
            steps=initial_launch_steps(),
        )
        saved_app, saved_launch = self.store.create_app_and_launch(app, launch)
        if dispatch_fn is not None:
            dispatch_fn(saved_launch.request_id)
        return saved_app, saved_launch

    def relaunch_factory_app(
        self,
        app_id: str,
        *,
        resume: bool = False,
        dispatch_fn: Callable[[str], None] | None = None,
    ) -> tuple[FactoryAppRecord, LaunchRequestRecord]:
        """Resumes from the failed step when live, else relaunches on the sandbox the workspace chose, keeping its thread."""
        app = self.store.get_app(app_id)
        if app is None:
            raise AppNotFoundError(f"Factory App '{app_id}' not found.")

        if app.imported:
            raise AppNotReadyError("Imported conversations are registered in place; use Open instead of relaunch")

        resume_step: LaunchStatus | None = None
        existing_sb = self._get_running_sandbox(app.sandbox_id, app.profile) if app.sandbox_id else None
        if (
            resume
            and app.failed_step in RESUMABLE_STEPS
            and app.sandbox_id
            and app.t3_url
            and existing_sb is not None
        ):
            resume_step = app.failed_step
        elif existing_sb is not None:
            # Only stop this app's processes: its thread and worktree are found again by the pipeline.
            retire_app_workspace(existing_sb, app, settle_thread_too=False)

        request_id = f"req_{uuid.uuid4().hex[:12]}"
        if resume_step is not None:
            updated_app = app.model_copy(
                update={
                    "status": "provisioning",
                    "latest_request_id": request_id,
                    "failed_step": None,
                    "last_error": None,
                }
            )
            label = f"Resuming from {resume_step}"
        else:
            updated_app = app.model_copy(
                update={
                    "status": "provisioning",
                    "latest_request_id": request_id,
                    "failed_step": None,
                    "workspace_ready": False,
                    "sandbox_id": None,
                    "sandbox_name": None,
                    "environment_id": None,
                    "project_id": None,
                    "thread_id": None,
                    "t3_url": None,
                    "chat_url": None,
                    "database_name": None,
                    "dev_port": None,
                    "last_error": None,
                }
            )
            label = "Queued relaunch request"

        launch = LaunchRequestRecord(
            request_id=request_id,
            app_id=app.app_id,
            kind="relaunch",
            resume_from_step=resume_step,
            status="queued",
            current_label=label,
            steps=initial_launch_steps(resume_from=resume_step),
        )
        saved_app, saved_launch = self.store.create_app_and_launch(updated_app, launch)
        if dispatch_fn is not None:
            dispatch_fn(saved_launch.request_id)
        return saved_app, saved_launch

    def _terminate_quietly(self, sandbox_id: str | None, *, profile: str | None, reason: str) -> None:
        if not sandbox_id:
            return
        try:
            self.terminate_fn(sandbox_id, profile=profile)
        except Exception as exc:
            logger.warning("Failed terminating sandbox %s during %s: %s", sandbox_id, reason, exc)

    def execute_launch_request(self, request_id: str) -> LaunchStatusResponse:
        """Executes a Launch Request, resuming from failed_step on an active sandbox when requested."""
        launch = self.store.get_launch(request_id)
        if launch is None:
            raise AppNotFoundError(f"Launch Request '{request_id}' not found.")
        app = self.store.get_app(launch.app_id)
        if app is None:
            raise AppNotFoundError(f"Factory App '{launch.app_id}' not found.")

        if not self.store.claim_launch_execution(request_id):
            return LaunchStatusResponse(request=launch, app=app)

        deps = PipelineDeps(
            store=self.store,
            launch_fn=self.launch_fn,
            terminate_quietly=self._terminate_quietly,
            get_running_sandbox=self._get_running_sandbox,
            effective_env=self._effective_env,
            sandbox_wait_timeout_secs=self.sandbox_wait_timeout_secs,
            sandbox_poll_interval_secs=self.sandbox_poll_interval_secs,
            resolve_bundle_fn=self.resolve_bundle_fn,
        )
        return run_launch_pipeline(deps, app, launch)

    def _attach_sandbox(self, sandbox_id: str, profile: str | None) -> Any | None:
        try:
            client = self.client_for_profile_fn(profile) if profile else None
            return self.sandbox_from_id_fn(sandbox_id, client=client) if client else self.sandbox_from_id_fn(sandbox_id)
        except Exception:
            return None

    def _get_running_sandbox(self, sandbox_id: str | None, profile: str | None) -> Any | None:
        if not sandbox_id:
            return None
        sb = self._attach_sandbox(sandbox_id, profile)
        if sb is None:
            return None
        try:
            return sb if sb.poll() is None else None
        except Exception:
            return None

    def _snapshot_index(self, profile: str | None = None) -> dict[str, dict[str, Any]]:
        try:
            snaps = self.list_snapshots_fn(profile=profile)
        except Exception:
            return {}
        by_sandbox: dict[str, dict[str, Any]] = {}
        for snap in snaps:
            sid = snap.get("sandbox_id")
            if sid and sid not in by_sandbox:
                by_sandbox[sid] = snap
        return by_sandbox

    def _probe_sandboxes_liveness(
        self,
        pairs: list[tuple[str, str | None]],
    ) -> dict[tuple[str, str | None], SandboxObservation]:
        unique_pairs = list(dict.fromkeys(pairs))
        if not unique_pairs:
            return {}
        if len(unique_pairs) == 1:
            key = unique_pairs[0]
            return {
                key: probe_sandbox_observation(
                    self.client_for_profile_fn,
                    self.sandbox_from_id_fn,
                    key[0],
                    key[1],
                )
            }
        with ThreadPoolExecutor(max_workers=min(6, len(unique_pairs))) as executor:
            observations = list(
                executor.map(
                    lambda key: probe_sandbox_observation(
                        self.client_for_profile_fn,
                        self.sandbox_from_id_fn,
                        key[0],
                        key[1],
                    ),
                    unique_pairs,
                )
            )
        return dict(zip(unique_pairs, observations))

    def _to_app_view(
        self,
        app: FactoryAppRecord,
        snapshots: dict[str, dict[str, Any]],
        *,
        liveness_cache: dict[tuple[str, str | None], Literal["running", "terminated", "unknown"]] | None = None,
        snapshotable_sandboxes: set[str] | None = None,
    ) -> FactoryAppView:
        snap = snapshots.get(app.sandbox_id or "") if app.sandbox_id else None
        snap_view = snapshot_summary_view(snap) if snap else None
        snapshot_restorable = bool(snap_view and snap_view.get("restorable"))
        snapshot_launch_config = snap_view.get("launch_config") if snapshot_restorable else None
        if app.status == "provisioning":
            runtime_status = "provisioning"
        elif app.status == "failed":
            runtime_status = "failed"
        elif liveness_cache is not None and app.sandbox_id and (app.sandbox_id, app.profile) in liveness_cache:
            runtime_status = "running" if liveness_cache[(app.sandbox_id, app.profile)] == "running" else "stopped"
        elif self._get_running_sandbox(app.sandbox_id, app.profile) is not None:
            runtime_status = "running"
        else:
            runtime_status = "stopped"
        return FactoryAppView(
            **app.model_dump(),
            runtime_status=runtime_status,
            snapshot_image_id=(snap or {}).get("image_id"),
            snapshot_name=(snap or {}).get("name"),
            snapshot_restorable=snapshot_restorable,
            snapshot_launch_config=snapshot_launch_config,
            sandbox_snapshotable=bool(app.sandbox_id and snapshotable_sandboxes is not None and app.sandbox_id in snapshotable_sandboxes),
        )

    def get_app_with_status(self, app_id: str, *, profile: str | None = None) -> FactoryAppView | None:
        """Loads a single Factory App enriched with live sandbox running/stopped state."""
        app = self.store.get_app(app_id)
        if app is None:
            return None
        snapshots = self._snapshot_index(profile=profile or app.profile)
        features = self.store.get_sandbox_features(app.sandbox_id) if app.sandbox_id else None
        snapshotable = {app.sandbox_id} if (app.sandbox_id and parse_launch_configuration(features.launch_config if features else None) is not None) else set()
        return self._to_app_view(app, snapshots, snapshotable_sandboxes=snapshotable)

    def list_apps_with_status(self, *, profile: str | None = None) -> list[FactoryAppView]:
        """Lists Factory Apps, auto-pruning ready apps whose sandbox is confirmed terminated."""
        apps = self.store.list_apps()
        probe_pairs = [
            (app.sandbox_id, app.profile)
            for app in apps
            if app.status == "ready" and app.sandbox_id
        ]
        observations = self._probe_sandboxes_liveness(probe_pairs)
        liveness_cache = {key: observation.state for key, observation in observations.items()}
        terminated_sandboxes = list(
            dict.fromkeys(
                sandbox_id
                for (sandbox_id, _prof), observation in observations.items()
                if observation.state == "terminated"
            )
        )

        pruned_sandboxes: set[str] = set()
        if terminated_sandboxes:
            try:
                with activity("Prune terminated sandbox apps"):
                    for (sandbox_id, profile_name), observation in observations.items():
                        if observation.state != "terminated":
                            continue
                        record_observed_termination(
                            self.store,
                            sandbox_id,
                            exit_code=observation.exit_code,
                            created_at=observation.created_at,
                            timeout_secs=observation.timeout_secs,
                            features=self.store.get_sandbox_features(sandbox_id),
                            metadata={"profile": profile_name},
                        )
                    for sandbox_id in terminated_sandboxes:
                        self.store.delete_apps_for_sandbox(sandbox_id, keep_provisioning=True)
                        pruned_sandboxes.add(sandbox_id)
            except Exception as exc:
                logger.debug("Skipping terminated app pruning during maintenance or admission error: %s", exc)

        remaining = self.store.list_apps() if pruned_sandboxes else apps
        snapshots = self._snapshot_index(profile=profile)
        snapshotable = {
            rec.sandbox_id
            for rec in self.store.list_sandbox_features()
            if rec.backend == "modal" and parse_launch_configuration(rec.launch_config) is not None
        }
        return [
            self._to_app_view(app, snapshots, liveness_cache=liveness_cache, snapshotable_sandboxes=snapshotable)
            for app in remaining
        ]

    def open_factory_app(self, app_id: str) -> OpenAppResponse:
        """Mints a fresh short-lived pairing token for a running Factory App's T3 chat."""
        app = self.store.get_app(app_id)
        if app is None:
            raise AppNotFoundError(f"Factory App '{app_id}' not found.")
        if app.status != "ready" or not (app.sandbox_id and app.t3_url and app.environment_id and app.thread_id):
            raise AppNotReadyError(f"Factory App '{app_id}' is not ready (status: {app.status}).")

        sb = self._get_running_sandbox(app.sandbox_id, app.profile)
        if sb is None:
            snap = self._snapshot_index(profile=app.profile).get(app.sandbox_id)
            raise AppSandboxStoppedError(
                app_id,
                snapshot_image_id=(snap or {}).get("image_id"),
                snapshot_name=(snap or {}).get("name"),
            )

        token = mint_pairing_token(sb)
        chat_url = app.chat_url or build_direct_chat_url(app.t3_url, app.environment_id, app.thread_id)
        handoff_url = build_direct_chat_url(app.t3_url, app.environment_id, app.thread_id, token=token)
        return OpenAppResponse(app_id=app.app_id, handoff_url=handoff_url, chat_url=chat_url)

    def delete_factory_app(self, app_id: str) -> bool:
        """Removes a Factory App record, stops its processes, and settles its T3 thread.

        The sandbox keeps running, and nothing in it is deleted: the shared repository, this app's
        worktree, its scratch workspace, and every T3 Project stay, as do all other threads.
        """
        app = self.store.get_app(app_id)
        if app is None:
            return False
        sb = self._get_running_sandbox(app.sandbox_id, app.profile) if app.sandbox_id else None
        if sb is not None:
            if app.thread_id and app.fallback_sequence:
                from sandbox.model_fallback._runtime import state as fallback_state
                try:
                    fallback_state(sb, app.sandbox_id, app.thread_id, pause=True)
                except Exception:
                    logger.warning("Could not pause fallback for removed Factory App %s", app_id)
            retire_app_workspace(sb, app, settle_thread_too=True)
        return self.store.delete_app(app_id)
