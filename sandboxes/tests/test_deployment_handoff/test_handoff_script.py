"""The Factory Host upgrade script (ADR 0215), run against a fake docker and curl that record what it asks for.

The fakes model two facts: `compose up` makes the API serve the revision named in the environment file (unless the
test says it sticks), and the operator commands only record their arguments. The script's own decisions are what is
under test: when to wait, when to install, and when to restore.
"""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "deployment-backend" / "upgrade.sh"
NEW = "a" * 40
OLD = "b" * 40
JOB = "dash-1"

FAKE_DOCKER = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE_LOG"
if [ "$1" = "compose" ]; then
  env_file=""; prev=""
  for arg in "$@"; do
    if [ "$prev" = "--env-file" ]; then env_file="$arg"; fi
    prev="$arg"
  done
  case "$*" in
    *" up -d"*)
      rev="$(sed -n 's/^DEPLOYMENT_BACKEND_WORKER_IMAGE=.*sha-\([0-9a-f]*\)$/\1/p' "$env_file" | tail -n 1)"
      if [ -n "${FAKE_UP_FAILS_FOR:-}" ] && [ "$rev" = "$FAKE_UP_FAILS_FOR" ]; then exit 1; fi
      if [ -z "${FAKE_STUCK:-}" ]; then printf '%s' "$rev" > "$FAKE_SERVED"; fi
      ;;
  esac
  exit 0
fi
if [ "$1" = "run" ]; then
  case "$*" in
    *handoff-quiescent*) if [ -n "${FAKE_BUSY:-}" ]; then echo "dashboard job is cloning" >&2; exit 1; fi ;;
    *handoff-complete*) if [ -n "${FAKE_COMPLETE_FAILS:-}" ]; then exit 1; fi ;;
  esac
fi
exit 0
"""

FAKE_CURL = r"""#!/usr/bin/env bash
printf '{"status":"ok","app":"deployment-backend","revision":"%s"}' "$(cat "$FAKE_SERVED")"
"""


def _environment(revision: str) -> str:
    return (
        f"DEPLOYMENT_BACKEND_API_IMAGE=ghcr.io/sfactory0/software-factory-deployment-backend-api:sha-{revision}\n"
        f"DEPLOYMENT_BACKEND_WORKER_IMAGE=ghcr.io/sfactory0/software-factory-deployment-backend-worker:sha-{revision}\n"
        "GH_ORG_NAME=sFactory0\n"
    )


def _executable(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def host(tmp_path):
    root = tmp_path / "opt"
    (root / ".data" / "state").mkdir(parents=True)
    (root / "incoming").mkdir()
    (root / "compose.yml").write_text("services: {}\n", encoding="utf-8")
    (root / ".env").write_text(_environment(OLD), encoding="utf-8")
    (root / "incoming" / "compose.yml").write_text("services: {}\n", encoding="utf-8")
    (root / "incoming" / ".env").write_text(_environment(NEW), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _executable(bin_dir / "docker", FAKE_DOCKER)
    _executable(bin_dir / "curl", FAKE_CURL)
    served = tmp_path / "served"
    served.write_text(OLD, encoding="utf-8")
    log = tmp_path / "docker.log"
    log.write_text("", encoding="utf-8")
    return {"root": root, "bin": bin_dir, "served": served, "log": log}


def _run(host, **fake):
    environment = {
        "PATH": f"{host['bin']}{os.pathsep}{os.environ['PATH']}",
        "DEPLOYMENT_BACKEND_ROOT": str(host["root"]),
        "DEPLOYMENT_BACKEND_POLL_SECONDS": "0",
        "DEPLOYMENT_BACKEND_QUIESCE_SECONDS": "0",
        "DEPLOYMENT_BACKEND_HEALTH_SECONDS": "0",
        "FAKE_LOG": str(host["log"]),
        "FAKE_SERVED": str(host["served"]),
        **fake,
    }
    return subprocess.run(
        ["bash", str(SCRIPT), JOB, NEW, OLD], env=environment, capture_output=True, text=True,
        cwd=host["root"], timeout=60,
    )


def _lines(host) -> list[str]:
    return host["log"].read_text(encoding="utf-8").splitlines()


def _failures(host) -> list[str]:
    return [line for line in _lines(host) if "handoff-fail" in line]


def test_a_healthy_pinned_revision_is_installed_and_completes_the_handoff(host):
    result = _run(host)

    assert result.returncode == 0, result.stdout + result.stderr
    assert (host["root"] / ".env").read_text(encoding="utf-8") == _environment(NEW)
    assert (host["root"] / "previous" / ".env").read_text(encoding="utf-8") == _environment(OLD)
    assert any(f"handoff-complete --job {JOB} --commit {NEW}" in line for line in _lines(host))
    assert _failures(host) == []


def test_a_host_still_running_work_is_left_untouched(host):
    result = _run(host, FAKE_BUSY="1")

    assert result.returncode == 1
    assert (host["root"] / ".env").read_text(encoding="utf-8") == _environment(OLD)
    assert not any(" up -d" in line for line in _lines(host))
    [failure] = _failures(host)
    assert "stayed busy" in failure and "--keep-paused" not in failure


def test_a_revision_that_never_reports_itself_is_rolled_back_and_the_job_fails(host):
    result = _run(host, FAKE_STUCK="1")

    assert result.returncode == 1
    assert (host["root"] / ".env").read_text(encoding="utf-8") == _environment(OLD)
    assert sum(" up -d" in line for line in _lines(host)) == 2
    [failure] = _failures(host)
    assert "was restored" in failure and "--keep-paused" not in failure


def test_a_failed_completion_restores_the_previous_revision(host):
    result = _run(host, FAKE_COMPLETE_FAILS="1")

    assert result.returncode == 1
    assert (host["root"] / ".env").read_text(encoding="utf-8") == _environment(OLD)
    [failure] = _failures(host)
    assert "could not be completed" in failure and "was restored" in failure


def test_a_rollback_that_cannot_restore_leaves_claims_paused_for_the_operator(host):
    result = _run(host, FAKE_COMPLETE_FAILS="1", FAKE_UP_FAILS_FOR=OLD)

    assert result.returncode == 1
    [failure] = _failures(host)
    assert "--keep-paused" in failure
    assert "could not be started" in failure


def test_a_job_whose_files_were_never_staged_stops_before_touching_the_host(host):
    (host["root"] / "incoming" / ".env").unlink()

    result = _run(host)

    assert result.returncode == 1
    assert not any(" up -d" in line or "pull" in line for line in _lines(host))
    [failure] = _failures(host)
    assert "not staged" in failure
