"""The OpenShell launch script, run under bash against fake Docker and OpenShell binaries.

The device's behaviour is the contract: a launch pulls a published digest only when no local
copy exists, tags it for `openshell sandbox create`, hands the shared policy over intact, and
stops before OpenShell runs when the pull fails (ADR 0201).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from sandbox.core import LaunchRequest
from sandbox.openshell._image import policy_text
from sandbox.openshell._launch import OpenShellError, launch
from sandbox.trusted_devices._models import DeviceRecord, DeviceState

REPOSITORY = "docker.io/example-owner/software-factory-environment"
DIGEST = "sha256:" + "c" * 64
PINNED = f"{REPOSITORY}@{DIGEST}"
LOCAL = "software-factory-environment:" + "c" * 64
PAIR_OUTPUT = (
    "__SF_OPENSHELL_PAIR_BEGIN__\n"
    '{"credential":"pair-token","url":"https://sandbox.example/pair#token=pair-token"}\n'
    "__SF_OPENSHELL_PAIR_END__\n"
)

# Records each call. `image inspect` succeeds only for a tag already tagged here; `pull` can be made to fail.
FAKE_DOCKER = """#!/bin/bash
echo "docker $*" >> "$FAKE_LOG"
case "$1" in
  image)
    grep -qxF -- "$3" "$FAKE_IMAGES" 2>/dev/null
    ;;
  pull)
    if [ -n "${FAKE_PULL_FAILS:-}" ]; then
      echo "pull denied: $2" >&2
      exit 1
    fi
    ;;
  tag)
    echo "$3" >> "$FAKE_IMAGES"
    ;;
  *)
    echo "unexpected docker $*" >&2
    exit 2
    ;;
esac
"""

# Records each create and keeps the policy file it was given, so the test can read what OpenShell received.
FAKE_OPENSHELL = """#!/bin/bash
echo "openshell $*" >> "$FAKE_LOG"
if [ "$1" = sandbox ] && [ "$2" = create ]; then
  while [ "$#" -gt 0 ]; do
    if [ "$1" = --policy ]; then cp "$2" "$FAKE_POLICY"; fi
    shift
  done
  printf '%s\\n' '{"name":"box-1","service_urls":{"":"https://sandbox.example"}}'
