"""Dispatch commands for installing and operating the host deployment stack."""

from __future__ import annotations

import argparse
import base64
import os
from pathlib import Path
import shlex
import subprocess
import sys
from types import SimpleNamespace

from sandbox import host_ssh
from sandbox.backend_addresses import DEFAULT_DEPLOYMENT_BACKEND_URL
from sandbox.infra_deploy import build_ssh_cmd, resolve_vps_ssh_config
from sandbox.config import parse_env_file, resolve_factory_root
from sandbox.app_deploy._config import serialize_dotenv
from sandbox.deployments._kinds import DEPLOY_KINDS
from sandbox.factory_reservations import deploy_kind_scope
from sandbox.factory_reservations._remote import run_reserved
from sandbox.host_key import HostKeyError, explain_ssh_failure
from dotenv import dotenv_values

REMOTE_DIR = "/opt/deployment-backend"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modal-sandbox deployment")
    parser.add_argument("--host", help="Factory Host SSH name (defaults to FACTORY_HOST_SSH_HOST)")
    parser.add_argument("--user", help="SSH user (defaults to FACTORY_HOST_SSH_USER)")
    parser.add_argument("--port", type=int, help="SSH port")
    parser.add_argument("--key", help="SSH private key path")
    parser.add_argument("--local-dir", type=Path, help="Operate against an already installed local stack directory")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "pause", "resume", "refresh-config", "refresh", "backup", "restore", "import", "recover",
                 "export-modal", "handoff-status", "handoff-clear", "accept", "rollback"):
        command = commands.add_parser(name)
        if name == "status":
            command.add_argument("--all", action="store_true", help="Print every job with its log lines, not the summary")
        if name in {"accept", "rollback"}:
            command.add_argument("kind", choices=["dashboard"])
            command.add_argument("job_id")
        if name == "accept":
            command.add_argument("--evidence", type=Path, required=True,
                                 help="Acceptance evidence JSON: run, checklist results, and evidence links")
        if name in {"backup", "restore", "import"}:
            command.add_argument("archive", type=Path)
        if name == "import":
            command.add_argument("--env-file", type=Path, default=Path(".env"), help="New host configuration to activate after import")
        if name == "backup":
            command.add_argument("--recipient", required=True, help="age recipient for off-host encryption")
        if name == "restore":
            command.add_argument("--identity", required=True, help="age identity file on the Factory Host")
        if name == "refresh-config":
            command.add_argument("--env-file", type=Path, default=Path(".env"))
        if name == "refresh":
            command.add_argument("kind", choices=[kind.name for kind in DEPLOY_KINDS])
            command.add_argument("job_id")
            command.add_argument("--action", choices=("build", "deployment"), required=True)
        if name == "recover":
            command.add_argument("kind", choices=[kind.name for kind in DEPLOY_KINDS], nargs="?")
            command.add_argument("job_id", nargs="?")
            command.add_argument("--outcome", choices=("finalized", "restored", "failed", "published", "not_published"))
        if name == "export-modal":
            command.add_argument("--output", type=Path, required=True)
            command.add_argument("--recipient", required=True)
            command.add_argument("--identity", required=True)
    return parser


