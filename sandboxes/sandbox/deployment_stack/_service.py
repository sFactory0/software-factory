"""Orchestrates Core Deployment Stack upgrades from the Factory Dashboard (ADR 0215 amendment)."""

from __future__ import annotations

from collections.abc import Callable
import os
import threading
import uuid

import httpx

from sandbox.apps._models import utc_now_iso
from sandbox.backend_addresses import deployment_backend_origin
from sandbox.deployments._progress import (
    ProviderWaitFailed, WaitingCheckpoint, WaitingForProvider, _now_iso,
)
from sandbox.deployments._source import source_archive, validate_commit

from ._host import HostExecutor, _runtime_values, wait_for_host_status
from ._models import (
    DeploymentStackConflict,
    DeploymentStackRun,
    DeploymentStackStatus,
    DeploymentStackUnavailable,
)
from ._store import DeploymentStackStore

_FAILED_STATES = frozenset({"ERROR", "CANCELED", "CANCELLED"})


def _default_start_thread(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, daemon=True, name="core-deployment-stack").start()


def _available() -> bool:
    # Fail closed: an unset role is not the Production Factory (issue #765, decision 4).
    role = (os.environ.get("FACTORY_INSTANCE_ROLE") or "").strip().lower()
    return (
        os.environ.get("FACTORY_BACKEND_LOCAL") == "1"
        and os.environ.get("FACTORY_LOCAL_FACTORY") != "1"
        and role == "live"
    )


def _configured() -> bool:
    try:
        from sandbox.host_config._factory_host import load

        return load() is not None
    except Exception:  # noqa: BLE001 - an unreadable store means no saved connection
        return False


def _default_probe(values: dict[str, str] | None = None) -> dict[str, str | None]:
    values = values if values is not None else _runtime_values()
    result: dict[str, str | None] = {
        "running_backend_commit": None,
        "running_backend_fingerprint": None,
        "running_dashboard_commit": None,
        "running_dashboard_fingerprint": None,
    }
    try:
        response = httpx.get(f"{deployment_backend_origin()}/health", timeout=5, follow_redirects=False)
        if response.status_code == 200 and isinstance(response.json(), dict):
            payload = response.json()
            result["running_backend_commit"] = str(payload.get("revision") or "").strip() or None
            result["running_backend_fingerprint"] = str(payload.get("fingerprint") or "").strip() or None
    except Exception:  # noqa: BLE001 - an unreachable backend is an unknown running revision
        pass
    base = str(values.get("APPS_BASE_DOMAIN") or "").strip().strip(".")
    if base:
        try:
            response = httpx.get(f"https://deploy.{base}/api/health", timeout=5, follow_redirects=False)
            if response.status_code == 200 and isinstance(response.json(), dict):
                payload = response.json()
                result["running_dashboard_commit"] = str(payload.get("deployer_commit") or "").strip() or None
                result["running_dashboard_fingerprint"] = (
                    str(payload.get("deployer_fingerprint") or "").strip() or None
                )
        except Exception:  # noqa: BLE001 - an unreachable dashboard is an unknown running revision
            pass
    return result


def _default_resolve_main() -> str:
    from sandbox.deployments._source import resolve_main

    return resolve_main(_runtime_values())


def _vercel_checkpoint(
    data: dict | None, *, commit: str, input_fingerprints: dict[str, str] | None = None,
    previous: WaitingCheckpoint | None = None, error: str | None = None,
    refreshed_at: str | None = None,
) -> WaitingCheckpoint:
    deployments = data.get("deployments") if isinstance(data, dict) and isinstance(data.get("deployments"), dict) else {}
    deployment = deployments.get("deployer") if isinstance(deployments, dict) else None
    state = str((deployment or {}).get("state") or "UNKNOWN").upper()
    commits = data.get("deployment_commits") if isinstance(data, dict) and isinstance(data.get("deployment_commits"), dict) else {}
    deployment_id = str((deployment or {}).get("id") or "") if isinstance(deployment, dict) else ""
    if previous is not None:
        base = previous.touched(refresh_requested_at=None)
        ids = dict(base.deployment_ids)
        if deployment_id:
            ids["deployer"] = deployment_id
        return base.touched(
            deployment_ids=ids, deployment_commits={**base.deployment_commits, "deployer": str(commits.get("deployer") or commit)},
            deployment_states={**base.deployment_states, "deployer": state},
            provider_state=state, last_refresh_at=refreshed_at or _now_iso(),
            error=error, host_verified=True,
        )
    return WaitingCheckpoint.create(
        wait_kind="deployment", kind="deployer", stack="core-deployment", commit=commit,
        plan={"input_fingerprints": dict(input_fingerprints or {})},
        deployment_ids={"deployer": deployment_id} if deployment_id else {},
        deployment_commits={"deployer": str(commits.get("deployer") or commit)},
        deployment_states={"deployer": state}, provider_state=state, error=error,
        host_verified=True,
    )


