"""VPS/GHCR adapter for pinned Factory Host deployments; no orchestration policy lives here."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time

from dotenv import dotenv_values
import httpx

from sandbox import host_ssh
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
from sandbox.host_api import resolve_host_api_origin
from sandbox.host_key import HostKeyError, explain_ssh_failure
from sandbox.infra_deploy import VpsSshConfig, build_ssh_cmd, resolve_vps_ssh_config
from ._configuration import configuration, snapshot_id, write_snapshot, load_snapshot
from ._artifact_resolution import ensure_deployment_artifacts
from ._artifacts import core_factory_plan, plan_from_checkout
from ._ghcr import build_stack_images, ghcr_registry_env, resolve_ghcr_coordinates
from . import _release_runtime
from ._runtime_ops import (
    component_changes, configuration_changed, pre_pull_images as _pre_pull_images,
    reclaim_host_storage as _reclaim_host_storage,
)
from ._host_storage import (
    MIN_FREE_BYTES, factory_free_space_script, factory_image_cleanup_script, keep_image_refs,
    parse_cleanup_output,
)
from ._source import checkout, validate_commit
from ._usage_canary import verify_public_usage


class DeploymentRuntime:
    """Executes Factory Host maintenance, GHCR image ensure, backend-first swap, and rollback."""

    def __init__(self, log, *, origin: str | None = None, allow_stopped_backend: bool = False):
        del allow_stopped_backend
        self.values = configuration()
        self._official = _release_runtime.is_official(self.values)
        self._release_cache: dict = {}
        required = (
            "WEB_UI_USERNAME", "WEB_UI_PASSWORD", host_ssh.HOST, host_ssh.PRIVATE_KEY, "APPS_BASE_DOMAIN",
        )
        if not self._official:
            required = ("GH_TOKEN", "GH_ORG_NAME", *required)
        missing = [key for key in required if not host_ssh.setting(self.values, key).strip()]
        if missing:
            raise ValueError("Missing required deployment settings: " + ", ".join(missing))
        self.domain = resolve_apps_base_domain(None, dotenv=self.values)
        resolve_cloudflare_dns_token(None, dotenv=self.values)
        self.log = log
        self.origin = (origin or f"https://{self.domain}").rstrip("/")
        self.auth = (self.values["WEB_UI_USERNAME"], self.values["WEB_UI_PASSWORD"])
        self._image_vars: dict[str, dict[str, str]] = {}
        self._plans: dict[str, dict] = {}
        self._resolutions: dict[str, dict] = {}
        self._component_commits: dict[str, dict[str, str | None]] = {}
        self._previous_values: dict[str, str] | None = None

    def _vps_config(self, key_file: Path) -> VpsSshConfig:
        ensure_headless_ssh_config()
        key_file.write_text(host_ssh.setting(self.values, host_ssh.PRIVATE_KEY).rstrip() + "\n", encoding="utf-8")
        key_file.chmod(0o600)
        return resolve_vps_ssh_config(
            key_path=key_file,
            remote_dir=DASHBOARD_TARGET.remote_dir,
            dotenv=self.values,
        )

    def _run_ssh(self, cfg: VpsSshConfig, script: str, *, timeout: int = 180) -> subprocess.CompletedProcess[str]:
        try:
            result = subprocess.run(
                build_ssh_cmd(cfg, script),
                timeout=timeout,
                capture_output=True,
                text=True,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Factory Host command timed out after {timeout}s.") from None
        if result.returncode != 0:
            explanation = explain_ssh_failure(result.stderr or "", cfg.host, cfg.port)
            if explanation:
                raise HostKeyError(explanation)
        return result

    def version(self) -> dict:
        response = httpx.get(f"{self.origin}/api/version", auth=self.auth, timeout=20, follow_redirects=False)
        response.raise_for_status()
        data = response.json()
        validate_commit(data.get("commit"))
        if data.get("dirty") or not data.get("maintenance_tracking"):
            commit = str(data.get("commit") or "")
            state = "a dirty working tree" if data.get("dirty") else "maintenance tracking disabled"
            raise RuntimeError(
                f"Live Factory Backend {commit[:7] or 'unknown'} reports {state}, so Deployment Backend cannot "
                f"take it over. Deploy it cleanly on the Factory Host or from a factory-repository Development "
                f"Sandbox through the Factory Host with "
                f"`modal-sandbox infra dashboard --commit {commit or '<commit>'}` and retry."
            )
        return data

    def snapshot(self, values: dict[str, str]) -> str:
        return write_snapshot(values)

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
        if secret != snapshot_id(values):
            raise RuntimeError("Backend configuration changed since this partial deployment; start a new deployment.")
        self.values = values
        self.domain = resolve_apps_base_domain(None, dotenv=values)

    def checkout(self, path: Path, commit: str) -> Path:
        if self._official:
            return _release_runtime.checkout(self, path, commit)
        return checkout(path, commit, self.values)

    def plan_artifacts(self, commit: str, checkout_root: Path) -> dict:
        if self._official:
            return _release_runtime.plan_artifacts(self, commit, checkout_root)
        from shared.image._dockerfile import resolve_owner
        owner, repo = resolve_ghcr_coordinates(self.values)
        plan = plan_from_checkout(checkout_root, owner=owner, repo=repo, dockerhub_owner=resolve_owner(self.values))
        plan["commit"] = plan.get("commit") or commit
        self._plans[commit] = plan
        return plan

    def ensure_images(self, commit: str, checkout_root: Path, plan=None) -> dict[str, str]:
        if self._official:
            return _release_runtime.ensure_images(self, commit, checkout_root, plan)
        full_plan = plan or self._plans.get(commit) or self.plan_artifacts(commit, checkout_root)
        scoped = core_factory_plan(full_plan)
        resolution = ensure_deployment_artifacts(
            scoped, gh_token=self.values["GH_TOKEN"], env=self.values, log=self.log, stack="core-factory",
        )
        self._resolutions[commit] = resolution
        self._image_vars[commit] = resolution["image_vars"]
        self._component_commits[commit] = {
            item["component"]: item.get("source_commit") for item in resolution["artifacts"]
        }
        return resolution["image_vars"]

    def artifacts_for(self, commit: str) -> list[dict]:
        return list((self._resolutions.get(commit) or {}).get("artifacts") or [])

    def outcomes_for(self, commit: str) -> list[dict]:
        return list((self._resolutions.get(commit) or {}).get("outcomes") or [])

    def component_changes(self, commit: str, previous: dict[str, str]) -> dict[str, bool]:
        image_vars = self._image_vars.get(commit) or {}
        changed = configuration_changed(previous, self.values)
        return component_changes(previous, image_vars, config_changed=changed)

    def pre_pull_images(self, commit: str) -> None:
        """Downloads every core host image before maintenance closes."""
        _pre_pull_images(self, commit)

    def deployment_machinery_preflight(self, plan: dict, commit: str) -> None:
        """Refuses before any host change when Deployment Backend or Deployment Dashboard is out of date."""
        from ._machinery import require_current_machinery

        require_current_machinery(self, plan, commit)

    def verify_backend_dashboard_compatibility(self) -> None:
        from ._compat import verify_dashboard_backend_contract

        origin = resolve_host_api_origin(self.domain, dotenv=self.values)
        verify_dashboard_backend_contract(origin, self.auth)

    def verify_usage_route(self) -> None:
        from ._compat import verify_usage_route

        origin = resolve_host_api_origin(self.domain, dotenv=self.values)
        verify_usage_route(origin, self.auth)

    def verify_usage_canary(self) -> None:
        verify_public_usage(resolve_host_api_origin(self.domain, dotenv=self.values), self.auth)

    def require_free_space(self) -> None:
        """Refuses image pulls the Factory Host cannot hold, before the previous stack is touched."""
        with tempfile.TemporaryDirectory(prefix="factory-storage-") as tmp:
            cfg = self._vps_config(Path(tmp) / "vps-key")
            res = self._run_ssh(cfg, factory_free_space_script(), timeout=30)
        if res.returncode != 0:
            self.log("Warning: could not read the Factory Host's free disk space before pulling images.")
            return
        _, free_bytes = parse_cleanup_output(res.stdout)
        if free_bytes is None:
            self.log("Warning: could not read the Factory Host's free disk space before pulling images.")
            return
        free_gib = free_bytes / 1024**3
        if free_bytes < MIN_FREE_BYTES:
            raise RuntimeError(
                f"Factory Host has only {free_gib:.1f} GiB free before image pulls. "
                "Free disk space on the Factory Host before deploying."
            )
        self.log(f"✓ Factory Host has {free_gib:.1f} GiB free before image pulls.")

    def reclaim_host_storage(self, commit: str) -> None:
        """Remove this stack's unused image tags and refuse a pull that cannot fit."""
        _reclaim_host_storage(self, commit)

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
                "-f docker-compose.prod.yml stop automation-worker >/dev/null 2>&1 || true; "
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
        return snapshot_id(values)

    def _resolve_backend_values(self, config_secret: str) -> tuple[dict[str, str], bool]:
        if self._previous_values and config_secret == self._secret_tag(self._previous_values):
            return self._previous_values, True
        if config_secret == self._secret_tag(self.values):
            return self.values, False
        return load_snapshot(config_secret), True

    def deploy_backend(self, root: Path, config_secret: str) -> None:
        commit = read_full_head_commit(root, "")
        validate_commit(commit)
        values, is_restore = self._resolve_backend_values(config_secret)
        if is_restore:
            keep = {
                "FACTORY_BACKEND_IMAGE", "DASHBOARD_WEB_IMAGE", "FACTORY_AUTOMATION_WORKER_IMAGE",
                "FACTORY_AUTOMATION_BASE_IMAGE",
            }
            image_vars = {key: value for key, value in values.items()
                          if key in keep or key.endswith("_FINGERPRINT")}
            if "FACTORY_BACKEND_IMAGE" not in image_vars:
                image_vars = self._image_vars.get(commit) or self.ensure_images(commit, root)
        else:
            image_vars = self._image_vars.get(commit) or self.ensure_images(commit, root)

        with tempfile.TemporaryDirectory(prefix="factory-backend-deploy-") as tmp:
            cfg = self._vps_config(Path(tmp) / "vps-key")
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
            gh_token = registry_env.get("GHCR_TOKEN") or values.get("GH_TOKEN", "")
            gh_user = registry_env.get("GHCR_USERNAME") or "x-access-token"
            pull_up = (
                f"cd {shlex.quote(cfg.remote_dir)} && "
                "docker compose -p sandbox-dashboard -f docker-compose.prod.yml "
                "up -d --no-deps factory-backend automation-worker"
            )
            login_prefix = (
                f"printf '%s' {shlex.quote(gh_token)} | docker login ghcr.io -u {shlex.quote(gh_user)} --password-stdin >/dev/null && "
                if gh_token and not getattr(self, "_official", False) else ""
            )
            res = self._run_ssh(cfg, login_prefix + pull_up, timeout=900)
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

    def _dashboard_images(self, commit: str) -> dict[str, str]:
        if getattr(self, "_official", False):
            return _release_runtime.image_vars(self, commit)
        return build_stack_images("dashboard", commit, env=self.values)

    def record_applied_release(self, commit: str) -> None:
        if getattr(self, "_official", False):
            _release_runtime.record_applied(self, commit)

    def deploy_dashboard(self, root: Path, commit: str, *, verify_usage: bool = True) -> str:
        with tempfile.TemporaryDirectory(prefix="factory-web-deploy-") as tmp:
            cfg = self._vps_config(Path(tmp) / "vps-key")
            imgs = self._image_vars.get(commit) or self._dashboard_images(commit)
            code = deploy_dashboard(
                cfg,
                factory_root=root,
                dotenv=self.values,
                control_plane_url=DEFAULT_INTERNAL_CONTROL_PLANE_URL,
                dashboard_commit=commit,
                local_build=False,
                ensure_images_fn=lambda *_a, **_kw: imgs,
                services=("web",),
                stream=False,
                log_cb=self.log,
            )
            if code:
                raise RuntimeError("Factory Dashboard start failed; retry the dashboard from the pinned commit.")
        reported = self.host_dashboard_commit()
        if reported != commit:
            raise RuntimeError(
                "Live dashboard does not report the pinned deployment revision: the Factory Host's "
                f"Factory Dashboard reports {reported or 'no commit'}, expected {commit}."
            )
        origin = f"https://{self.domain}"
        if verify_usage:
            # The apex is Vercel-hosted and refuses /api/t3-usage/*; sandboxes use the Factory Host API origin.
            self.verify_usage_canary()
        return origin

    def restore_dashboard(self, root: Path, commit: str, previous_values: dict[str, str]) -> None:
        """Restores the previous host Factory Dashboard fallback and verifies its reported commit."""
        keep = {
            "FACTORY_BACKEND_IMAGE", "DASHBOARD_WEB_IMAGE", "FACTORY_AUTOMATION_WORKER_IMAGE",
            "FACTORY_AUTOMATION_BASE_IMAGE",
        }
        image_vars = {key: value for key, value in previous_values.items()
                      if key in keep or key.endswith("_FINGERPRINT")}
        if "DASHBOARD_WEB_IMAGE" not in image_vars:
            image_vars = self._dashboard_images(commit)
        with tempfile.TemporaryDirectory(prefix="factory-web-restore-") as tmp:
            cfg = self._vps_config(Path(tmp) / "vps-key")
            code = deploy_dashboard(
                cfg,
                factory_root=root,
                dotenv=self.values,
                control_plane_url=DEFAULT_INTERNAL_CONTROL_PLANE_URL,
                dashboard_commit=commit,
                local_build=False,
                ensure_images_fn=lambda *_a, **_kw: image_vars,
                services=("web",),
                stream=False,
                log_cb=self.log,
            )
            if code:
                raise RuntimeError("Previous Factory Dashboard fallback could not be restored.")
        if self.host_dashboard_commit() != commit:
            raise RuntimeError("Restored Factory Dashboard fallback did not report the previous commit.")

    def release_vercel_dashboards(self, commit: str, **kwargs):
        """Submits and verifies the Vercel dashboards after the host fallback and backend are verified."""
        from ._vercel_release import release_vercel_dashboards

        return release_vercel_dashboards(
            domain=self.domain,
            values=self.values,
            auth=self.auth,
            commit=commit,
            log=self.log,
            **kwargs,
        )

    def host_dashboard_commit(self) -> str | None:
        """Returns the revision the Factory Host's own Factory Dashboard container reports.

        The public apex is not the target: ADR 0200 serves it from Vercel, so it reports the Vercel release
        rather than the host fallback this job just replaced.
        """
        with tempfile.TemporaryDirectory(prefix="factory-web-health-") as tmp:
            cfg = self._vps_config(Path(tmp) / "vps-key")
            res = self._run_ssh(
                cfg,
                f"docker exec {shlex.quote(DASHBOARD_TARGET.container_name)} "
                "curl -fsS http://127.0.0.1:3000/api/health",
                timeout=30,
            )
        if res.returncode != 0:
            detail = res.stderr.strip() or res.stdout.strip() or "no output"
            raise RuntimeError(f"Factory Dashboard health check failed on the Factory Host: {detail}")
        try:
            payload = json.loads(res.stdout)
        except ValueError as exc:
            raise RuntimeError("Factory Dashboard health check on the Factory Host returned no JSON.") from exc
        commit = payload.get("dashboard_commit") if isinstance(payload, dict) else None
        return commit if isinstance(commit, str) and commit else None
