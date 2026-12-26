"""Checkpoint-aware, explicit recovery for interrupted host deployments."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile
import time

import httpx

from ._store import DeploymentStore
from ._execution import bound_environment
from sandbox.caddy_wildcard import resolve_apps_base_domain
from sandbox.deployments._configuration import load_snapshot
from sandbox.deployments._progress import ProviderWaitFailed, WaitingForProvider
from sandbox.deployments._runtime import DeploymentRuntime
from sandbox.deployments._source import validate_commit
from sandbox.deployments._kinds import DEPLOY_KINDS
from sandbox.host_api import resolve_host_api_origin
from sandbox.resources_deploy import verify_resources_health
from sandbox.staging_deploy import staging_revision
from ._locks import remote_target_lock, target_lock


def _http_json(url: str, auth=None):
    response = httpx.get(url, auth=auth, timeout=15, follow_redirects=False)
    response.raise_for_status()
    return response.json()


def _dashboard_state(values: dict[str, str], commit: str, *, runtime=None) -> tuple[dict, dict]:
    del runtime
    domain = resolve_apps_base_domain(None, dotenv=values)
    auth = (values["WEB_UI_USERNAME"], values["WEB_UI_PASSWORD"])
    api_origin = resolve_host_api_origin(domain, dotenv=values)
    backend = _http_json(f"{api_origin}/api/version", auth=auth)
    if backend.get("commit") != commit:
        raise RuntimeError(f"Factory Backend reports {backend.get('commit')!r}; expected {commit!r}.")
    if backend.get("dirty") or not backend.get("maintenance_tracking"):
        state = "a dirty working tree" if backend.get("dirty") else "maintenance tracking disabled"
        raise RuntimeError(
            f"Factory Backend reports {state}; deploy it cleanly on the Factory Host or from a factory-repository "
            f"Development Sandbox through the Factory Host with `modal-sandbox infra dashboard --commit {commit}` "
            f"before recovering."
        )
    return backend, {}


def _wait_dashboard(values: dict[str, str], commit: str, timeout: float = 180, *, runtime=None):
    end = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < end:
        try:
            return _dashboard_state(values, commit, runtime=runtime)
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            last_error = exc
            time.sleep(3)
    raise RuntimeError(f"Factory Backend/Dashboard failed verification for {commit}: {last_error}")


def _recover_dashboard(record, values, outcome):
    runtime = DeploymentRuntime(lambda _line: None)
    desired = record.commit
    validate_commit(desired)
    try:
        current = runtime.version()["commit"]
    except (httpx.HTTPError, RuntimeError, ValueError):
        current = None
    if outcome == "finalized":
        if current != desired:
            raise RuntimeError("Finalization requires the desired Factory Backend revision to be live.")
        runtime.verify_backend(desired)
        _wait_dashboard(values, desired, runtime=runtime)
        if hasattr(runtime, "release_vercel_dashboards"):
            runtime.release_vercel_dashboards(desired, kinds=["dashboard"])
        return "finalized"

    previous = record.previous_commit
    # A dashboard-only retry records its live backend as previous_commit once verified; it still clears the same way.
    if (not previous or record.dashboard_only) and record.status in {"queued", "cloning", "building", "draining"} \
            and outcome == "failed":
        if current is None:
            raise RuntimeError("Verify or restore the existing backend before clearing this interrupted job.")
        _wait_dashboard(values, current, runtime=runtime)
        return "failed"
    if not previous or record.dashboard_only:
        raise RuntimeError("This record lacks a complete previous-release checkpoint for automatic restoration.")
    validate_commit(previous)
    if outcome == "restored":
        if record.backend_verified:
            raise RuntimeError("The new backend was verified; finalize its dashboard instead of restoring an earlier backend.")
        if current != previous:
            if not record.previous_config_secret:
                raise RuntimeError("The previous backend configuration snapshot is unavailable.")
            with tempfile.TemporaryDirectory(prefix="factory-restore-") as tmp:
                source = runtime.checkout(Path(tmp) / "release", previous)
                runtime.stop_backend()
                runtime.deploy_backend(source, record.previous_config_secret)
                runtime.verify_backend(previous)
        _wait_dashboard(values, previous, runtime=runtime)
        return "restored"

    if outcome == "failed":
        if current != previous:
            raise RuntimeError("A failed outcome is safe only when the prior Factory Backend revision is live.")
        _wait_dashboard(values, previous, runtime=runtime)
        return "failed"
    raise ValueError("Unsupported dashboard recovery outcome")


def _recover_resources(record, values, outcome):
    domain = resolve_apps_base_domain(None, dotenv=values)
    target = f"https://resources.{domain}"
    expected = record.commit
    if outcome == "finalized":
        validate_commit(expected)
        verify_resources_health(target, expected)
        return "finalized"
    if outcome == "failed":
        payload = _http_json(f"{target}/api/health")
        live = payload.get("resources_commit")
        if not re.fullmatch(r"[0-9a-f]{40}", str(live or "")) or live == expected:
            raise RuntimeError("Failed outcome requires a healthy live Resources revision different from this job.")
        verify_resources_health(target, live)
        return "failed"
    raise ValueError("Resources recovery supports finalized or failed")


def _recover_staging(record, values, outcome):
    """A staging job has no rollback: finalize it at its commit, or record it failed while another revision serves."""
    expected = record.commit
    validate_commit(expected)
    live = staging_revision()
    if outcome == "finalized":
        if live != expected:
            raise RuntimeError(f"Staging Factory reports {live or 'no commit'}; expected {expected}.")
        return "finalized"
    if not re.fullmatch(r"[0-9a-f]{40}", live or "") or live == expected:
        raise RuntimeError("Failed outcome requires a healthy Staging Factory at a different revision than this job.")
    return "failed"


def _recover_docs(record, values, outcome):
    domain = resolve_apps_base_domain(None, dotenv=values)
    payload = _http_json(f"https://docs.{domain}/deploy-info.json")
    live = payload.get("commit")
    if not re.fullmatch(r"[0-9a-f]{40}", str(live or "")):
        raise RuntimeError("Factory Docs deploy-info.json did not report a valid commit.")
    if outcome == "published" and live == record.commit:
        return "finalized"
    if outcome == "not_published" and live != record.commit:
        return "failed"
    raise RuntimeError(f"Factory Docs currently reports {live}; it does not support outcome {outcome!r}.")


def recover(kind: str, deploy_id: str, outcome: str, *, store=None):
    """Verifies actual target health/checkpoints before clearing recovery ownership."""
    database = store or DeploymentStore()
    with target_lock(kind, blocking=False):
        record = database.get(kind, deploy_id)
        if record is None:
            raise KeyError(f"Deployment {kind}/{deploy_id} not found")
        if not record.recovery_required:
            raise ValueError("This deployment does not require recovery")
        if kind == "docs" and outcome not in {"published", "not_published"}:
            raise ValueError("Docs recovery requires --outcome published|not_published")
        if kind == "staging" and outcome not in {"finalized", "failed"}:
            raise ValueError("Staging recovery requires --outcome finalized|failed")
        if kind == "resources" and outcome not in {"finalized", "failed"}:
            raise ValueError("Resources recovery requires --outcome finalized|failed")
        if kind == "dashboard" and outcome not in {"finalized", "restored", "failed"}:
            raise ValueError("Dashboard recovery requires --outcome finalized|restored|failed")
        values = load_snapshot(record.config_id) if record.config_id else {}
        with bound_environment(values, deploy_id), remote_target_lock(kind, values):
            runtime = None
            if kind == "dashboard":
                runtime = DeploymentRuntime(lambda _line: None)
                owner = runtime.maintenance_status().get("owner")
                if owner not in (None, deploy_id):
                    raise RuntimeError("Another deployment owns Factory Backend maintenance.")
            try:
                resolved = {
                    "dashboard": _recover_dashboard,
                    "resources": _recover_resources,
                    "docs": _recover_docs,
                    "staging": _recover_staging,
                }[kind](record, values, outcome)
            except WaitingForProvider as waiting:
                if kind == "dashboard":
                    owner = runtime.maintenance_status().get("owner")
                    if owner not in (None, deploy_id):
                        raise RuntimeError("Another deployment owns Factory Backend maintenance.")
                    if owner == deploy_id:
                        runtime.open_maintenance(deploy_id)
                checkpoint = waiting.checkpoint.touched(backend_verified=kind == "dashboard", host_verified=True)
                fields = {"backend_verified": True} if kind == "dashboard" else {}
                return database.resolve_recovery(
                    kind, deploy_id, outcome="finalized", status="waiting",
                    release_admission=kind == "dashboard",
                    error=None, waiting_checkpoint=checkpoint.model_dump(),
                    append_logs=[f"Target health and checkpoint verified; {waiting.message}"],
                    **fields,
                )
            except ProviderWaitFailed as failed:
                if kind == "dashboard":
                    owner = runtime.maintenance_status().get("owner")
                    if owner not in (None, deploy_id):
                        raise RuntimeError("Another deployment owns Factory Backend maintenance.")
                    if owner == deploy_id:
                        runtime.open_maintenance(deploy_id)
                return database.resolve_recovery(
                    kind, deploy_id, outcome="failed", status="partial" if kind == "dashboard" else "failed",
                    release_admission=kind == "dashboard",
                    error=str(failed), waiting_checkpoint=failed.checkpoint.model_dump(),
                    append_logs=[f"Provider wait failed after recovery verification: {failed}"],
                    **({"backend_verified": True} if kind == "dashboard" else {}),
                )
            if kind == "dashboard":
                owner = runtime.maintenance_status().get("owner")
                if owner not in (None, deploy_id):
                    raise RuntimeError("Another deployment owns Factory Backend maintenance.")
                if owner == deploy_id:
                    runtime.open_maintenance(deploy_id)
        status = "ready" if resolved in {"finalized"} else "failed"
        checkpoint = {"backend_verified": True} if kind == "dashboard" and resolved == "finalized" else {}
        return database.resolve_recovery(
            kind, deploy_id, outcome=resolved, status=status,
            release_admission=kind == "dashboard",
            error=None if status == "ready" else f"Operator verified recovery outcome: {resolved}",
            append_logs=[f"Target health and checkpoint verified; recorded recovery outcome: {resolved}."],
            **checkpoint,
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description="Inspect or explicitly recover interrupted deployments")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="List deployments requiring recovery")
    command = sub.add_parser("recover")
    command.add_argument("kind", choices=[kind.name for kind in DEPLOY_KINDS])
    command.add_argument("deploy_id")
    command.add_argument("--outcome", required=True, help="Verified final outcome; docs: published|not_published")
    args = parser.parse_args(argv)
    store = DeploymentStore()
    if args.command == "list":
        for record in store.list_jobs():
            if record.recovery_required:
                print(json.dumps(record.model_dump(), sort_keys=True))
        return 0
    result = recover(args.kind, args.deploy_id, args.outcome, store=store)
    print(json.dumps(result.model_dump(), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
