"""Cross-process target locks for workers and operator recovery."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from sandbox import host_ssh
from sandbox.deployments._kinds import kind as declared_kind
from sandbox.dashboard_self_deploy import ensure_headless_ssh_config
from sandbox.host_key import HostKeyError, explain_ssh_failure
from sandbox.infra_deploy import build_ssh_cmd, resolve_vps_ssh_config


def target_group(kind: str) -> str:
    """The host slot a kind runs in (ADR 0151, ADR 0212): kinds in one group share one lock."""
    return declared_kind(kind).group


@contextmanager
def target_lock(kind: str, root: str | Path | None = None, *, blocking: bool = True):
    """Holds an OS lock until all local host commands launched by the owner exit."""
    directory = Path(root or os.environ.get("FACTORY_DEPLOYMENT_DIR", "/state")) / "locks"
    directory.mkdir(parents=True, exist_ok=True)
    handle = (directory / f"{target_group(kind)}.lock").open("a+")
    flags = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
    try:
        fcntl.flock(handle.fileno(), flags)
        yield handle
    finally:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


@contextmanager
def remote_target_lock(kind: str, values: dict[str, str]):
    """Proves target quiescence and makes each SSH operation hold its own flock."""
    if target_group(kind) != "vps":
        yield
        return
    ensure_headless_ssh_config()
    with tempfile.TemporaryDirectory(prefix="deployment-target-lock-") as tmp:
        key = Path(tmp) / "ssh-key"
        key.write_text(host_ssh.read(values, host_ssh.PRIVATE_KEY).rstrip() + "\n", encoding="utf-8")
        key.chmod(0o600)
        port = host_ssh.read(values, host_ssh.PORT).strip()
        cfg = resolve_vps_ssh_config(
            host=host_ssh.read(values, host_ssh.HOST),
            user=host_ssh.read(values, host_ssh.USER) or None,
            port=int(port) if port else None,
            key_path=key,
            dotenv=values,
        )
        lockfile = "/tmp/software-factory-deployment-vps.lock"
        result = subprocess.run(
            build_ssh_cmd(cfg, f"flock -n {shlex.quote(lockfile)} true"),
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode:
            explanation = explain_ssh_failure(result.stderr or "", cfg.host, cfg.port)
            if explanation:
                raise HostKeyError(explanation)
            raise RuntimeError("Remote deployment target is busy; an earlier host operation may still be running")
        old_mode = os.environ.get("FACTORY_DEPLOYMENT_REMOTE_LOCK")
        old_path = os.environ.get("FACTORY_DEPLOYMENT_REMOTE_LOCK_PATH")
        os.environ["FACTORY_DEPLOYMENT_REMOTE_LOCK"] = "exclusive"
        os.environ["FACTORY_DEPLOYMENT_REMOTE_LOCK_PATH"] = lockfile
        try:
            yield
        finally:
            if old_mode is None:
                os.environ.pop("FACTORY_DEPLOYMENT_REMOTE_LOCK", None)
            else:
                os.environ["FACTORY_DEPLOYMENT_REMOTE_LOCK"] = old_mode
            if old_path is None:
                os.environ.pop("FACTORY_DEPLOYMENT_REMOTE_LOCK_PATH", None)
            else:
                os.environ["FACTORY_DEPLOYMENT_REMOTE_LOCK_PATH"] = old_path