def _stage_pinned_archive(service, commit: str, log: Callable[[str], None]) -> None:
    """Stage the pinned commit's archive for the deploy that exports it (#904).

    The Factory Backend's release exports only a staged archive and never reads GitHub, and nothing else stages one for
    a stack run. The archive is exported with the dashboards path (checkout, then git archive) on submission, because
    HostExecutor's temporary export is deleted when its step returns. It reuses the host step's GitHub access.
    """
    sources = service.sources
    if sources is None:
        raise RuntimeError("Vercel source archive staging is not configured on the Factory Backend.")
    sources.stage(commit, source_archive(commit, _runtime_values()))
    log(f"Staged the source archive of {commit[:7]} for the Vercel Deployment Dashboard.")


def _default_vercel_release(
    service_getter, commit: str, log: Callable[[str], None],
    input_fingerprints: dict[str, str] | None = None, *, checkpoint: WaitingCheckpoint | None = None,
) -> dict:
    """Submit once or check once on explicit Refresh; never polls in a thread."""
    service = service_getter() if callable(service_getter) else service_getter
    if service is None:
        raise RuntimeError("Vercel dashboard hosting is not configured on the Factory Backend.")
    if checkpoint is not None and checkpoint.wait_kind == "deployment" and checkpoint.refresh_requested_at:
        status = service.refresh(kinds=["deployer"])
        data = status.get("data") if isinstance(status, dict) and isinstance(status.get("data"), dict) else {}
        deployment = (data.get("deployments") or {}).get("deployer") if isinstance(data, dict) else None
        state = str((deployment or {}).get("state") or "").upper()
        now = _now_iso()
        if state in _FAILED_STATES:
            message = f"Vercel Deployment Dashboard deployment ended in {state}."
            cp = _vercel_checkpoint(data, commit=commit, previous=checkpoint, error=message, refreshed_at=now)
            return {"status": "failed", "error": message, "checkpoint": cp}
        if state == "READY" and isinstance(deployment, dict) and deployment.get("verified"):
            log("Vercel Deployment Dashboard is verified at the pinned commit.")
            return {"verified": True}
        message = str(status.get("error") or "").strip() or None
        cp = _vercel_checkpoint(data, commit=commit, previous=checkpoint, error=message, refreshed_at=now)
        log(f"Vercel Deployment Dashboard: {state or 'waiting'}")
        return {"status": "waiting", "checkpoint": cp, "error": message}
    _stage_pinned_archive(service, commit, log)
    result = service.deploy(commit, kinds=["deployer"], input_fingerprints=input_fingerprints, clear_absent=True)
    data = result.get("data") if isinstance(result, dict) and isinstance(result.get("data"), dict) else None
    if data is None:
        status = service.status()
        data = status.get("data") if isinstance(status, dict) and isinstance(status.get("data"), dict) else {}
    log(f"Release Vercel Deployment Dashboard submitted for {commit[:7]}; refresh deployment status to verify.")
    cp = _vercel_checkpoint(data, commit=commit, input_fingerprints=input_fingerprints)
    return {"status": "waiting", "checkpoint": cp}


def _host_verified_wait(run: DeploymentStackRun) -> bool:
    """A waiting run whose Factory Host stack is verified and only the Vercel release remains (ADR 0215)."""
    checkpoint = run.waiting_checkpoint
    return bool(run.host_verified or (checkpoint is not None and checkpoint.host_verified))


