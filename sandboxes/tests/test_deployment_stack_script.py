"""The host-side Core Deployment Stack script against fake docker and curl."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "deployment-backend" / "deployment-stack.sh"
NEW = "a" * 40
OLD = "b" * 40
NEW_FP = "e" * 64
OLD_FP = "f" * 64

FAKE_DOCKER = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE_LOG"
if [ "$1" = "compose" ]; then
  env_file=""; project=""
  prev=""
  for arg in "$@"; do
    if [ "$prev" = "--env-file" ]; then env_file="$arg"; fi
    if [ "$prev" = "-p" ]; then project="$arg"; fi
    prev="$arg"
  done
  case "$*" in
    *" up -d"*)
      if [ "$project" = "deployment-backend" ]; then
        if [ -n "${FAKE_BACKEND_UP_FAILS:-}" ] && grep -q "sha-${FAKE_BACKEND_UP_FAILS}" "$env_file"; then exit 1; fi
        if [ -z "${FAKE_BACKEND_STUCK:-}" ]; then
          sed -n 's/^DEPLOYMENT_BACKEND_WORKER_IMAGE=.*sha-\([0-9a-f]*\)$/\1/p' "$env_file" | tail -n 1 > "$FAKE_BACKEND_SERVED"
          sed -n 's/^DEPLOYMENT_BACKEND_FINGERPRINT=//p' "$env_file" | tail -n 1 > "$FAKE_BACKEND_FP"
        fi
      else
        if [ -z "${FAKE_DEPLOYER_STUCK:-}" ]; then
          sed -n 's/^FACTORY_RELEASE_COMMIT=//p' "$env_file" | tail -n 1 > "$FAKE_DEPLOYER_SERVED"
        fi
      fi
      ;;
  esac
  exit 0
fi
if [ "$1" = "run" ]; then
  case "$*" in
    *upgrade-check*) if [ -n "${FAKE_BUSY:-}" ]; then echo "dashboard job is running" >&2; exit 1; fi ;;
  esac
  exit 0
fi
if [ "$1" = "exec" ]; then
  printf '{"status":"ok","deployer_commit":"%s"}' "$(cat "$FAKE_DEPLOYER_SERVED")"
  exit 0
fi
exit 0
"""

FAKE_CURL = r"""#!/usr/bin/env bash
printf '{"status":"ok","revision":"%s","fingerprint":"%s"}' "$(cat "$FAKE_BACKEND_SERVED")" "$(cat "$FAKE_BACKEND_FP")"
"""


def _backend_env(revision: str, fingerprint: str) -> str:
    return (
        f"DEPLOYMENT_BACKEND_API_IMAGE=ghcr.io/acme/software-factory-deployment-backend-api:sha-{revision}\n"
        f"DEPLOYMENT_BACKEND_WORKER_IMAGE=ghcr.io/acme/software-factory-deployment-backend-worker:sha-{revision}\n"
        f"DEPLOYMENT_BACKEND_FINGERPRINT={fingerprint}\nDEPLOYMENT_BACKEND_REVISION={revision}\nGH_ORG_NAME=Acme\n"
    )


def _deployer_env(commit: str) -> str:
    return f"DEPLOYER_WEB_IMAGE=ghcr.io/acme/software-factory-deployer-web:sha-{commit}\nFACTORY_RELEASE_COMMIT={commit}\n"


