"""Stage and start the fixed host-side Core Deployment Stack upgrade script over SSH."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from sandbox._dashboard_env import (
    DEFAULT_INTERNAL_CONTROL_PLANE_URL,
    DEFAULT_INTERNAL_DEPLOYMENT_BACKEND_URL,
    DEPLOYER_TARGET,
    build_dashboard_remote_env,
)
from sandbox.app_deploy._config import serialize_dotenv
from sandbox.caddy_wildcard import resolve_apps_base_domain
from sandbox.deployment_cli._infra import _render_host_env, _require_github_org
from sandbox.deployments._artifact_resolution import ensure_deployment_artifacts
from sandbox.deployments._artifacts import core_deployment_plan, plan_from_checkout
from sandbox.deployments._ghcr import ghcr_registry_env, resolve_ghcr_coordinates
from sandbox.host_key import explain_ssh_failure
from shared.image._dockerfile import resolve_owner

from sandbox.infra_deploy import build_ssh_cmd, resolve_vps_ssh_config
from sandbox.vercel._source import export_github_commit

ROOT = "/opt/deployment-backend"
DEPLOYER_ROOT = "/opt/dashboard-deployer"


def _runtime_values() -> dict[str, str]:
    values = dict(os.environ)
    from sandbox.release_channel import official_release_mode

    if official_release_mode(values):
        return values
    try:
        from sandbox.host_config import github_org, github_token

        token, org = github_token(), github_org()
        if token:
            values["GH_TOKEN"] = token
        if org:
            values["GH_ORG_NAME"] = org
    except Exception:  # noqa: BLE001 - fall back to deployment environment copies
        pass
    return values


@dataclass
class HostExecution:
    """Poll handle for one staged host upgrade script."""

    read_status: Callable[[], dict[str, str]]
    read_log: Callable[[], list[str]]
    release_version: str | None = None

    def poll(self) -> dict[str, str]:
        return self.read_status()

    def log_tail(self) -> list[str]:
        return self.read_log()


class HostExecutor:
    """SSH adapter that stages pinned files and runs deployment-stack.sh detached on the Factory Host."""

    def __init__(self, log: Callable[[str], None] | None = None, *, values: Mapping[str, str] | None = None):
        from sandbox.release_channel import official_release_mode

        self.log = log or (lambda _line: None)
        self.values = dict(values) if values is not None else _runtime_values()
        self._official = official_release_mode(self.values)
        self._release = None
        self.release_version: str | None = None

    def _config(self):
        return resolve_vps_ssh_config(remote_dir=ROOT, dotenv=self.values)

    def _ssh(self, script: str, *, input_bytes: bytes | None = None, timeout: int = 180) -> subprocess.CompletedProcess[str]:
        cfg = self._config()
        try:
            result = subprocess.run(
                build_ssh_cmd(cfg, script), input=input_bytes, capture_output=True, text=True,
                timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Factory Host command timed out after {timeout}s.") from None
        if result.returncode != 0:
            explanation = explain_ssh_failure(result.stderr or "", cfg.host, cfg.port)
            detail = explanation or (result.stderr or result.stdout or "").strip()[:500]
            raise RuntimeError(f"Factory Host command failed: {detail}")
        return result

    def _write_file(self, path: str, content: bytes, *, mode: str = "0600") -> None:
        target = shlex.quote(path)
        script = f"umask 077 && mkdir -p {shlex.quote(str(Path(path).parent))} && cat > {target} && chmod {mode} {target}"
        cfg = self._config()
        result = subprocess.run(
            build_ssh_cmd(cfg, script), input=content, capture_output=True, timeout=120, check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Could not stage {path} on the Factory Host.")

    def _host_ghcr_token(self) -> str:
        """Reads the existing Factory Host Docker registry login into memory; never logs or stores it."""
        script = (
            "python3 - <<'PY'\n"
            "import base64, json, os\n"
            "path = os.path.expanduser('~/.docker/config.json')\n"
            "try:\n"
            "    config = json.load(open(path))\n"
            "    for key in ('ghcr.io', 'https://ghcr.io'):\n"
            "        auth = (config.get('auths', {}).get(key) or {}).get('auth')\n"
            "        if not auth:\n"
            "            continue\n"
            "        parts = base64.b64decode(auth).decode().split(':', 1)\n"
            "        if len(parts) == 2 and parts[1].strip():\n"
            "            print(parts[1].strip())\n"
            "            break\n"
            "except Exception:\n"
            "    pass\n"
            "PY"
        )
        try:
            token = self._ssh(script, timeout=30).stdout.strip()
            return token if token else ""
        except Exception:  # noqa: BLE001 - fall back to the configured API token
            return ""

    def _prepare_images(self, commit: str, source: Path) -> dict[str, str]:
        if self._official:
            from sandbox.release_channel import release_image_vars_for

            return release_image_vars_for(self._release)
        owner, repo = resolve_ghcr_coordinates(self.values)
        plan = plan_from_checkout(
            source, owner=owner, repo=repo, dockerhub_owner=resolve_owner(self.values)
        )
        plan["commit"] = plan.get("commit") or commit
        resolution = ensure_deployment_artifacts(
            core_deployment_plan(plan), gh_token=self.values.get("GH_TOKEN"), env=self.values,
            log=self.log, stack="core-deployment",
        )
        return resolution["image_vars"]

    def start(self, run_id: str, commit: str, log: Callable[[str], None] | None = None) -> HostExecution:
        from sandbox.config import resolve_web_ui_credentials
        from sandbox.release_channel import release_channel, resolve_release_for_deployment

        emit = log or self.log
        pinned = commit
        if self._official:
            self._release = resolve_release_for_deployment(
                self.values, commit=commit, channel=release_channel(self.values)
            )
            pinned = self._release.manifest.commit
            self.release_version = self._release.manifest.version
        token = (self.values.get("GH_TOKEN") or "").strip()
        org = "" if self._official else _require_github_org(dict(self.values))["GH_ORG_NAME"]
        credentials = resolve_web_ui_credentials(repo_root=resolve_factory_root_for_env(), env=self.values, enforce=True)
        base_domain = resolve_apps_base_domain(None, dotenv=self.values)
        if not self._official and not (self.values.get("GHCR_TOKEN") or "").strip():
            host_registry_token = self._host_ghcr_token()
            if host_registry_token:
                self.values["GHCR_TOKEN"] = host_registry_token
        with tempfile.TemporaryDirectory(prefix="deployment-stack-source-") as source_root:
            source = Path(source_root)
            if self._official:
                release_channel(self.values).fetch_source(self._release, source)
                emit(f"Staging Official Release {self.release_version} for {pinned[:7]} files and images")
            else:
                export_github_commit(commit, source, token=token, org=org)
                emit(f"Staging Core Deployment Stack {commit[:7]} files and images")
            image_vars = self._prepare_images(pinned, source)
            backend_images = {
                key: image_vars[key]
                for key in ("DEPLOYMENT_BACKEND_API_IMAGE", "DEPLOYMENT_BACKEND_WORKER_IMAGE",
                            "DEPLOYMENT_BACKEND_FINGERPRINT")
                if image_vars.get(key)
            }
            backend_images["DEPLOYMENT_BACKEND_REVISION"] = pinned
            backend_settings: dict[str, str] = {"GH_ORG_NAME": org} if org else {}
            if self._official:
                from sandbox.release_channel import OFFICIAL_RELEASE_MODE

                backend_settings["FACTORY_DEPLOYMENT_CHANNEL"] = OFFICIAL_RELEASE_MODE
                if self.values.get("FACTORY_RELEASE_MANIFEST_URL"):
                    backend_settings["FACTORY_RELEASE_MANIFEST_URL"] = self.values["FACTORY_RELEASE_MANIFEST_URL"]
            backend_env = _render_host_env(credentials, backend_images, backend_settings)
            deployer_env_map = build_dashboard_remote_env(
                control_plane_url=DEFAULT_INTERNAL_CONTROL_PLANE_URL,
                username=credentials["WEB_UI_USERNAME"],
                password=credentials["WEB_UI_PASSWORD"],
                base_domain=base_domain,
                container_name=DEPLOYER_TARGET.container_name,
                compose_project=DEPLOYER_TARGET.compose_project,
                dashboard_commit=pinned,
                extra_images=image_vars,
                dotenv=self.values,
            )
            deployer_env_map["DEPLOYMENT_BACKEND_URL"] = DEFAULT_INTERNAL_DEPLOYMENT_BACKEND_URL
            deployer_env = serialize_dotenv(deployer_env_map)
            files = {
                f"{ROOT}/incoming/compose.yml": (source / "deployment-backend/compose.yml").read_bytes(),
                f"{ROOT}/incoming/.env": backend_env.encode("utf-8"),
                f"{ROOT}/deployment-stack.sh": (source / "deployment-backend/deployment-stack.sh").read_bytes(),
                f"{DEPLOYER_ROOT}/incoming/docker-compose.prod.yml":
                    (source / "dashboard-deployer/docker-compose.prod.yml").read_bytes(),
                f"{DEPLOYER_ROOT}/incoming/.env": deployer_env.encode("utf-8"),
            }
        for path, content in files.items():
            self._write_file(path, content, mode="0755" if path.endswith(".sh") else "0600")

        if not self._official:
            registry_env = ghcr_registry_env(self.values)
            ghcr_token = registry_env.get("GHCR_TOKEN") or token
            ghcr_user = registry_env.get("GHCR_USERNAME") or "x-access-token"
            if ghcr_token:
                cfg = self._config()
                result = subprocess.run(
                    build_ssh_cmd(cfg, f"docker login ghcr.io -u {shlex.quote(ghcr_user)} --password-stdin >/dev/null"),
                    input=ghcr_token.encode(), capture_output=True, timeout=60, check=False,
                )
                if result.returncode != 0:
                    raise RuntimeError("Factory Host could not authenticate to GHCR.")

        log_path = f"{ROOT}/.data/state/deployment-stack-{run_id}.log"
        status_path = f"{ROOT}/.data/state/deployment-stack-{run_id}.status"
        emit(f"Starting Core Deployment Stack upgrade on the Factory Host for {commit[:7]}")
        self._ssh(
            f"mkdir -p {shlex.quote(ROOT + '/.data/state')} && cd {shlex.quote(ROOT)} && "
            f"setsid -f ./deployment-stack.sh {shlex.quote(run_id)} {shlex.quote(pinned)} "
            f">> {shlex.quote(log_path)} 2>&1 < /dev/null",
            timeout=60,
        )

        def read_status() -> dict[str, str]:
            result = self._ssh(f"if [ -f {shlex.quote(status_path)} ]; then cat {shlex.quote(status_path)}; fi", timeout=30)
            parsed: dict[str, str] = {}
            for line in result.stdout.splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    parsed[key.strip()] = value.strip()
            return parsed

        def read_log() -> list[str]:
            result = self._ssh(f"if [ -f {shlex.quote(log_path)} ]; then tail -n 80 {shlex.quote(log_path)}; fi", timeout=30)
            return [line for line in result.stdout.splitlines() if line.strip()]

        return HostExecution(read_status=read_status, read_log=read_log, release_version=self.release_version)


def resolve_factory_root_for_env() -> Path:
    from sandbox.config import resolve_factory_root

    return resolve_factory_root()
