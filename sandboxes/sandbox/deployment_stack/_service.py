"""Orchestrates Core Deployment Stack upgrades from the Factory Dashboard (ADR 0215 amendment)."""

from __future__ import annotations

from collections.abc import Callable
import os
import threading
import time
import uuid

import httpx

from sandbox.apps._models import utc_now_iso
from sandbox.deployments._source import validate_commit

from ._host import HostExecutor, _runtime_values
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
    role = (os.environ.get("FACTORY_INSTANCE_ROLE") or "live").strip().lower()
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
        response = httpx.get("http://deployment-backend-api:8000/health", timeout=5, follow_redirects=False)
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


def _default_vercel_release(
    service_getter, commit: str, log: Callable[[str], None],
    input_fingerprints: dict[str, str] | None = None,
) -> dict:
    service = service_getter() if callable(service_getter) else service_getter
    if service is None:
        raise RuntimeError("Vercel dashboard hosting is not configured on the Factory Backend.")
    service.deploy(commit, kinds=["deployer"], input_fingerprints=input_fingerprints)
    log(f"Release Vercel Deployment Dashboard submitted for {commit[:7]}")
    deadline = time.monotonic() + 900
    while True:
        status = service.refresh(kinds=["deployer"])
        data = status.get("data") if isinstance(status, dict) and isinstance(status.get("data"), dict) else {}
        deployment = (data.get("deployments") or {}).get("deployer") if isinstance(data, dict) else None
        state = str((deployment or {}).get("state") or "").upper()
        if state in _FAILED_STATES:
            raise RuntimeError(f"Vercel Deployment Dashboard deployment ended in {state}.")
        if isinstance(deployment, dict) and deployment.get("verified"):
            log("Vercel Deployment Dashboard is verified at the pinned commit.")
            return {"verified": True}
        if status.get("error"):
            raise RuntimeError(str(status["error"]))
        if time.monotonic() >= deadline:
            raise TimeoutError("Vercel Deployment Dashboard did not become ready within 900s.")
        time.sleep(10)


class DeploymentStackService:
    """One durable Core Deployment Stack run at a time, recorded in Factory Backend's store."""

    def __init__(
        self,
        store: DeploymentStackStore,
        *,
        host_factory: Callable[[Callable[[str], None]], object] | None = None,
        probe: Callable[[], dict] | None = None,
        resolve_main: Callable[[], str] | None = None,
        vercel_release: Callable[[str, Callable[[str], None]], dict] | None = None,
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
            (lambda commit, log, input_fingerprints=None: _default_vercel_release(
                vercel_dashboards_getter, commit, log, input_fingerprints=input_fingerprints,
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

    def _guard_start(self) -> dict:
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
        return payload

    def start(self, commit: str | None = None) -> DeploymentStackRun:
        payload = self._guard_start()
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
            error=None, log_lines=["Retrying the Vercel Deployment Dashboard release."],
        )
        if updated is None:
            raise DeploymentStackConflict("The Core Deployment Stack run is no longer available.")
        self._start_thread(lambda: self._finish_vercel(run_id, updated.commit))
        return updated

    def _update(self, run_id: str, *, log_lines: list[str] | None = None, **fields):
        with self._lock:
            payload = self.store.load()
            raw = payload.get("latest_run")
            if not isinstance(raw, dict) or raw.get("run_id") != run_id:
                return None
            if log_lines:
                raw["logs"] = (list(raw.get("logs") or []) + list(log_lines))[-200:]
            raw.update(fields)
            raw["updated_at"] = self._clock()
            payload["latest_run"] = raw
            payload["target_commit"] = raw.get("commit") or payload.get("target_commit")
            self.store.save(payload)
            return DeploymentStackRun.model_validate(raw)

    def _log(self, run_id: str, line: str) -> None:
        if line and line.strip():
            self._update(run_id, log_lines=[line.strip()])

    def _run(self, run_id: str, commit: str) -> None:
        try:
            host = self._host_factory(lambda line: self._log(run_id, line))
            handle = host.start(run_id, commit, lambda line: self._log(run_id, line))
            release_version = getattr(handle, "release_version", None) or getattr(host, "release_version", None)
            if release_version:
                self._update(run_id, release_version=release_version)
            marker = getattr(handle, "deployer_input_fingerprint", None) or getattr(
                host, "deployer_input_fingerprint", None,
            )
            if isinstance(marker, str) and marker.strip():
                self._update(run_id, deployer_input_fingerprint=marker.strip())
            deadline = time.monotonic() + self._host_timeout
            last_label = "Queued Core Deployment Stack deployment"
            while True:
                raw = handle.poll() if hasattr(handle, "poll") else {}
                status = str(raw.get("STATUS") or "running").lower()
                label = str(raw.get("LABEL") or last_label)
                host_verified = str(raw.get("HOST_VERIFIED") or "false").lower() == "true"
                if label != last_label:
                    self._update(run_id, current_label=label, host_verified=host_verified)
                    last_label = label
                if status == "ready":
                    self._update(run_id, host_verified=True, current_label="Releasing Vercel Deployment Dashboard")
                    break
                if status == "failed":
                    tail = handle.log_tail() if hasattr(handle, "log_tail") else []
                    self._update(
                        run_id, status="failed", current_label="Core Deployment Stack deployment failed",
                        error=str(raw.get("ERROR") or "The host Core Deployment Stack upgrade failed."),
                        log_lines=tail[-20:],
                    )
                    return
                if time.monotonic() >= deadline:
                    raise TimeoutError("Core Deployment Stack host upgrade timed out.")
                time.sleep(self._poll_interval)
            self._finish_vercel(run_id, commit)
        except Exception as exc:  # noqa: BLE001 - a durable failed run records the error
            self._update(
                run_id, status="failed", current_label="Core Deployment Stack deployment failed",
                error=str(exc).strip() or type(exc).__name__,
            )

    def _finish_vercel(self, run_id: str, commit: str) -> None:
        try:
            log = lambda line: self._log(run_id, line)
            log(f"Releasing Vercel Deployment Dashboard for {commit[:7]}")
            latest = self._latest()
            marker = latest.deployer_input_fingerprint if latest is not None else None
            markers = {"deployer": marker} if isinstance(marker, str) and marker.strip() else None
            result = self._vercel_release(commit, log, input_fingerprints=markers)
            if isinstance(result, dict) and result.get("verified") is False:
                raise RuntimeError("Vercel Deployment Dashboard verification failed.")
            self._update(
                run_id, status="ready", current_label="Core Deployment Stack is live",
                vercel_verified=True, error=None,
            )
        except Exception as exc:  # noqa: BLE001 - host is verified; record partial for explicit retry
            self._update(
                run_id, status="partial", host_verified=True, vercel_verified=False,
                current_label="Host Core Deployment Stack is verified; Vercel Deployment Dashboard release failed",
                error=str(exc).strip() or type(exc).__name__,
            )


def default_service(vercel_dashboards_getter=None) -> DeploymentStackService:
    from ._store import default_store

    return DeploymentStackService(default_store(), vercel_dashboards_getter=vercel_dashboards_getter)
