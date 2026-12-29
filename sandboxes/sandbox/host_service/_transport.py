"""Strict-SSH host operations for the Factory Backend host service (ADR 0248)."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tarfile
from typing import Any, Callable, Mapping

from ._tools import render_install_script

DEFAULT_SCRIPT_TIMEOUT = 300
DEFAULT_VERIFY_TIMEOUT = 15
_MODE_RE = re.compile(r"^[0-7]{3,4}$")
_UNIT_RE = re.compile(r"^[A-Za-z0-9_.@-]+\.service$")


class HostServiceError(RuntimeError):
    """A fixed-text host-service command or verification failure."""


def _decode(value: bytes | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _detail(result: Any) -> str:
    err = _decode(getattr(result, "stderr", b"")).strip()
    out = _decode(getattr(result, "stdout", b"")).strip()
    detail = err or out
    return detail[-400:] if detail else ""


def _safe_absolute(path: str, *, label: str) -> str:
    clean = str(path or "").strip()
    if not clean.startswith("/") or "\x00" in clean or "\n" in clean or "\r" in clean:
        raise HostServiceError(f"{label} must be an absolute path without control characters: {path!r}")
    if os.path.normpath(clean) == "/":
        raise HostServiceError(f"{label} must not be the filesystem root.")
    return clean


class SshHost:
    """Runs host-service operations on the Factory Host over strict SSH.

    Every file write sends its content on stdin rather than in the command line, so credentials in
    the rendered `.env` never appear in process arguments or remote shell commands.
    """

    def __init__(
        self,
        config: Any,
        *,
        runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        ssh_builder: Callable[[Any, str], list[str]] | None = None,
        timeout: int = DEFAULT_SCRIPT_TIMEOUT,
    ) -> None:
        self._config = config
        self._runner = runner
        self._ssh_builder = ssh_builder or self._default_ssh_builder
        self._timeout = timeout

    @staticmethod
    def _default_ssh_builder(config: Any, script: str) -> list[str]:
        from sandbox.infra_deploy import build_ssh_cmd

        return build_ssh_cmd(config, script)

    def _run(
        self,
        script: str,
        *,
        input_bytes: bytes | None = None,
        timeout: int | None = None,
        action: str = "Factory Host command",
    ) -> tuple[int, str, str]:
        command = self._ssh_builder(self._config, script)
        try:
            result = self._runner(
                command,
                input=input_bytes,
                capture_output=True,
                timeout=timeout or self._timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HostServiceError(f"{action} did not answer: {exc}") from None
        return int(result.returncode), _decode(result.stdout), _decode(result.stderr)

    def _must_run(
        self,
        script: str,
        *,
        input_bytes: bytes | None = None,
        timeout: int | None = None,
        action: str = "Factory Host command",
    ) -> str:
        code, stdout, stderr = self._run(
            script, input_bytes=input_bytes, timeout=timeout, action=action
        )
        if code != 0:
            detail = (stderr or stdout).strip()[-400:]
            raise HostServiceError(f"{action} failed (exit {code}). {detail}".rstrip())
        return stdout

    def write_file(self, path: str, content: str | bytes, mode: str = "0600") -> None:
        target = _safe_absolute(path, label="host-service file path")
        if not _MODE_RE.fullmatch(str(mode)):
            raise HostServiceError(f"Invalid host-service file mode: {mode!r}.")
        data = content.encode("utf-8") if isinstance(content, str) else bytes(content)
        script = (
            "set -euo pipefail; umask 077; "
            f"target={shlex.quote(target)}; "
            "mkdir -p -- \"$(dirname -- \"$target\")\"; "
            "tmp=$(mktemp -- \"${target}.tmp.XXXXXX\"); "
            "trap 'rm -f -- \"$tmp\"' EXIT; "
            "cat > \"$tmp\"; "
            f"chmod {mode} -- \"$tmp\"; "
            "mv -f -- \"$tmp\" \"$target\"; "
            "trap - EXIT"
        )
        self._must_run(script, input_bytes=data, action=f"Write {target}")

    def read_file(self, path: str) -> str | None:
        target = _safe_absolute(path, label="host-service file path")
        script = f"if [ ! -f {shlex.quote(target)} ]; then exit 3; fi; cat -- {shlex.quote(target)}"
        code, stdout, stderr = self._run(
            script, action=f"Read {target}", timeout=self._timeout
        )
        if code == 3:
            return None
        if code != 0:
            detail = (stderr or stdout).strip()[-400:]
            raise HostServiceError(f"Read {target} failed (exit {code}). {detail}".rstrip())
        return stdout

    def upload_directory(self, source: Path, destination: str) -> None:
        target = _safe_absolute(destination, label="host-service release directory")
        source = Path(source)
        if not source.is_dir():
            raise HostServiceError(f"Host-service source directory is missing: {source}")
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as bundle:
            for item in sorted(source.rglob("*")):
                relative = item.relative_to(source).as_posix()
                info = bundle.gettarinfo(str(item), arcname=relative)
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                info.mode &= 0o777
                if item.is_symlink():
                    raise HostServiceError(f"Host-service source contains a link or special file: {relative}")
                if item.is_dir():
                    bundle.addfile(info)
                elif item.is_file():
                    with item.open("rb") as handle:
                        bundle.addfile(info, handle)
                else:
                    raise HostServiceError(f"Host-service source contains a link or special file: {relative}")
        script = (
            "set -euo pipefail; umask 077; "
            f"target={shlex.quote(target)}; "
            "if [ -e \"$target\" ]; then printf '%s\\n' \"host-service release directory already exists: $target\" >&2; exit 4; fi; "
            "mkdir -p -- \"$(dirname -- \"$target\")\"; "
            "staging=$(mktemp -d -- \"${target}.tmp.XXXXXX\"); "
            "trap 'rm -rf -- \"$staging\"' EXIT; "
            "tar -xzf - -C \"$staging\" --no-same-owner; "
            "chmod 0700 -- \"$staging\"; "
            "if [ -e \"$target\" ]; then printf '%s\\n' \"host-service release directory already exists: $target\" >&2; exit 4; fi; "
            "mv -T -- \"$staging\" \"$target\"; "
            "trap - EXIT"
        )
        self._must_run(
            script, input_bytes=archive.getvalue(), action=f"Upload release to {target}"
        )

    def remove_tree(self, path: str) -> None:
        target = _safe_absolute(path, label="host-service removal path")
        self._must_run(f"rm -rf -- {shlex.quote(target)}", action=f"Remove {target}")

    def activate_release(self, role_dir: str, release_name: str) -> None:
        root = _safe_absolute(role_dir, label="host-service role directory")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", release_name):
            raise HostServiceError(f"Invalid host-service release name: {release_name!r}")
        script = (
            "set -euo pipefail; umask 077; "
            f"role_dir={shlex.quote(root)}; "
            f"release=$role_dir/releases/{release_name}; "
            "if [ ! -d \"$release\" ]; then printf '%s\\n' \"host-service release is missing: $release\" >&2; exit 4; fi; "
            "tmp=\"$role_dir/.current.$$\"; "
            "ln -s -- \"releases/" + release_name + "\" \"$tmp\"; "
            "mv -Tf -- \"$tmp\" \"$role_dir/current\""
        )
        self._must_run(script, action="Activate host-service release")

    def daemon_reload(self) -> None:
        self._must_run("systemctl daemon-reload", action="systemd daemon-reload")

    def enable_service(self, unit_name: str) -> None:
        if not _UNIT_RE.fullmatch(unit_name):
            raise HostServiceError(f"Invalid host-service unit name: {unit_name!r}")
        self._must_run(f"systemctl enable -- {shlex.quote(unit_name)}", action=f"Enable {unit_name}")

    def restart_service(self, unit_name: str) -> None:
        if not _UNIT_RE.fullmatch(unit_name):
            raise HostServiceError(f"Invalid host-service unit name: {unit_name!r}")
        self._must_run(f"systemctl restart -- {shlex.quote(unit_name)}", action=f"Restart {unit_name}")

    def stop_service(self, unit_name: str) -> None:
        if not _UNIT_RE.fullmatch(unit_name):
            raise HostServiceError(f"Invalid host-service unit name: {unit_name!r}")
        quoted = shlex.quote(unit_name)
        code, stdout, stderr = self._run(
            f"systemctl disable --now -- {quoted}",
            action=f"Stop {unit_name}",
        )
        if code == 0:
            return
        active_code, _, _ = self._run(
            f"systemctl is-active --quiet -- {quoted}",
            action=f"Check {unit_name} after failed stop",
        )
        if active_code == 0:
            detail = (stderr or stdout).strip()[-400:]
            raise HostServiceError(
                f"Stop {unit_name} failed (exit {code}) while the unit remained active. {detail}".rstrip()
            )

    def service_active(self, unit_name: str) -> bool:
        if not _UNIT_RE.fullmatch(unit_name):
            raise HostServiceError(f"Invalid host-service unit name: {unit_name!r}")
        code, _, _ = self._run(
            f"systemctl is-active --quiet -- {shlex.quote(unit_name)}",
            action=f"Check whether {unit_name} is active",
        )
        return code == 0

    @staticmethod
    def _container_name(container_name: str) -> str:
        clean = str(container_name or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", clean):
            raise HostServiceError(f"Invalid container name: {container_name!r}")
        return clean

    def container_running(self, container_name: str) -> bool:
        name = self._container_name(container_name)
        script = f"docker inspect -f '{{{{.State.Running}}}}' {shlex.quote(name)} 2>/dev/null || true"
        code, stdout, _ = self._run(script, action=f"Inspect container {name}")
        return code == 0 and stdout.strip() == "true"

    def container_exists(self, container_name: str) -> bool:
        name = self._container_name(container_name)
        code, _, _ = self._run(
            f"docker inspect {shlex.quote(name)} >/dev/null 2>&1", action=f"Inspect container {name}"
        )
        return code == 0

    def stop_container(self, container_name: str) -> None:
        name = self._container_name(container_name)
        self._must_run(f"docker stop -- {shlex.quote(name)}", action=f"Stop container {name}")
        if self.container_running(name):
            raise HostServiceError(f"Container {name} is still running after docker stop.")

    def start_container(self, container_name: str) -> None:
        name = self._container_name(container_name)
        self._must_run(f"docker start -- {shlex.quote(name)}", action=f"Start container {name}")
        if not self.container_running(name):
            raise HostServiceError(f"Container {name} is not running after docker start.")

    def directory_exists(self, path: str) -> bool:
        target = _safe_absolute(path, label="host-service directory path")
        code, _, _ = self._run(f"test -d {shlex.quote(target)}", action=f"Check directory {target}")
        return code == 0

    def remove_file(self, path: str) -> None:
        target = _safe_absolute(path, label="host-service removal path")
        self._must_run(f"rm -f -- {shlex.quote(target)}", action=f"Remove {target}")

    def apply_ingress_configuration(
        self,
        files: Mapping[str, str],
        *,
        route: tuple[str, str] | None = None,
        caddy_dir: str = "/opt/caddy",
        container_name: str = "caddy",
        network: str = "dbhost-network",
        timeout: int = 360,
    ):
        from sandbox.host_ingress import apply_configuration

        def command_runner(script: str, payload: bytes, run_timeout: int):
            command = self._ssh_builder(self._config, f"bash -c {shlex.quote(script)}")
            return self._runner(command, input=payload, capture_output=True, timeout=run_timeout, check=False)

        return apply_configuration(
            self._config,
            dict(files),
            route=route,
            caddy_dir=caddy_dir,
            container_name=container_name,
            network=network,
            timeout=timeout,
            command_runner=command_runner,
        )

    def install_environment(self, release_dir: str) -> None:
        release = _safe_absolute(release_dir, label="host-service release directory")
        script = (
            "set -euo pipefail; umask 077; "
            f"cd {shlex.quote(release)}; "
            "if [ ! -f requirements-host.lock ]; then "
            "printf '%s\\n' 'The Official Release source archive has no requirements-host.lock; host-service install refused.' >&2; exit 1; fi; "
            "if ! command -v python3 >/dev/null 2>&1; then "
            "printf '%s\\n' 'Factory Backend host service needs Python 3.11 or newer (python3 not found).' >&2; exit 127; fi; "
            "python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' || "
            "{ printf '%s\\n' 'Factory Backend host service needs Python 3.11 or newer.' >&2; exit 1; }; "
            "python3 -m venv .venv; "
            ".venv/bin/python -m pip install --disable-pip-version-check --no-cache-dir "
            "--require-hashes -r requirements-host.lock"
        )
        script = script + "\n" + render_install_script(release)
        self._must_run(
            script,
            action=f"Install Python environment and pinned host CLIs in {release}",
            timeout=1800,
        )

    def _run_verification(self, script: str, *, action: str) -> dict[str, Any]:
        code, stdout, stderr = self._run(script, timeout=DEFAULT_VERIFY_TIMEOUT, action=action)
        if code != 0:
            detail = (stderr or stdout).strip()[-400:]
            raise HostServiceError(f"{action} command failed (exit {code}). {detail}".rstrip())
        payload: dict[str, Any] | None = None
        for line in reversed(stdout.splitlines()):
            try:
                parsed = json.loads(line)
            except ValueError:
                continue
            if isinstance(parsed, dict):
                payload = parsed
                break
        if payload is None:
            raise HostServiceError(f"{action} returned no JSON answer.")
        if not payload.get("ok"):
            raise HostServiceError(str(payload.get("error") or f"{action} failed."))
        health = payload.get("health")
        version = payload.get("version")
        return {
            "health": health if isinstance(health, dict) else {},
            "version": version if isinstance(version, dict) else {},
        }

    def verify_backend(self, bind: str, env_file: str) -> dict[str, Any]:
        env_path = _safe_absolute(env_file, label="host-service environment file")
        if not re.fullmatch(r"[0-9a-fA-F.:]+:[0-9]{1,5}", bind):
            raise HostServiceError(f"Invalid host-service bind address: {bind!r}")
        return self._run_verification(
            _verification_script(bind, env_path), action="Host-service verification"
        )

    def verify_origin(self, origin: str, env_file: str) -> dict[str, Any]:
        clean = str(origin or "").strip().rstrip("/")
        if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(?::[0-9]{1,5})?", clean):
            raise HostServiceError(f"Invalid host-service route origin: {origin!r}")
        env_path = _safe_absolute(env_file, label="host-service environment file")
        return self._run_verification(
            _origin_verification_script(clean, env_path), action="Host-service routed verification"
        )


def _verification_script_for(base_setup: str, env_file: str) -> str:
    body = f'''import base64, json, urllib.request
{base_setup}
env_file = {json.dumps(env_file)}
env = {{}}
with open(env_file, encoding="utf-8") as handle:
    for raw in handle:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\'\\"":
            quote = value[0]
            value = value[1:-1]
            if quote == "\\"":
                value = value.replace("\\\\\\"", "\\"").replace("\\\\\\\\", "\\\\")
        env[key.strip()] = value

def get(url, auth=False):
    headers = {{"Accept": "application/json"}}
    if auth:
        user = env.get("WEB_UI_USERNAME", "")
        password = env.get("WEB_UI_PASSWORD", "")
        token = base64.b64encode(f"{{user}}:{{password}}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {{token}}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))

try:
    health = get(f"{{base_url}}/health")
    version = get(f"{{base_url}}/api/version", auth=True)
    print(json.dumps({{"ok": True, "health": health, "version": version}}))
except Exception as exc:
    print(json.dumps({{"ok": False, "error": f"{{type(exc).__name__}}: {{exc}}"}}))
'''
    return "python3 - <<'HOST_SERVICE_VERIFY'\n" + body + "HOST_SERVICE_VERIFY"


def _verification_script(bind: str, env_file: str) -> str:
    setup = f'bind = {json.dumps(bind)}\nbase_url = "http://" + bind'
    return _verification_script_for(setup, env_file)


def _origin_verification_script(origin: str, env_file: str) -> str:
    return _verification_script_for(f"base_url = {json.dumps(origin)}", env_file)


__all__ = ["HostServiceError", "SshHost"]
