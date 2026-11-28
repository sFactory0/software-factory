"""Durable Launch Coordinator for provisioning Factory Apps into T3 Web Chat."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
import os
from typing import Any, Callable, Literal
import uuid

import modal

from sandbox.config import DEFAULT_ORG, resolve_factory_credentials
from sandbox.db_host import create_database_connection
from sandbox.deployments import activity
from sandbox.env_store import resolve_gh_token
from sandbox.launcher import launch_sandbox
from sandbox.lifecycle import terminate_sandbox
from sandbox.profiles import get_client_for_profile
from sandbox.snapshots import list_snapshots

from ._github_repos import (
    CachedGitHubRepo,
    RepositoryCatalogCache,
    fetch_github_org_repos,
    normalize_repo_spec,
)
from ._models import (
    DEFAULT_ANTIGRAVITY_MODELS,
    CreateAppPayload,
    FactoryAppRecord,
    FactoryAppView,
    LaunchRequestRecord,
    LaunchStatus,
    LaunchStatusResponse,
    ModelChoice,
    OpenAppResponse,
    PrimeSandboxView,
    build_direct_chat_url,
    build_factory_app_record,
    initial_launch_steps,
    prime_compatibility_key_for_app,
    utc_now_iso,
)
from ._pipeline import RESUMABLE_STEPS, PipelineDeps, run_launch_pipeline
from ._prime import has_sibling_repo_app, is_prime_sandbox_id, probe_sandbox_liveness
from ._sandbox_t3 import cleanup_app_workspace, mint_pairing_token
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
        create_db_fn: Callable[..., Any] | None = None,
        terminate_fn: Callable[..., dict[str, Any]] | None = None,
        list_snapshots_fn: Callable[..., list[dict[str, Any]]] | None = None,
        client_for_profile_fn: Callable[[str], Any] | None = None,
        sandbox_from_id_fn: Callable[..., Any] | None = None,
        env: dict[str, str] | None = None,
        no_t3_persist: bool = False,
        prime_wait_timeout_secs: float = 300.0,
        prime_poll_interval_secs: float = 1.0,
        resolve_bundle_fn: Callable[..., Any] | None = None,
        fetch_github_repos_fn: Callable[[str, str], list[CachedGitHubRepo]] | None = None,
    ) -> None:
        self.store = store or get_default_store()
        self.launch_fn = launch_fn or launch_sandbox
        self.create_db_fn = create_db_fn or create_database_connection
        self.terminate_fn = terminate_fn or terminate_sandbox
        self.list_snapshots_fn = list_snapshots_fn or list_snapshots
        self.client_for_profile_fn = client_for_profile_fn or get_client_for_profile
        self.sandbox_from_id_fn = sandbox_from_id_fn or modal.Sandbox.from_id
        self.env = env
        self.no_t3_persist = no_t3_persist
        self.prime_wait_timeout_secs = prime_wait_timeout_secs
        self.prime_poll_interval_secs = prime_poll_interval_secs
        self.resolve_bundle_fn = resolve_bundle_fn
        self.fetch_github_repos_fn = fetch_github_repos_fn or fetch_github_org_repos

    def _effective_env(self) -> dict[str, str]:
        if self.env is not None:
            return dict(self.env)
        creds = resolve_factory_credentials(mutate_environ=False)
        return {**creds.extra_env, **os.environ}

    def list_available_models(self) -> list[ModelChoice]:
        """Returns advertised builder model choices based on factory configuration."""
        models = list(DEFAULT_ANTIGRAVITY_MODELS)
        env = self._effective_env()
        if env.get("OPENCODE_GO_API_KEY"):
            models.append(ModelChoice(provider="opencode", model="default", label="OpenCode · Default"))
        if env.get("CODEX_PROFILE_VOLUME_PREFIX"):
            models.append(ModelChoice(provider="codex", model="gpt-5.4", label="Codex · Default"))
        return models

    def get_repo_catalog(self) -> RepositoryCatalogCache:
        """Returns the persisted Repository Catalog Cache without querying GitHub."""
        return self.store.get_repo_catalog()

    def refresh_repo_catalog(self) -> RepositoryCatalogCache:
        """Fetches accessible GitHub repositories for GH_ORG_NAME and updates the persisted cache."""
        env = self._effective_env()
        org = (env.get("GH_ORG_NAME") or DEFAULT_ORG or "").strip()
        if not org:
            raise ValueError("GH_ORG_NAME is not configured on the control plane.")
        token = resolve_gh_token(env.get("GH_TOKEN") or env.get("GITHUB_TOKEN"))
        if not token:
            raise ValueError("GH_TOKEN is not configured on the control plane.")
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
            default_org = (env.get("GH_ORG_NAME") or DEFAULT_ORG or "").strip() or None
            repo_full, _, _ = normalize_repo_spec(payload.repo, default_org=default_org)

        app_id = f"app_{uuid.uuid4().hex[:12]}"
        request_id = f"req_{uuid.uuid4().hex[:12]}"
        app = build_factory_app_record(payload, app_id=app_id, request_id=request_id, repo_full=repo_full)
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
        """Resumes from the failed step when live, else re-scaffolds onto an active Prime Sandbox."""
        app = self.store.get_app(app_id)
        if app is None:
            raise AppNotFoundError(f"Factory App '{app_id}' not found.")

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
            try:
                cleanup_app_workspace(
                    existing_sb,
                    app.workspace_path or app.repo_base_path or f"/root/{app.slug}",
                    dev_port=app.dev_port,
                    repo_base_dir=app.repo_base_path,
                    keep_base_repo=has_sibling_repo_app(self.store, app),
                )
            except Exception as exc:
                logger.warning("Best-effort workspace cleanup during relaunch failed for %s: %s", app_id, exc)

        request_id = f"req_{uuid.uuid4().hex[:12]}"
        prime_key = app.prime_key or prime_compatibility_key_for_app(app)
        if resume_step is not None:
            updated_app = app.model_copy(
                update={
                    "status": "provisioning",
                    "latest_request_id": request_id,
                    "prime_key": prime_key,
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
                    "prime_key": prime_key,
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
            create_db_fn=self.create_db_fn,
            terminate_quietly=self._terminate_quietly,
            get_running_sandbox=self._get_running_sandbox,
            effective_env=self._effective_env,
            no_t3_persist=self.no_t3_persist,
            prime_wait_timeout_secs=self.prime_wait_timeout_secs,
            prime_poll_interval_secs=self.prime_poll_interval_secs,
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
    ) -> dict[tuple[str, str | None], Literal["running", "terminated", "unknown"]]:
        unique_pairs = list(dict.fromkeys(pairs))
        if not unique_pairs:
            return {}
        if len(unique_pairs) == 1:
            key = unique_pairs[0]
            return {
                key: probe_sandbox_liveness(
                    self.client_for_profile_fn,
                    self.sandbox_from_id_fn,
                    key[0],
                    key[1],
                )
            }
        with ThreadPoolExecutor(max_workers=min(6, len(unique_pairs))) as executor:
            states = list(
                executor.map(
                    lambda key: probe_sandbox_liveness(
                        self.client_for_profile_fn,
                        self.sandbox_from_id_fn,
                        key[0],
                        key[1],
                    ),
                    unique_pairs,
                )
            )
        return dict(zip(unique_pairs, states))

    def _to_app_view(
        self,
        app: FactoryAppRecord,
        snapshots: dict[str, dict[str, Any]],
        *,
        liveness_cache: dict[tuple[str, str | None], Literal["running", "terminated", "unknown"]] | None = None,
    ) -> FactoryAppView:
        snap = snapshots.get(app.sandbox_id or "") if app.sandbox_id else None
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
        )

    def get_app_with_status(self, app_id: str, *, profile: str | None = None) -> FactoryAppView | None:
        """Loads a single Factory App enriched with live sandbox running/stopped state."""
        app = self.store.get_app(app_id)
        if app is None:
            return None
        snapshots = self._snapshot_index(profile=profile or app.profile)
        return self._to_app_view(app, snapshots)

    def list_apps_with_status(self, *, profile: str | None = None) -> list[FactoryAppView]:
        """Lists Factory Apps, auto-pruning ready apps whose sandbox is confirmed terminated."""
        apps = self.store.list_apps()
        probe_pairs = [
            (app.sandbox_id, app.profile)
            for app in apps
            if app.status == "ready" and app.sandbox_id
        ]
        liveness_cache = self._probe_sandboxes_liveness(probe_pairs)
        terminated_sandboxes = list(
            dict.fromkeys(
                sandbox_id
                for (sandbox_id, _prof), state in liveness_cache.items()
                if state == "terminated"
            )
        )

        pruned_sandboxes: set[str] = set()
        if terminated_sandboxes:
            try:
                with activity("Prune terminated sandbox apps"):
                    for sandbox_id in terminated_sandboxes:
                        self.store.delete_apps_for_sandbox(sandbox_id, keep_provisioning=True)
                        pruned_sandboxes.add(sandbox_id)
            except Exception as exc:
                logger.debug("Skipping terminated app pruning during maintenance or admission error: %s", exc)

        remaining = self.store.list_apps() if pruned_sandboxes else apps
        snapshots = self._snapshot_index(profile=profile)
        return [self._to_app_view(app, snapshots, liveness_cache=liveness_cache) for app in remaining]

    def list_primes_with_status(self, *, profile: str | None = None) -> list[PrimeSandboxView]:
        """Lists tracked Prime Sandboxes enriched with live running status and hosted app counts."""
        if hasattr(self.store, "list_apps_and_primes"):
            apps, primes = self.store.list_apps_and_primes()
        else:
            primes = self.store.list_primes()
            apps = self.store.list_apps()
        apps_by_sb: dict[str, list[str]] = {}
        for item in apps:
            if item.sandbox_id:
                apps_by_sb.setdefault(item.sandbox_id, []).append(item.app_id)

        filtered_primes = [prime for prime in primes if not (profile and prime.profile != profile)]
        probe_pairs = [
            (prime.sandbox_id, prime.profile)
            for prime in filtered_primes
            if prime.status not in ("provisioning", "failed", "stopped") and prime.sandbox_id
        ]
        liveness_cache = self._probe_sandboxes_liveness(probe_pairs)

        views: list[PrimeSandboxView] = []
        for prime in filtered_primes:
            if prime.status == "provisioning":
                runtime_status: Literal["provisioning", "running", "stopped", "failed"] = "provisioning"
            elif prime.status == "failed":
                runtime_status = "failed"
            elif prime.status == "stopped":
                runtime_status = "stopped"
            elif prime.sandbox_id and liveness_cache.get((prime.sandbox_id, prime.profile)) == "running":
                runtime_status = "running"
            else:
                runtime_status = "stopped"
            hosted = apps_by_sb.get(prime.sandbox_id or "", []) if prime.sandbox_id else []
            views.append(
                PrimeSandboxView(
                    **prime.model_dump(),
                    runtime_status=runtime_status,
                    app_count=len(hosted),
                    app_ids=hosted,
                )
            )
        return views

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

    def delete_factory_app(self, app_id: str, *, terminate_active_sandbox: bool = False) -> bool:
        """Deletes a Factory App record and cleans up its workspace without killing a Prime Sandbox."""
        app = self.store.get_app(app_id)
        if app is None:
            return False
        sb = self._get_running_sandbox(app.sandbox_id, app.profile) if app.sandbox_id else None
        if sb is not None:
            is_prime = app.prime_key is not None or is_prime_sandbox_id(self.store, app.sandbox_id)
            if terminate_active_sandbox and not is_prime:
                self._terminate_quietly(app.sandbox_id, profile=app.profile, reason=f"delete:{app_id}")
            else:
                try:
                    cleanup_app_workspace(
                        sb,
                        app.workspace_path or app.repo_base_path or f"/root/{app.slug}",
                        dev_port=app.dev_port,
                        repo_base_dir=app.repo_base_path,
                        keep_base_repo=has_sibling_repo_app(self.store, app),
                    )
                except Exception as exc:
                    logger.warning("Failed cleaning workspace /root/%s on delete: %s", app.slug, exc)
        return self.store.delete_app(app_id)
