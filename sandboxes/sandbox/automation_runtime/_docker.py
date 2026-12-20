"""Docker execution confined to one automation's workspace and runtime state."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from uuid import uuid4

from ._credentials import RUN_DEFAULT_FILES


class DockerError(RuntimeError):
    pass


class DockerTimeout(DockerError):
    pass


def _instance_scope() -> str:
    """The factory instance that owns automation runtime containers (ADR 0184)."""
    raw = (os.environ.get("FACTORY_INSTANCE_ROLE") or "live").strip().lower()
    clean = re.sub(r"[^a-z0-9-]+", "-", raw).strip("-")[:24]
    return clean or "live"


class RunContainer:
    def __init__(self, root_dir, run_id, *, runner=subprocess.run, host_root=None):
        if not re.fullmatch(r"[a-f0-9]{32}", run_id):
            raise ValueError("Invalid automation run identity")
        self.root_dir, self.run_id, self.runner = (
            Path(root_dir).resolve(),
            run_id,
            runner,
        )
        configured = host_root or os.environ.get("FACTORY_AUTOMATION_HOST_STATE_DIR")
        if not configured and Path("/.dockerenv").exists():
            raise DockerError(
                "Configure FACTORY_AUTOMATION_HOST_STATE_DIR for the worker's host data mount"
            )
        self.host_root = Path(configured or self.root_dir)
        if not self.host_root.is_absolute() or "," in str(self.host_root):
            raise DockerError(
                "Automation host data mapping must be an absolute path without commas"
            )
        self.directory = self.root_dir / "automations" / "runs" / run_id
        self.state, self.workspace = (
            self.directory / "state",
            self.directory / "workspace",
        )
        self.output = self.directory / "output"
        self.instance = _instance_scope()
        # The canonical key stays on the Live Factory so existing containers remain recoverable.
        self.label_key = (
            "software-factory.automation-run"
            if self.instance == "live"
            else f"software-factory.automation-run.{self.instance}"
        )
        self.name = (
            "factory-automation-" + run_id
            if self.instance == "live"
            else f"factory-{self.instance}-automation-{run_id}"
        )

    def command(self, *args, data=None, timeout=30, check=True):
        try:
            result = self.runner(
                ["docker", *args],
                input=json.dumps(data) if data is not None else None,
                capture_output=True,
                text=True,
                timeout=max(1, timeout),
            )
        except subprocess.TimeoutExpired:
            raise DockerTimeout(
                "Automation container command exceeded its deadline"
            ) from None
        except OSError:
            raise DockerError(
                "Docker is unavailable to the automation worker"
            ) from None
        if check and result.returncode:
            detail = (result.stderr or result.stdout or "").strip()[-800:]
            raise DockerError(
                "Automation container operation failed"
                + (f": {detail}" if detail else "")
            )
        return result

    def _mount(self, local, destination):
        relative = Path(local).relative_to(self.root_dir)
        return f"type=bind,src={self.host_root / relative},dst={destination}"

    @staticmethod
    def _limits(memory="2g"):
        return [
            "--user",
            "10001:10001",
            "--cpus",
            "1",
            "--memory",
            memory,
            "--pids-limit",
            "256",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=256m",
            "--env",
            "HOME=/state/home",
        ]

    def prepare(self):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        stage_home = self.state / "stage-home"
        for target in (
            self.state,
            self.workspace,
            self.output,
            self.state / "home",
            stage_home,
            self.state / "t3",
        ):
            if target.is_symlink():
                raise DockerError("Automation mount roots must not be symlinks")
            target.mkdir(parents=True, exist_ok=True, mode=0o700)
        # The stage runs before make_accessible() and writes package-manager caches
        # under HOME. Keep that HOME on the run's disk-backed state: a cold install
        # in a large repository can exceed a small tmpfs.
        os.chown(stage_home, 10001, 10001, follow_symlinks=False)

    def make_accessible(self):
        """Only the run's explicit mount roots become readable by its container UID."""
        for directory in (self.state, self.workspace, self.output):
            for parent, dirs, files in os.walk(directory, followlinks=False):
                os.chown(parent, 10001, 10001, follow_symlinks=False)
                for name in dirs + files:
                    os.chown(Path(parent) / name, 10001, 10001, follow_symlinks=False)

    def inspect(self):
        result = self.command(
            "inspect", "--format", "{{json .}}", self.name, check=False
        )
        if result.returncode:
            return None
        info = json.loads(result.stdout)
        if (
            info.get("Config", {})
            .get("Labels", {})
            .get(self.label_key)
            != self.run_id
        ):
            raise DockerError("Container name is already used by a different workload")
        return info

    def start(self, image):
        existing = self.inspect()
        if existing:
            if not existing["State"]["Running"]:
                raise DockerError(
                    "The saved runtime container has stopped; explicitly resume the run"
                )
            return existing["Id"]
        running = self.command(
            "ps",
            "--filter",
            f"label={self.label_key}",
            "--format",
            "{{.Names}}",
        )
        if any(name != self.name for name in running.stdout.splitlines() if name):
            raise DockerError(
                "Another automation runtime is still running; recover it before starting new work"
            )
        self.make_accessible()
        args = [
            "run",
            "-d",
            "--name",
            self.name,
            "--label",
            f"{self.label_key}={self.run_id}",
            "--label",
            f"software-factory.instance={self.instance}",
            *self._limits(),
            "--mount",
            self._mount(self.state, "/state"),
            "--mount",
            self._mount(self.workspace, "/workspace"),
        ]
        for destination, relative in RUN_DEFAULT_FILES.items():
            args.extend(
                (
                    "--mount",
                    self._mount(self.state / relative, destination) + ",readonly",
                )
            )
        opencode_env = self.state / "opencode.env"
        if opencode_env.is_file():
            args.extend(("--env-file", str(opencode_env)))
        # The runtime user cannot traverse /root, so the staged OpenCode config is read
        # from the writable /state mount instead of its compiled image path.
        if (self.state / "agent-defaults" / "root" / ".config" / "opencode").is_dir():
            args.extend(
                (
                    "--env",
                    "OPENCODE_CONFIG_DIR=/state/agent-defaults/root/.config/opencode",
                )
            )
        args.extend(
            (
                "--entrypoint",
                "t3",
                image,
                "serve",
                "--base-dir",
                "/state/t3",
                "--host",
                "127.0.0.1",
                "--port",
                "3775",
                "/workspace",
            )
        )
        result = self.command(*args)
        return result.stdout.strip()

    def resume(self):
        """Start a previously stopped container with its saved workspace and T3 state."""
        info = self.inspect()
        if not info:
            raise DockerError("The saved runtime container is unavailable")
        if not info["State"]["Running"]:
            self.command("start", self.name, timeout=30)
            info = self.inspect()
        if not info or not info["State"]["Running"]:
            raise DockerError("The saved runtime container could not be resumed")
        return info["Id"]

    def ensure_started(self, image):
        """Reconnect to the saved container, starting it or creating it only if absent."""
        info = self.inspect()
        if info and info["State"]["Running"]:
            return info["Id"]
        if info:
            return self.resume()
        return self.start(image)

    def control(self, *, timeout=25, **request):
        result = self.command(
            "exec",
            "-i",
            self.name,
            "node",
            "/opt/factory-runtime/control.mjs",
            data=request,
            timeout=timeout,
        )
        try:
            return json.loads(result.stdout)
        except ValueError:
            raise DockerError("T3 control returned an invalid response") from None

    def tool(self, tool, *, timeout=25, **arguments):
        return self.control(tool=tool, arguments=arguments, timeout=timeout)

    def projection(self, thread_id):
        return self.control(
            rpc="orchestration.getThreadProjection", payload={"threadId": thread_id}
        )

    def threads(self):
        """Read the T3 shell thread list, including orchestrator and subagent lineage."""
        return self.control(action="threads", timeout=20)

    def stop(self):
        info = self.inspect()
        if info and info["State"]["Running"]:
            self.command("stop", "--time", "10", self.name, timeout=20)
            info = self.inspect()
            if info and info["State"]["Running"]:
                raise DockerError(
                    "Runtime could not be quiesced; publication is blocked"
                )

    def transfer_artifact(self, name, destination):
        """Copy one regular container output artifact to a caller-provided host path."""
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            raise DockerError("Invalid automation artifact name")
        source = self.output / name
        if source.is_symlink() or not source.is_file():
            raise FileNotFoundError("Automation artifact is unavailable")
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)

    def remove(self):
        if self.inspect():
            self.command("rm", "-f", self.name)

    def stage(self, image, argv, *, timeout=60, output=False, check_cancel=None):
        """Run verification or Git bundling without Provider credentials or host sockets."""
        name = self.name + "-stage-" + uuid4().hex[:8]
        args = [
            "run",
            "--name",
            name,
            "--label",
            f"software-factory.instance={self.instance}",
            *self._limits("3g"),
            "--env",
            "HOME=/home/automation",
            # repo-bootstrap asks Node for a 4 GB heap. Keep the bootstrap's Node
            # processes inside this stage's cgroup while leaving the agent runtime
            # at its normal limit.
            "--env",
            "NODE_OPTIONS=--max-old-space-size=2048",
            "--workdir",
            "/workspace",
            "--mount",
            self._mount(self.workspace, "/workspace"),
            "--mount",
            self._mount(self.state / "stage-home", "/home/automation"),
        ]
        if output:
            args += ["--mount", self._mount(self.output, "/output")]
        try:
            if check_cancel is not None:
                self.command(*args, "-d", "--entrypoint", argv[0], image, *argv[1:])
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    check_cancel()
                    state = json.loads(
                        self.command(
                            "inspect", "--format", "{{json .State}}", name
                        ).stdout
                    )
                    if not state["Running"]:
                        logs = self.command("logs", name, timeout=15, check=False)
                        return subprocess.CompletedProcess(
                            argv, state["ExitCode"], logs.stdout, logs.stderr
                        )
                    time.sleep(0.25)
                raise DockerTimeout("Independent verification exceeded its deadline")
            return self.command(
                *args,
                "--entrypoint",
                argv[0],
                image,
                *argv[1:],
                timeout=timeout,
                check=False,
            )
        finally:
            self.command("rm", "-f", name, timeout=20, check=False)
