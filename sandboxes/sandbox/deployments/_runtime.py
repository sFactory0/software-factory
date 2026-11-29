"""VPS/GHCR adapter for pinned Factory Host deployments; no orchestration policy lives here."""

from __future__ import annotations

import io
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time

from dotenv import dotenv_values
import httpx
import modal

from sandbox._dashboard_env import (
    DASHBOARD_TARGET,
    DEFAULT_INTERNAL_CONTROL_PLANE_URL,
    build_factory_backend_remote_env,
)
from sandbox._deploy_state import read_full_head_commit
from sandbox.app_deploy._config import serialize_dotenv
from sandbox.caddy_wildcard import (
    _write_remote_b64,
    resolve_apps_base_domain,
    resolve_cloudflare_dns_token,
)
from sandbox.dashboard_deploy import (
    deploy_dashboard,
    sync_dashboard_to_vps,
)
from sandbox.dashboard_self_deploy import ensure_headless_ssh_config
from sandbox.infra_deploy import VpsSshConfig, build_ssh_cmd, resolve_vps_ssh_config
from ._configuration import APP_NAME, configuration, deployment_identity, encode_configuration, snapshot_secret
from ._ghcr import build_stack_images, ensure_stack_images, ghcr_registry_env
from ._source import checkout, validate_commit