def _executable(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def host(tmp_path):
    root = tmp_path / "deployment-backend"
    deployer = tmp_path / "dashboard-deployer"
    for directory in (root / ".data" / "state", root / "incoming", deployer / "incoming"):
        directory.mkdir(parents=True)
    (root / "compose.yml").write_text("services: {}\n", encoding="utf-8")
    (root / ".env").write_text(_backend_env(OLD, OLD_FP), encoding="utf-8")
    (root / "incoming" / "compose.yml").write_text("services: {}\n", encoding="utf-8")
    (root / "incoming" / ".env").write_text(_backend_env(NEW, NEW_FP), encoding="utf-8")
    (deployer / "docker-compose.prod.yml").write_text("services: {}\n", encoding="utf-8")
    (deployer / ".env").write_text(_deployer_env(OLD), encoding="utf-8")
    (deployer / "incoming" / "docker-compose.prod.yml").write_text("services: {}\n", encoding="utf-8")
    (deployer / "incoming" / ".env").write_text(_deployer_env(NEW), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _executable(bin_dir / "docker", FAKE_DOCKER)
    _executable(bin_dir / "curl", FAKE_CURL)
    files = {
        "served": tmp_path / "backend.served", "fp": tmp_path / "backend.fp",
        "deployer": tmp_path / "deployer.served", "log": tmp_path / "docker.log",
    }
    files["served"].write_text(OLD, encoding="utf-8")
    files["fp"].write_text(OLD_FP, encoding="utf-8")
    files["deployer"].write_text(OLD, encoding="utf-8")
    files["log"].write_text("", encoding="utf-8")
    return {"root": root, "deployer_root": deployer, "bin": bin_dir, **files}


def _run(host, **fake):
    env = {
        "PATH": f"{host['bin']}{os.pathsep}{os.environ['PATH']}",
        "DEPLOYMENT_BACKEND_ROOT": str(host["root"]),
        "DEPLOYER_ROOT": str(host["deployer_root"]),
        "DEPLOYMENT_BACKEND_POLL_SECONDS": "0",
        "DEPLOYMENT_BACKEND_QUIESCE_SECONDS": "0",
        "DEPLOYMENT_BACKEND_HEALTH_SECONDS": "0",
        "FAKE_LOG": str(host["log"]),
        "FAKE_BACKEND_SERVED": str(host["served"]),
        "FAKE_BACKEND_FP": str(host["fp"]),
        "FAKE_DEPLOYER_SERVED": str(host["deployer"]),
        **fake,
    }
    return subprocess.run(
        ["bash", str(SCRIPT), "run-1", NEW], env=env, capture_output=True, text=True,
        cwd=host["root"], timeout=60,
    )


def _status(host) -> dict[str, str]:
    path = host["root"] / ".data" / "state" / "deployment-stack-run-1.status"
    return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines() if "=" in line)


def test_both_host_stacks_are_installed_and_verified(host):
    result = _run(host)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "DEPLOYMENT_BACKEND_REVISION=" + NEW in (host["root"] / ".env").read_text(encoding="utf-8")
    assert "FACTORY_RELEASE_COMMIT=" + NEW in (host["deployer_root"] / ".env").read_text(encoding="utf-8")
    assert _status(host)["STATUS"] == "ready"
    assert _status(host)["HOST_VERIFIED"] == "true"
    assert (host["root"] / "previous-stack" / ".env").read_text(encoding="utf-8") == _backend_env(OLD, OLD_FP)


def test_stuck_backend_rolls_back_both_host_stacks(host):
    result = _run(host, FAKE_BACKEND_STUCK="1")

    assert result.returncode == 1
    assert _status(host)["STATUS"] == "failed"
    assert "restored" in _status(host)["ERROR"]
    assert (host["root"] / ".env").read_text(encoding="utf-8") == _backend_env(OLD, OLD_FP)
    assert (host["deployer_root"] / ".env").read_text(encoding="utf-8") == _deployer_env(OLD)


def test_busy_deployment_queue_refuses_before_swapping(host):
    result = _run(host, FAKE_BUSY="1")

    assert result.returncode == 1
    assert _status(host)["STATUS"] == "failed"
    assert (host["root"] / ".env").read_text(encoding="utf-8") == _backend_env(OLD, OLD_FP)
    assert not any(" up -d" in line for line in host["log"].read_text(encoding="utf-8").splitlines())


def test_missing_staged_files_fail_before_docker_actions(host):
    (host["root"] / "incoming" / ".env").unlink()
    result = _run(host)

    assert result.returncode == 1
    assert _status(host)["STATUS"] == "failed"
    assert host["log"].read_text(encoding="utf-8") == ""