fi
"""


def _device() -> DeviceRecord:
    return DeviceRecord(
        id="device-1",
        name="operator-laptop",
        environment_id="env-1",
        origin="https://device.example",
        platform={"os": "Linux", "arch": "x86_64"},
        device={"hostname": "laptop", "tools": {"docker": True, "dockerRunning": True, "openshell": True, "tailscaleSsh": True}},
        identity={"publicKey": "pk"},
        session={"httpBaseUrl": "https://device.example"},
        access_state="installed",
        status="ready",
    )


class _Harness:
    """Runs the real generated command in bash on this host, with fake binaries first on PATH."""

    def __init__(self, root: Path, *, pull_fails: bool = False):
        self.log = root / "calls.log"
        self.images = root / "images.txt"
        self.policy_seen = root / "policy-seen.yaml"
        bin_dir = root / "bin"
        home = root / "home"
        tmp = root / "tmp"
        (home / ".config" / "software-factory").mkdir(parents=True)
        (home / ".config" / "software-factory" / "device.env").write_text("DEVICE_ID=device-1\n", encoding="utf-8")
        bin_dir.mkdir()
        tmp.mkdir()
        for name, body in (("docker", FAKE_DOCKER), ("openshell", FAKE_OPENSHELL)):
            (bin_dir / name).write_text(body, encoding="utf-8")
            (bin_dir / name).chmod(0o755)
        self.env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": str(home),
            "TMPDIR": str(tmp),
            "FAKE_LOG": str(self.log),
            "FAKE_IMAGES": str(self.images),
            "FAKE_POLICY": str(self.policy_seen),
        }
        if pull_fails:
            self.env["FAKE_PULL_FAILS"] = "1"

    def run(self, origin, identity, session, command, **kwargs):
        if "__SF_OPENSHELL_PAIR_BEGIN__" in command:
            return {"output": PAIR_OUTPUT}
        done = subprocess.run(
            ["bash", "-c", command], env=self.env, capture_output=True, text=True, timeout=60, check=False
        )
        if done.returncode != 0:
            raise RuntimeError(done.stdout + done.stderr)
        return {"output": done.stdout}

    def launch(self):
        device = _device()
        with (
            patch.dict(os.environ, {"DOCKERHUB_OWNER": "Example-Owner"}),
            patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[device])),
            patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
        ):
            return launch(
                LaunchRequest(backend="openshell", backend_device="device-1", name="box", repo="sFactory0/software-factory"),
                store=object(),
                client=self,
            )

    def calls(self, prefix: str) -> list[str]:
        if not self.log.exists():
            return []
        return [line for line in self.log.read_text(encoding="utf-8").splitlines() if line.startswith(prefix)]

    def reset_log(self) -> None:
        self.log.unlink(missing_ok=True)


def test_the_first_launch_pulls_the_digest_and_a_second_launch_reuses_the_local_image(tmp_path):
    harness = _Harness(tmp_path)

    harness.launch()

    assert harness.calls("docker ") == [
        f"docker image inspect {LOCAL}",
        f"docker pull {PINNED}",
        f"docker tag {PINNED} {LOCAL}",
    ]
    creates = harness.calls("openshell sandbox create")
    assert len(creates) == 1 and f"--from {LOCAL}" in creates[0]

    harness.reset_log()
    harness.launch()

    assert harness.calls("docker ") == [f"docker image inspect {LOCAL}"]
    creates = harness.calls("openshell sandbox create")
    assert len(creates) == 1 and f"--from {LOCAL}" in creates[0]


def test_openshell_receives_the_shared_policy_unchanged(tmp_path):
    harness = _Harness(tmp_path)

    with patch("sandbox.openshell._launch._factory_host_environment", return_value={}):
        harness.launch()

    assert harness.policy_seen.read_text(encoding="utf-8") == policy_text()


def test_a_failed_pull_stops_the_launch_before_openshell_creates_a_sandbox(tmp_path):
    harness = _Harness(tmp_path, pull_fails=True)

    with pytest.raises(OpenShellError, match="pull denied"):
        harness.launch()

    assert harness.calls("docker ") == [f"docker image inspect {LOCAL}", f"docker pull {PINNED}"]
    assert harness.calls("openshell") == []


def test_startup_applies_the_provider_plan_and_waits_for_staged_credentials():
    script = (Path(__file__).resolve().parents[2] / "shared" / "openshell-startup.sh").read_text(encoding="utf-8")
    assert "factory-provider-setup" in script
    assert "FACTORY_PROVIDER_PLAN_B64" in script
    assert "FACTORY_PROVIDER_STAGE" in script
    assert "factory-providers-ready" in script
    tail = script.rsplit("write_context", 1)[1]
    assert tail.index("apply_provider_plan") < tail.index("wait_for_providers")
    assert tail.index("wait_for_providers") < tail.index("start_t3")


def test_startup_logs_come_from_the_sandbox_container_after_it_leaves_ready(tmp_path):
    from sandbox.openshell import _scripts

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        """#!/bin/bash
case "$1" in
  ps)
    printf '%s\\n' 'cid-sandbox openshell-default--box-1-uuid' 'cid-supervisor openshell-default--box-1-uuid-supervisor'
    ;;
  logs)
    if [ "$4" = cid-supervisor ]; then printf 'supervisor noise\\n'; else
      printf 'factory: cloning sFactory0/software-factory\\nfatal: repository not found\\nfactory: repository checkout failed\\n'
    fi
    ;;
  exec)
    printf '== /sandbox/.factory-startup.log\\nfactory: repository checkout failed\\n'
    ;;
  *) exit 2 ;;
esac
""",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    done = subprocess.run(
        ["bash", "-c", _scripts.logs(name="box-1")],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert done.returncode == 0
    assert "fatal: repository not found" in done.stdout
    assert "== /sandbox/.factory-startup.log" in done.stdout
    assert "supervisor noise" not in done.stdout


def test_saved_openshell_limits_are_passed_to_the_create_command(tmp_path):
    from sandbox.host_config import HostConfig

    HostConfig().save("openshell_cpu_limit", "4")
    HostConfig().save("openshell_memory_limit_gib", "8")
    harness = _Harness(tmp_path)

    harness.launch()

    creates = harness.calls("openshell sandbox create")
    assert len(creates) == 1 and "--cpu 4 --memory 8192Mi " in creates[0]


def test_unset_openshell_limits_leave_the_create_command_to_the_device_default(tmp_path):
    harness = _Harness(tmp_path)

    harness.launch()

    creates = harness.calls("openshell sandbox create")
    assert len(creates) == 1 and "--cpu" not in creates[0] and "--memory" not in creates[0]