class DeploymentStackService:
    """One durable Core Deployment Stack run at a time, recorded in Factory Backend's store."""

    def __init__(
        self,
        store: DeploymentStackStore,
        *,
        host_factory: Callable[[Callable[[str], None]], object] | None = None,
        probe: Callable[[], dict] | None = None,
        resolve_main: Callable[[], str] | None = None,
        vercel_release: Callable[..., dict] | None = None,
        vercel_dashboards_getter=None,
        available: Callable[[], bool] | None = None,
        configured: Callable[[], bool] | None = None,
        clock: Callable[[], str] = utc_now_iso,
        start_thread: Callable[[Callable[[], None]], None] = _default_start_thread,
        poll_interval: float = 2.0,
        host_timeout: float = 1800.0,
    ):
        self.store = store
        self._host_factory = host_factory or (lambda log: HostExecutor(log))
        self._probe = probe or _default_probe
        self._resolve_main = resolve_main or _default_resolve_main
        self._vercel_release = vercel_release or (
            (lambda commit, log, input_fingerprints=None, **kwargs: _default_vercel_release(
                vercel_dashboards_getter, commit, log, input_fingerprints=input_fingerprints,
                checkpoint=kwargs.get("checkpoint"),
            ))
        )
        self._available = available or _available
        self._configured = configured or _configured
        self._clock = clock
        self._start_thread = start_thread
        self._poll_interval = poll_interval
        self._host_timeout = host_timeout
        self._lock = threading.Lock()

    def _latest(self, payload: dict | None = None) -> DeploymentStackRun | None:
        payload = payload if payload is not None else self.store.load()
        raw = payload.get("latest_run")
        if not isinstance(raw, dict):
            return None
        try:
            return DeploymentStackRun.model_validate(raw)
        except Exception:  # noqa: BLE001 - ignore unreadable saved state
            return None

    def status(self) -> DeploymentStackStatus:
        payload = self.store.load()
        latest = self._latest(payload)
        active = latest if latest and latest.status == "running" else None
        available, configured = bool(self._available()), bool(self._configured())
        running = self._probe()
        reasons: list[str] = []
        if not available:
            reasons.append("Core Deployment Stack deployment is available only on a Factory Host.")
        elif not configured:
            reasons.append("Save and verify the Factory Host connection in Settings → Connections → Factory Host first.")
        if active is not None:
            reasons.append("A Core Deployment Stack deployment is already running.")
        from sandbox.release_channel import deployment_channel

        try:
            channel = deployment_channel(_runtime_values())
        except Exception:  # noqa: BLE001 - report the default source channel when environment is unreadable
            channel = "source"
        return DeploymentStackStatus(
            available=available,
            configured=configured,
            running_backend_commit=running.get("running_backend_commit"),
            running_backend_fingerprint=running.get("running_backend_fingerprint"),
            running_dashboard_commit=running.get("running_dashboard_commit"),
            running_dashboard_fingerprint=running.get("running_dashboard_fingerprint"),
            target_commit=payload.get("target_commit") or (latest.commit if latest else None),
            deployment_channel=channel,
            target_release_version=payload.get("target_release_version")
            or (latest.release_version if latest else None),
            active_run=active,
            latest_run=latest,
            blocked_reasons=reasons,
        )

    def _guard_start(self, *, supersede: bool = False) -> dict:
        if not self._available():
            raise DeploymentStackUnavailable("Core Deployment Stack deployment is available only on a Factory Host.")
        if not self._configured():
            raise DeploymentStackUnavailable(
                "Save and verify the Factory Host connection in Settings → Connections → Factory Host first."
            )
        payload = self.store.load()
        latest = self._latest(payload)
        if latest is not None and latest.status == "running":
            raise DeploymentStackConflict("A Core Deployment Stack deployment is already running.")
        if latest is not None and latest.status == "waiting":
            # Refuse rather than resume: a superseding run would overwrite the saved Vercel checkpoint of a verified host.
            if _host_verified_wait(latest):
                raise DeploymentStackConflict(
                    "A Core Deployment Stack deployment is waiting for Vercel after its Factory Host stack was verified; "
                    "Refresh deployment status instead of superseding it."
                )
            if not supersede:
                raise DeploymentStackConflict(
                    "A Core Deployment Stack deployment is waiting for provider readiness; "
                    "Refresh build status or Refresh deployment status, or explicitly supersede it."
                )
        return payload

    def start(self, commit: str | None = None, *, supersede: bool = False) -> DeploymentStackRun:
        payload = self._guard_start(supersede=supersede)
        pinned = (commit or "").strip() or self._resolve_main()
        validate_commit(pinned)
        now = self._clock()
        record = DeploymentStackRun(
            run_id=f"stack-{uuid.uuid4().hex[:12]}", status="running", commit=pinned,
            commit_short=pinned[:7], current_label="Queued Core Deployment Stack deployment",
            started_at=now, updated_at=now,
        )
        payload["latest_run"] = record.model_dump()
        payload["target_commit"] = pinned
        self.store.save(payload)
        self._start_thread(lambda: self._run(record.run_id, pinned))
        return record

    def retry(self, run_id: str) -> DeploymentStackRun:
        payload = self.store.load()
        latest = self._latest(payload)
        if latest is None or latest.run_id != run_id:
            raise ValueError("Only the latest Core Deployment Stack run can be retried.")
        if latest.status != "partial" or not latest.host_verified:
            raise DeploymentStackConflict(
                "Only a partial Core Deployment Stack run whose host stack is verified supports Vercel retry."
            )
        updated = self._update(
            run_id, status="running", current_label="Retrying Vercel Deployment Dashboard release",
            error=None, waiting_checkpoint=None,
            log_lines=["Retrying the Vercel Deployment Dashboard release."],
        )
        if updated is None:
            raise DeploymentStackConflict("The Core Deployment Stack run is no longer available.")
        self._start_thread(lambda: self._finish_vercel(run_id, updated.commit))
        return updated

    def refresh(self, run_id: str, action: str) -> DeploymentStackRun:
        """Queue one explicit Refresh continuation for the requested waiting scope."""
        if action not in {"build", "deployment"}:
            raise ValueError("Refresh action must be build or deployment.")
        payload = self.store.load()
        latest = self._latest(payload)
        if latest is None or latest.run_id != run_id:
            raise ValueError("Only the latest Core Deployment Stack run can be refreshed.")
        if latest.status != "waiting" or latest.waiting_checkpoint is None:
            raise DeploymentStackConflict("Only a waiting Core Deployment Stack run supports an explicit Refresh.")
        checkpoint = latest.waiting_checkpoint
        if checkpoint.wait_kind != action:
            raise DeploymentStackConflict(
                f"This run is waiting for {checkpoint.wait_kind} status, not {action} status."
            )
        now = self._clock()
        checkpoint = checkpoint.touched(refresh_requested_at=now, updated_at=now)
        label = "Refreshing build status" if action == "build" else "Refreshing deployment status"
        updated = self._update(
            run_id, status="running", current_label=label, error=None,
            waiting_checkpoint=checkpoint.model_dump(),
            log_lines=[f"Explicit Refresh {action} status requested."],
        )
        if updated is None:
            raise DeploymentStackConflict("The Core Deployment Stack run is no longer available.")
        if action == "deployment":
            self._start_thread(lambda: self._finish_vercel(run_id, updated.commit, checkpoint=checkpoint))
        else:
            self._start_thread(lambda: self._run(run_id, updated.commit, checkpoint=checkpoint))
        return updated

    def _update(self, run_id: str, *, log_lines: list[str] | None = None, **fields):
        with self._lock:
            payload = self.store.load()
            raw = payload.get("latest_run")
            if not isinstance(raw, dict) or raw.get("run_id") != run_id:
                return None
            if log_lines:
                raw["logs"] = (list(raw.get("logs") or []) + list(log_lines))[-200:]
            for key, value in list(fields.items()):
                if hasattr(value, "model_dump"):
                    fields[key] = value.model_dump()
            raw.update(fields)
            raw["updated_at"] = self._clock()
            payload["latest_run"] = raw
            payload["target_commit"] = raw.get("commit") or payload.get("target_commit")
            self.store.save(payload)
            return DeploymentStackRun.model_validate(raw)

    def _log(self, run_id: str, line: str) -> None:
        if line and line.strip():
            self._update(run_id, log_lines=[line.strip()])

    def _waiting_run(self, run_id: str, checkpoint: WaitingCheckpoint, *, message: str = "") -> None:
        label = (
            f"Waiting for GitHub image build ({checkpoint.commit[:7]}) — Refresh build status"
            if checkpoint.wait_kind == "build"
            else f"Waiting for Vercel Deployment Dashboard ({checkpoint.commit[:7]}) — Refresh deployment status"
        )
        self._update(
            run_id, status="waiting", waiting_checkpoint=checkpoint, current_label=label,
            error=checkpoint.error, log_lines=[message] if message else None,
        )

    def _run(self, run_id: str, commit: str, *, checkpoint: WaitingCheckpoint | None = None) -> None:
        try:
            host = self._host_factory(lambda line: self._log(run_id, line))
            if checkpoint is None:
                handle = host.start(run_id, commit, lambda line: self._log(run_id, line))
            else:
                handle = host.start(run_id, commit, lambda line: self._log(run_id, line), checkpoint=checkpoint)
            release_version = getattr(handle, "release_version", None) or getattr(host, "release_version", None)
            if release_version:
                self._update(run_id, release_version=release_version)
            marker = getattr(handle, "deployer_input_fingerprint", None) or getattr(
                host, "deployer_input_fingerprint", None,
            )
            if isinstance(marker, str) and marker.strip():
                self._update(run_id, deployer_input_fingerprint=marker.strip())
            if checkpoint is not None:
                self._update(run_id, waiting_checkpoint=None)

            def progress(_raw: dict[str, str], label: str, host_verified: bool) -> None:
                self._update(run_id, current_label=label, host_verified=host_verified)

            raw = wait_for_host_status(
                handle, timeout=self._host_timeout, poll_interval=self._poll_interval,
                on_progress=progress,
            )
            status = str(raw.get("STATUS") or "running").lower()
            if status == "failed":
                tail = handle.log_tail() if hasattr(handle, "log_tail") else []
                self._update(
                    run_id, status="failed", current_label="Core Deployment Stack deployment failed",
                    error=str(raw.get("ERROR") or "The host Core Deployment Stack upgrade failed."),
                    log_lines=tail[-20:],
                )
                return
            self._update(run_id, host_verified=True, current_label="Releasing Vercel Deployment Dashboard")
            self._finish_vercel(run_id, commit)
        except WaitingForProvider as waiting:
            cp = waiting.checkpoint.touched(host_verified=False, backend_verified=False)
            self._waiting_run(run_id, cp, message=waiting.message)
        except ProviderWaitFailed as failed:
            cp = failed.checkpoint.touched(host_verified=False, backend_verified=False, error=str(failed))
            self._update(
                run_id, status="failed", waiting_checkpoint=cp, current_label="Core Deployment Stack deployment failed",
                error=str(failed), log_lines=[f"❌ {failed}"],
            )
        except Exception as exc:  # noqa: BLE001 - a durable failed run records the error
            self._update(
                run_id, status="failed", current_label="Core Deployment Stack deployment failed",
                error=str(exc).strip() or type(exc).__name__,
            )

    def _finish_vercel(self, run_id: str, commit: str, *, checkpoint: WaitingCheckpoint | None = None) -> None:
        try:
            log = lambda line: self._log(run_id, line)
            log(f"Releasing Vercel Deployment Dashboard for {commit[:7]}")
            latest = self._latest()
            marker = latest.deployer_input_fingerprint if latest is not None else None
            markers = {"deployer": marker} if isinstance(marker, str) and marker.strip() else None
            if checkpoint is None:
                result = self._vercel_release(commit, log, input_fingerprints=markers)
            else:
                result = self._vercel_release(commit, log, input_fingerprints=markers, checkpoint=checkpoint)
            if isinstance(result, dict) and result.get("status") == "waiting":
                raw_cp = result.get("checkpoint")
                cp = raw_cp if isinstance(raw_cp, WaitingCheckpoint) else WaitingCheckpoint.model_validate(raw_cp)
                cp = cp.touched(host_verified=True, error=result.get("error") or cp.error)
                self._waiting_run(run_id, cp)
                return
            if isinstance(result, dict) and result.get("status") == "failed":
                raw_cp = result.get("checkpoint")
                cp = raw_cp if isinstance(raw_cp, WaitingCheckpoint) else WaitingCheckpoint.model_validate(raw_cp)
                message = str(result.get("error") or cp.error or "Vercel Deployment Dashboard release failed.")
                cp = cp.touched(host_verified=True, error=message)
                self._update(
                    run_id, status="partial", host_verified=True, vercel_verified=False,
                    waiting_checkpoint=cp,
                    current_label="Host Core Deployment Stack is verified; Vercel Deployment Dashboard release failed",
                    error=message,
                )
                return
            if isinstance(result, dict) and result.get("verified") is False:
                raise RuntimeError("Vercel Deployment Dashboard verification failed.")
            self._update(
                run_id, status="ready", current_label="Core Deployment Stack is live",
                vercel_verified=True, waiting_checkpoint=None, error=None,
            )
        except Exception as exc:  # noqa: BLE001 - host is verified; record partial for explicit retry
            message = str(exc).strip() or type(exc).__name__
            plan = {"input_fingerprints": markers if 'markers' in locals() and markers else {}}
            cp = checkpoint or WaitingCheckpoint.create(
                wait_kind="deployment", kind="deployer", stack="core-deployment", commit=commit,
                plan=plan, provider_state="failed", error=message, host_verified=True,
            )
            cp = cp.touched(host_verified=True, error=message, provider_state=cp.provider_state or "failed")
            self._update(
                run_id, status="partial", host_verified=True, vercel_verified=False,
                waiting_checkpoint=cp,
                current_label="Host Core Deployment Stack is verified; Vercel Deployment Dashboard release failed",
                error=message,
            )


def default_service(vercel_dashboards_getter=None) -> DeploymentStackService:
    from ._store import default_store

    return DeploymentStackService(default_store(), vercel_dashboards_getter=vercel_dashboards_getter)
