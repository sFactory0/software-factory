"""Privileged one-shot operator commands inside a worker image with state mounts."""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import shutil
import sys
import tempfile

from dotenv import dotenv_values
from sandbox import host_ssh
from sandbox.backend_addresses import DEFAULT_DEPLOYMENT_BACKEND_URL
from sandbox.deployment_host import DeploymentStore, SnapshotStore, create_backup, import_archive, restore_backup
from sandbox.deployments import _handoff
from sandbox.factory_reservations import ReservationLedger


STATUS_RECENT_JOBS = 5


def _status_report(control: dict, records, *, full: bool) -> dict:
    """The control block and the most recent jobs; ``full`` keeps every job with its log lines (``status --all``)."""
    jobs = [record.model_dump() for record in records]
    recovery = [job for job in jobs if job.get("recovery_required")]
    if full:
        return {"control": control, "jobs": jobs, "recovery_required": recovery}
    return {
        "control": control,
        "jobs_total": len(jobs),
        "jobs": [_without_log(job) for job in jobs[-STATUS_RECENT_JOBS:]],
        "recovery_required": [_without_log(job) for job in recovery],
        "full_history": "modal-sandbox deployment status --all",
    }


def _without_log(job: dict) -> dict:
    """A job record without its log lines; ``log_lines`` keeps the count so a reader knows there is more."""
    summary = {key: value for key, value in job.items() if key != "logs"}
    summary["log_lines"] = len(job.get("logs") or [])
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="deployment-backend-operator")
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status")
    status.add_argument("--all", action="store_true", help="Print every job with its log lines, not the summary")
    commands.add_parser("pause")
    commands.add_parser("resume")
    refresh = commands.add_parser("refresh-config")
    refresh.add_argument("path")
    waiting_refresh = commands.add_parser("refresh")
    waiting_refresh.add_argument("kind")
    waiting_refresh.add_argument("job_id")
    waiting_refresh.add_argument("--action", choices=("build", "deployment"), required=True)
    backup = commands.add_parser("backup")
    backup.add_argument("--recipient", required=True)
    restore = commands.add_parser("restore")
    restore.add_argument("--identity")
    commands.add_parser("import")
    commands.add_parser("upgrade-check")
    commands.add_parser("handoff-quiescent")
    commands.add_parser("handoff-status")
    commands.add_parser("handoff-clear")
    handoff_complete = commands.add_parser("handoff-complete")
    handoff_complete.add_argument("--job", required=True)
    handoff_complete.add_argument("--commit", required=True)
    handoff_complete.add_argument("--fingerprint")
    handoff_fail = commands.add_parser("handoff-fail")
    handoff_fail.add_argument("--reason", required=True)
    handoff_fail.add_argument("--keep-paused", action="store_true")
    accept = commands.add_parser("accept")
    accept.add_argument("kind")
    accept.add_argument("job_id")
    rollback_command = commands.add_parser("rollback")
    rollback_command.add_argument("kind")
    rollback_command.add_argument("job_id")
    args = parser.parse_args(argv)
    store, snapshots = DeploymentStore(), SnapshotStore()
    if args.command == "status":
        print(json.dumps(_status_report(store.control_status(), store.list_jobs(), full=args.all), sort_keys=True))
    elif args.command == "pause":
        store.set_enabled(False)
        store.set_submissions(False)
    elif args.command == "resume":
        if _handoff.pending(store):
            raise RuntimeError("A Deployment Backend handoff is in progress; it completes or fails on its own.")
        if not store.control_status().get("active_config"):
            raise RuntimeError("Refresh or import configuration before enabling deployment jobs.")
        store.set_enabled(True)
        store.set_submissions(True)
    elif args.command == "refresh":
        record = store.request_refresh(args.kind, args.job_id, args.action)
        print(json.dumps(record.model_dump(), sort_keys=True))
    elif args.command == "refresh-config":
        values = {key: value for key, value in dotenv_values(args.path, interpolate=False).items() if value is not None}
        encoded_key = None
        for name in host_ssh.names(host_ssh.PRIVATE_KEY_B64):
            candidate = values.pop(name, None)
            if encoded_key is None and candidate:
                encoded_key = candidate
        if encoded_key:
            values[host_ssh.PRIVATE_KEY] = base64.b64decode(encoded_key, validate=True).decode("utf-8")
        values["DEPLOYMENT_BACKEND_URL"] = DEFAULT_DEPLOYMENT_BACKEND_URL
        from sandbox.bootstrap_config import deployment_values
        identity = snapshots.put(deployment_values(values))
        store.activate_config(identity)
        print(identity)
    elif args.command == "backup":
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "deployment-backup.age"
            create_backup(store, snapshots, path, age_recipient=args.recipient)
            sys.stdout.buffer.write(path.read_bytes())
    elif args.command in {"restore", "import"}:
        store.set_enabled(False)
        store.set_submissions(False)
        with tempfile.NamedTemporaryFile(dir="/tmp", prefix="operator-archive-", delete=False) as stream:
            shutil.copyfileobj(sys.stdin.buffer, stream)
            archive_path = Path(stream.name)
        try:
            if args.command == "restore":
                restore_backup(store, snapshots, archive_path, age_identity=args.identity)
            else:
                import_archive(store, snapshots, archive_path)
            store.set_enabled(False)
            store.set_submissions(False)
        finally:
            archive_path.unlink(missing_ok=True)
    elif args.command == "handoff-quiescent":
        reason = _handoff.blocker(store, reservations=ReservationLedger().status())
        if reason:
            raise RuntimeError(f"The Factory Host is busy: {reason}.")
    elif args.command == "handoff-status":
        print(json.dumps(_handoff.pending(store), sort_keys=True))
    elif args.command == "handoff-complete":
        _handoff.complete(store, job_id=args.job, commit=args.commit, fingerprint=args.fingerprint)
    elif args.command == "handoff-fail":
        _handoff.fail(store, reason=args.reason, keep_paused=args.keep_paused)
    elif args.command == "handoff-clear":
        _handoff.clear(store)
    elif args.command == "accept":
        from sandbox.deployment_host import _acceptance
        evidence = json.loads(sys.stdin.read())
        print(json.dumps(_acceptance.accept(args.kind, args.job_id, evidence, store=store), sort_keys=True, default=str))
    elif args.command == "rollback":
        from sandbox.deployment_host import _rollback
        print(json.dumps(_rollback.rollback(args.kind, args.job_id, store=store), sort_keys=True, default=str))
    elif args.command == "upgrade-check":
        status = store.control_status()
        active = [j.deploy_id for j in store.list_jobs() if j.status not in {"ready", "failed", "partial", "waiting"}]
        if active or status.get("maintenance_owner"):
            raise RuntimeError("Cannot upgrade while deployment jobs or maintenance are active.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Deployment operator failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