def _run(args: argparse.Namespace, remote_dir: str) -> int:
    def execute(command: str, *, input_bytes: bytes | None = None, capture: bool = False):
        if args.local_dir:
            return subprocess.run(command, shell=True, cwd=args.local_dir, input=input_bytes,
                                  capture_output=capture, check=False)
        result = subprocess.run(build_ssh_cmd(args.ssh_config, command), input=input_bytes,
                                capture_output=capture, check=False)
        if result.returncode and capture:
            stderr = result.stderr.decode("utf-8", "replace") if isinstance(result.stderr, bytes) else (result.stderr or "")
            note = explain_ssh_failure(stderr, args.ssh_config.host, args.ssh_config.port)
            if note:
                raise HostKeyError(note)
        return result

    compose = (f"docker compose --env-file {shlex.quote(remote_dir + '/.env')} "
               f"--project-name deployment-backend --file {shlex.quote(remote_dir + '/compose.yml')}")
    worker_run = (f"docker compose --env-file {shlex.quote(remote_dir + '/.env')} -p deployment-backend "
                  f"-f {shlex.quote(remote_dir + '/compose.yml')} run --rm --no-deps "
                  f"--volume {shlex.quote(remote_dir + '/.data/snapshots:/snapshots')} "
                  "--entrypoint python dashboard-worker -m sandbox.deployment_cli._operator")

    def operator(command: str, *extra: str, input_bytes: bytes | None = None, capture: bool = False):
        return execute(worker_run + " " + " ".join(shlex.quote(value) for value in (command, *extra)),
                       input_bytes=input_bytes, capture=capture)

    def refresh_configuration(source: Path) -> int:
        source = source.expanduser().resolve()
        if not source.is_file():
            raise ValueError(f"Configuration file not found: {source}")
        values = {key: value for key, value in dotenv_values(source, interpolate=False).items() if value is not None}
        key_path = host_ssh.read(values, host_ssh.KEY)
        from sandbox.bootstrap_config import deployment_values
        values = deployment_values(values)
        from sandbox.host_key import FACTORY_HOST_KNOWN_HOSTS, pin_for_snapshot
        host = host_ssh.read(values, host_ssh.HOST).strip()
        port = int(host_ssh.read(values, host_ssh.PORT, "22") or "22")
        if not host:
            raise ValueError("Missing VPS SSH host. Set FACTORY_HOST_SSH_HOST in .env.")
        ssh_config = SimpleNamespace(host=host, port=port)
        values[FACTORY_HOST_KNOWN_HOSTS] = pin_for_snapshot(ssh_config)
        key_file = Path(key_path).expanduser() if key_path else None
        if key_file and not key_file.is_absolute():
            key_file = source.parent / key_file
        if key_file and key_file.is_file():
            private_key = key_file.read_text(encoding="utf-8")
            values[host_ssh.PRIVATE_KEY_B64] = base64.b64encode(private_key.encode()).decode("ascii")
            values.pop(host_ssh.PRIVATE_KEY, None)
            values.pop(host_ssh.KEY, None)
        values["DEPLOYMENT_BACKEND_URL"] = DEFAULT_DEPLOYMENT_BACKEND_URL
        content = serialize_dotenv(values).encode()
        target = remote_dir + "/.data/snapshots/.refresh-env"
        cleanup = shlex.quote("rm -f " + shlex.quote(target))
        command = (f"umask 077; trap {cleanup} EXIT; cat > {shlex.quote(target)} && " + worker_run +
                   " refresh-config /snapshots/.refresh-env")
        result = execute(command, input_bytes=content)
        if result.returncode:
            raise subprocess.CalledProcessError(result.returncode, "refresh-config")
        return 0

    if args.command == "status":
        command = f"{compose} ps && " + worker_run + " status" + (" --all" if args.all else "")
    elif args.command in {"pause", "resume", "handoff-status", "handoff-clear"}:
        return operator(args.command).returncode
    elif args.command == "refresh-config":
        return refresh_configuration(args.env_file)
    elif args.command == "refresh":
        result = operator("refresh", args.kind, args.job_id, "--action", args.action, capture=True)
        if result.returncode:
            raise subprocess.CalledProcessError(result.returncode, args.command)
        if result.stdout:
            sys.stdout.write(result.stdout.decode() if isinstance(result.stdout, bytes) else result.stdout)
        return 0
    elif args.command in {"backup", "restore", "import"}:
        archive = args.archive.expanduser().resolve()
        if args.command == "backup":
            command = worker_run + f" backup --recipient {shlex.quote(args.recipient)}"
            result = execute(command, capture=True)
            if result.returncode:
                raise subprocess.CalledProcessError(result.returncode, args.command)
            archive.parent.mkdir(parents=True, exist_ok=True)
            archive.write_bytes(result.stdout)
            archive.chmod(0o600)
        else:
            if not archive.is_file():
                raise ValueError(f"Archive not found: {archive}")
            if args.command == "restore":
                identity = Path(args.identity)
                if not args.local_dir and not identity.is_absolute():
                    raise ValueError("Restore age identity path must be absolute on the Factory Host.")
                identity_mount = f"{identity.expanduser().resolve()}:/run/secrets/age_identity:ro"
                operator_run = worker_run.replace("--entrypoint python", "--volume " + shlex.quote(identity_mount) + " --entrypoint python")
                input_arg = ("--identity", "/run/secrets/age_identity")
            else:
                operator_run = worker_run
                input_arg = ()
            result = execute(operator_run + " " + " ".join(shlex.quote(value) for value in (args.command, *input_arg)),
                             input_bytes=archive.read_bytes())
            if result.returncode:
                raise subprocess.CalledProcessError(result.returncode, args.command)
            if args.command == "import":
                refresh_configuration(args.env_file)
        return 0
    elif args.command in {"accept", "rollback"}:
        evidence = None
        if args.command == "accept":
            evidence = args.evidence.expanduser().resolve()
            if not evidence.is_file():
                raise ValueError(f"Acceptance evidence not found: {evidence}")
        result = operator(args.command, args.kind, args.job_id, capture=True,
                          input_bytes=evidence.read_bytes() if evidence else None)
        if result.returncode:
            sys.stderr.write(result.stderr.decode("utf-8", "replace") if isinstance(result.stderr, bytes) else (result.stderr or ""))
            return result.returncode
        sys.stdout.write(result.stdout.decode() if isinstance(result.stdout, bytes) else result.stdout)
        return 0
    elif args.command == "recover":
        if not args.kind or not args.job_id or not args.outcome:
            raise ValueError("recover requires KIND JOB_ID --outcome VERIFIED_OUTCOME")
        command = (f"{compose} run --rm --no-deps --volume {shlex.quote(remote_dir + '/.data/snapshots:/snapshots')} "
                   f"--entrypoint python dashboard-worker -m sandbox.deployment_host._recovery recover "
                   f"{shlex.quote(args.kind)} {shlex.quote(args.job_id)} --outcome {shlex.quote(args.outcome)}")
    else:
        raise ValueError(f"Unsupported operation {args.command}")
    return execute(command).returncode