class DeploymentRuntime:
    """Executes Factory Host maintenance, GHCR image ensure, backend-first swap, and rollback."""

    def __init__(self, log, *, origin: str | None = None, allow_stopped_backend: bool = False):
        del allow_stopped_backend
        self.values = configuration()
        required = (
            "GH_TOKEN",
            "GH_ORG_NAME",
            "WEB_UI_USERNAME",
            "WEB_UI_PASSWORD",
            "RESOURCE_PLANE_SSH_HOST",
            "RESOURCE_PLANE_SSH_PRIVATE_KEY",
            "APPS_BASE_DOMAIN",
        )
        missing = [key for key in required if not self.values.get(key, "").strip()]
        if missing:
            raise ValueError("Missing required deployment settings: " + ", ".join(missing))
        self.domain = resolve_apps_base_domain(None, dotenv=self.values)
        resolve_cloudflare_dns_token(None, dotenv=self.values)
        self.identity = deployment_identity(self.values)
        self.client = modal.Client.from_credentials(
            self.identity["MODAL_TOKEN_ID"], self.identity["MODAL_TOKEN_SECRET"]
        )
        self.environment = self.identity["MODAL_ENVIRONMENT"]
        local_state = modal.Function.from_name(APP_NAME, "deployment_state_operation")
        target_state = modal.Function.from_name(
            APP_NAME,
            "deployment_state_operation",
            client=self.client,
            environment_name=self.environment,
        )
        local_state.hydrate()
        target_state.hydrate()
        if local_state.object_id != target_state.object_id:
            raise ValueError("Deployment Backend and its deployment identity must use the same Modal workspace/environment.")
        self.log = log
        self.origin = (origin or f"https://{self.domain}").rstrip("/")
        self.auth = (self.values["WEB_UI_USERNAME"], self.values["WEB_UI_PASSWORD"])
        self._image_vars: dict[str, dict[str, str]] = {}
        self._previous_values: dict[str, str] | None = None

    def _vps_config(self, key_file: Path) -> VpsSshConfig:
        ensure_headless_ssh_config()
        key_file.write_text(self.values["RESOURCE_PLANE_SSH_PRIVATE_KEY"].rstrip() + "\n", encoding="utf-8")
        key_file.chmod(0o600)
        return resolve_vps_ssh_config(
            key_path=key_file,
            remote_dir=DASHBOARD_TARGET.remote_dir,
            dotenv=self.values,
        )

    def _run_ssh(self, cfg: VpsSshConfig, script: str, *, timeout: int = 180) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            build_ssh_cmd(cfg, script),
            timeout=timeout,
            capture_output=True,
            text=True,
            check=False,
        )

    def version(self) -> dict:
        response = httpx.get(f"{self.origin}/api/version", auth=self.auth, timeout=20, follow_redirects=False)
        response.raise_for_status()
        data = response.json()
        validate_commit(data.get("commit"))
        if data.get("dirty") or not data.get("maintenance_tracking"):
            raise RuntimeError("Bootstrap a clean Factory Backend with maintenance tracking through the CLI first.")
        return data

    def snapshot(self, values: dict[str, str]) -> str:
        return snapshot_secret(values, self.client, self.environment)

    def previous_configuration(self) -> dict[str, str]:
        with tempfile.TemporaryDirectory(prefix="factory-env-probe-") as tmp:
            cfg = self._vps_config(Path(tmp) / "vps-key")
            env_path = shlex.quote(f"{cfg.remote_dir}/.env")
            res = self._run_ssh(cfg, f"if [ -f {env_path} ]; then cat {env_path}; fi", timeout=30)
            if res.returncode != 0 or not res.stdout.strip():
                raise RuntimeError("Bootstrap Factory Dashboard & Factory Backend through the CLI first.")
        parsed = {k: v for k, v in dotenv_values(stream=io.StringIO(res.stdout)).items() if v is not None}
        if parsed.get("WEB_UI_USERNAME") and parsed.get("WEB_UI_PASSWORD"):
            self.auth = (parsed["WEB_UI_USERNAME"], parsed["WEB_UI_PASSWORD"])
        self._previous_values = parsed
        return parsed

    def use_verified_configuration(self, secret: str) -> None:
        values = self.previous_configuration()
        identity = encode_configuration(values)["FACTORY_CONFIG_ID"]
        if secret != f"factory-config-{identity[:40]}":
            raise RuntimeError("Backend configuration changed since this partial deployment; start a new deployment.")
        self.values = values
        self.domain = resolve_apps_base_domain(None, dotenv=values)

    def checkout(self, path: Path, commit: str) -> Path:
        return checkout(path, commit, self.values)

    def ensure_images(self, commit: str) -> dict[str, str]:
        imgs = ensure_stack_images(
            "dashboard",
            commit,
            gh_token=self.values["GH_TOKEN"],
            env=self.values,
            log=self.log,
        )
        self._image_vars[commit] = imgs
        return imgs

    def close_maintenance(self, owner: str) -> dict[str, str]:
        resp = httpx.post(
            f"{self.origin}/api/internal/maintenance/close",
            json={"owner": owner},
            auth=self.auth,
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json().get("active", {})

    def maintenance_status(self) -> dict:
        resp = httpx.get(
            f"{self.origin}/api/internal/maintenance/status",
            auth=self.auth,
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json()

    def open_maintenance(self, owner: str) -> None:
        resp = httpx.post(
            f"{self.origin}/api/internal/maintenance/open",
            json={"owner": owner},
            auth=self.auth,
            timeout=20,
        )
        resp.raise_for_status()

    def stop_backend(self) -> None:
        with tempfile.TemporaryDirectory(prefix="factory-stop-") as tmp:
            cfg = self._vps_config(Path(tmp) / "vps-key")
            script = (
                f"if [ -f {shlex.quote(cfg.remote_dir + '/docker-compose.prod.yml')} ]; then "
                f"cd {shlex.quote(cfg.remote_dir)} && "
                f"docker compose -p {shlex.quote(DASHBOARD_TARGET.compose_project)} "
                "-f docker-compose.prod.yml stop factory-backend; "
                "fi"
            )
            res = self._run_ssh(cfg, script, timeout=60)
            if res.returncode != 0:
                raise RuntimeError(f"Failed stopping factory-backend on VPS: {res.stderr.strip()}")

    def preflight_backend(self, root: Path) -> None:
        required = (
            "sandboxes/sandbox/server.py",
            "sandboxes/sandbox/_host_routes.py",
            "sandboxes/Dockerfile",
            "dashboard/docker-compose.prod.yml",
        )
        missing = [rel for rel in required if not (root / rel).is_file()]
        if missing:
            raise RuntimeError("Pinned commit missing Factory Backend files: " + ", ".join(missing))
        script = (
            "import pathlib, sys\n"
            "sys.path.insert(0, str(pathlib.Path.cwd() / 'sandboxes'))\n"
            "import sandbox.web as web\n"
            "assert any(item.cls.__name__ == 'MaintenanceMiddleware' for item in web.app.user_middleware)\n"
            "paths = web.app.openapi().get('paths', {})\n"
            "assert '/api/internal/maintenance/status' in paths, 'Maintenance route is required'\n"
        )
        res = subprocess.run(
            [sys.executable, "-c", script],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError(f"Backend preflight validation failed: {res.stderr.strip() or res.stdout.strip()}")

    @staticmethod
    def _secret_tag(values: dict[str, str]) -> str:
        return f"factory-config-{encode_configuration(values)['FACTORY_CONFIG_ID'][:40]}"

    def _resolve_backend_values(self, cfg: VpsSshConfig, config_secret: str) -> tuple[dict[str, str], bool]:
        if self._previous_values and config_secret == self._secret_tag(self._previous_values):
            return self._previous_values, True
        if config_secret == self._secret_tag(self.values):
            return self.values, False
        for candidate in (f"{cfg.remote_dir}/.env.previous", f"{cfg.remote_dir}/.env"):
            res = self._run_ssh(
                cfg,
                f"if [ -f {shlex.quote(candidate)} ]; then cat {shlex.quote(candidate)}; fi",
                timeout=30,
            )
            if res.returncode == 0 and res.stdout.strip():
                parsed = {k: v for k, v in dotenv_values(stream=io.StringIO(res.stdout)).items() if v is not None}
                if self._secret_tag(parsed) == config_secret:
                    return parsed, True
        raise RuntimeError(f"Configuration snapshot '{config_secret}' could not be recovered from the VPS.")

    def deploy_backend(self, root: Path, config_secret: str) -> None:
        commit = read_full_head_commit(root, "")
        validate_commit(commit)
        image_vars = self._image_vars.get(commit) or ensure_stack_images(
            "dashboard",
            commit,
            gh_token=self.values["GH_TOKEN"],
            env=self.values,
            log=self.log,
        )

        with tempfile.TemporaryDirectory(prefix="factory-backend-deploy-") as tmp:
            cfg = self._vps_config(Path(tmp) / "vps-key")
            values, is_restore = self._resolve_backend_values(cfg, config_secret)
            dash_src = root / "dashboard"
            if not sync_dashboard_to_vps(cfg, dash_src):
                raise RuntimeError("Failed syncing dashboard compose files to VPS.")
            if not is_restore:
                env_q = shlex.quote(f"{cfg.remote_dir}/.env")
                prev_q = shlex.quote(f"{cfg.remote_dir}/.env.previous")
                self._run_ssh(
                    cfg,
                    f"if [ -f {env_q} ]; then cp -p {env_q} {prev_q} && chmod 0600 {prev_q}; fi",
                    timeout=20,
                )
            remote_env = build_factory_backend_remote_env(
                root,
                values,
                base_domain=self.domain,
                control_plane_url=DEFAULT_INTERNAL_CONTROL_PLANE_URL,
                username=values["WEB_UI_USERNAME"],
                password=values["WEB_UI_PASSWORD"],
                dashboard_commit=commit,
                full_commit=commit,
                image_vars=image_vars,
            )
            ok_env, msg_env = _write_remote_b64(cfg, f"{cfg.remote_dir}/.env", serialize_dotenv(remote_env), mode="0600")
            if not ok_env:
                raise RuntimeError(msg_env)
            registry_env = ghcr_registry_env(values, self.values)
            gh_token = registry_env.get("GHCR_TOKEN") or values["GH_TOKEN"]
            gh_user = registry_env.get("GHCR_USERNAME") or "x-access-token"
            pull_up = (
                f"cd {shlex.quote(cfg.remote_dir)} && "
                "set -a && . ./.env && set +a && "
                "docker compose -p sandbox-dashboard -f docker-compose.prod.yml pull factory-backend && "
                "docker compose -p sandbox-dashboard -f docker-compose.prod.yml up -d --no-deps factory-backend"
            )
            login_prefix = (
                f"printf '%s' {shlex.quote(gh_token)} | docker login ghcr.io -u {shlex.quote(gh_user)} --password-stdin >/dev/null && "
            )
            res = self._run_ssh(cfg, login_prefix + pull_up, timeout=300)
            if res.returncode != 0:
                raise RuntimeError(f"Failed starting factory-backend on VPS: {res.stderr.strip() or res.stdout.strip()}")

    def verify_backend(self, commit: str) -> None:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                version = self.version()
                if version["commit"] == commit:
                    return
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 401:
                    self.previous_configuration()
            except (httpx.HTTPError, RuntimeError, ValueError):
                pass
            time.sleep(3)
        raise RuntimeError(f"Factory Backend did not report expected revision {commit}.")

    def deploy_dashboard(self, root: Path, commit: str) -> str:
        with tempfile.TemporaryDirectory(prefix="factory-web-deploy-") as tmp:
            cfg = self._vps_config(Path(tmp) / "vps-key")
            imgs = self._image_vars.get(commit) or build_stack_images("dashboard", commit, env=self.values)
            code = deploy_dashboard(
                cfg,
                factory_root=root,
                dotenv=self.values,
                control_plane_url=DEFAULT_INTERNAL_CONTROL_PLANE_URL,
                dashboard_commit=commit,
                local_build=False,
                ensure_images_fn=lambda *_a, **_kw: imgs,
                stream=False,
                log_cb=self.log,
            )
            if code:
                raise RuntimeError("Factory Dashboard start failed; retry the dashboard from the pinned commit.")
        origin = f"https://{self.domain}"
        response = httpx.get(f"{origin}/api/health", timeout=30)
        response.raise_for_status()
        if response.json().get("dashboard_commit") != commit:
            raise RuntimeError("Live dashboard does not report the pinned deployment revision.")
        return origin