def _reservation_for(args: argparse.Namespace) -> tuple[str | None, str]:
    """Restoring or importing replaces the Deployment Backend; recovery touches the factory its job deploys (ADR 0188)."""
    if args.command in {"restore", "import"}:
        return "host", f"Deployment Backend {args.command}"
    if args.command == "recover":
        scope = deploy_kind_scope(args.kind) if args.kind else "host"
        return scope, f"Deployment recovery {args.kind} {args.job_id}"
    if args.command == "rollback":
        return deploy_kind_scope(args.kind), f"Deployment rollback {args.kind} {args.job_id}"
    return None, ""


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "export-modal":
            from sandbox.deployment_migration import export_modal_deployments
            result = export_modal_deployments(args.output.expanduser().resolve(), recipient=args.recipient,
                                              identity=args.identity)
            print(f"Exported {result['jobs']} deployment records and {result['snapshots']} configuration snapshots.")
            return 0
        if args.local_dir:
            return _run(args, str(args.local_dir.resolve()))
        root = resolve_factory_root()
        env = {**parse_env_file(root / ".env"), **os.environ}
        env[host_ssh.HOST] = args.host or host_ssh.read(env, host_ssh.HOST)
        env[host_ssh.USER] = args.user or host_ssh.read(env, host_ssh.USER)
        env[host_ssh.PORT] = str(args.port or host_ssh.read(env, host_ssh.PORT, "22") or "22")
        if args.key:
            env[host_ssh.KEY] = args.key
        if not env[host_ssh.HOST]:
            raise ValueError("Set FACTORY_HOST_SSH_HOST or pass --host.")
        ssh_key = host_ssh.read(env, host_ssh.KEY)
        if ssh_key and not Path(ssh_key).expanduser().is_absolute():
            ssh_key = str(root / Path(ssh_key).expanduser())
        config = resolve_vps_ssh_config(remote_dir=REMOTE_DIR, host=env[host_ssh.HOST],
                                       user=env[host_ssh.USER] or None,
                                       port=int(env[host_ssh.PORT]),
                                       key_path=ssh_key,
                                       private_key=host_ssh.read(env, host_ssh.PRIVATE_KEY) or None, dotenv=env)
        args.ssh_config = config
        scope, purpose = _reservation_for(args)
        return run_reserved(scope, purpose, lambda: _run(args, REMOTE_DIR), config=config)
    except (HostKeyError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Deployment Backend command failed: {exc}", file=sys.stderr)
        return 1
