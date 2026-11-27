"""Modal/VPS adapter for pinned deployments; no orchestration policy lives here."""

import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

import httpx
import modal

from sandbox.dashboard_deploy import deploy_dashboard
from sandbox.caddy_wildcard import resolve_apps_base_domain, resolve_cloudflare_dns_token
from sandbox.dashboard_self_deploy import ensure_headless_ssh_config
from sandbox.infra_deploy import resolve_vps_ssh_config
from ._configuration import APP_NAME, configuration, deployment_identity, snapshot_secret, encode_configuration
from ._source import checkout, validate_commit

BACKEND_APP = "sandbox-control-plane"


class DeploymentRuntime:
    def __init__(self, log, *, origin=None, allow_stopped_backend=False):
        self.values = configuration()
        required = ("GH_TOKEN", "GH_ORG_NAME", "WEB_UI_USERNAME", "WEB_UI_PASSWORD",
                    "RESOURCE_PLANE_SSH_HOST", "RESOURCE_PLANE_SSH_PRIVATE_KEY", "APPS_BASE_DOMAIN")
        missing = [key for key in required if not self.values.get(key, "").strip()]
        if missing:
            raise ValueError("Missing required deployment settings: " + ", ".join(missing))
        self.domain = resolve_apps_base_domain(None, dotenv=self.values)
        resolve_cloudflare_dns_token(None, dotenv=self.values)
        self.identity = deployment_identity(self.values)
        self.client = modal.Client.from_credentials(self.identity["MODAL_TOKEN_ID"], self.identity["MODAL_TOKEN_SECRET"])
        self.environment = self.identity["MODAL_ENVIRONMENT"]
        local_state = modal.Function.from_name(APP_NAME, "deployment_state_operation")
        target_state = modal.Function.from_name(APP_NAME, "deployment_state_operation",
            client=self.client, environment_name=self.environment)
        local_state.hydrate()
        target_state.hydrate()
        if local_state.object_id != target_state.object_id:
            raise ValueError("Deployment Backend and its deployment identity must use the same Modal workspace/environment.")
        self.log = log
        self.origin = (origin or self.values.get("SANDBOX_CONTROL_PLANE_URL") or self.values.get("SANDBOX_DASHBOARD_UPSTREAM") or "").rstrip("/")
        try:
            actual_origin = self.function("fastapi_app").get_web_url()
        except modal.exception.NotFoundError:
            if not allow_stopped_backend or not origin:
                raise
            actual_origin = origin
        if not self.origin:
            self.origin = actual_origin
        if self.origin != actual_origin:
            raise ValueError("Factory Backend URL does not match the configured Modal deployment identity/environment.")
        self.auth = (self.values["WEB_UI_USERNAME"], self.values["WEB_UI_PASSWORD"])

    def function(self, name):
        return modal.Function.from_name(BACKEND_APP, name, client=self.client, environment_name=self.environment)

    def version(self):
        response = httpx.get(f"{self.origin}/api/version", auth=self.auth, timeout=20, follow_redirects=False)
        response.raise_for_status()
        data = response.json()
        validate_commit(data.get("commit"))
        if data.get("dirty") or not data.get("maintenance_tracking"):
            raise RuntimeError("Bootstrap a clean Factory Backend with maintenance tracking through the CLI first.")
        return data

    def snapshot(self, values):
        return snapshot_secret(values, self.client, self.environment)

    def previous_configuration(self):
        target = modal.App.lookup(BACKEND_APP, client=self.client, environment_name=self.environment)
        if next(iter(modal.Sandbox.list(app_id=target.app_id, client=self.client)), None) is not None:
            raise RuntimeError("The Factory Backend App owns a sandbox; move it to a dedicated App before deploying.")
        try:
            values = self.function("deployment_configuration").remote()
        except modal.exception.NotFoundError:
            raise RuntimeError("Bootstrap the maintenance-aware Factory Backend through the CLI first.") from None
        self.auth = (values["WEB_UI_USERNAME"], values["WEB_UI_PASSWORD"])
        return values

    def use_verified_configuration(self, secret):
        values = self.previous_configuration()
        identity = encode_configuration(values)["FACTORY_CONFIG_ID"]
        if secret != f"factory-config-{identity[:40]}":
            raise RuntimeError("Backend configuration changed since this partial deployment; start a new deployment.")
        self.values = values
        self.domain = resolve_apps_base_domain(None, dotenv=values)

    def checkout(self, path, commit):
        return checkout(path, commit, self.values)

    def stop_backend(self):
        # Sandboxes live in their own launcher Apps, never this API App.
        try:
            authority = self.function("factory_state_operation")
            authority.hydrate()
            target = modal.App.lookup(BACKEND_APP, client=self.client, environment_name=self.environment)
            if next(iter(modal.Sandbox.list(app_id=target.app_id, client=self.client)), None) is not None:
                raise RuntimeError("Refusing to stop an API App that owns a running sandbox.")
            target.stop(client=self.client)
        except modal.exception.NotFoundError:
            return
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            try:
                stats = authority.get_current_stats()
            except modal.exception.NotFoundError:
                return
            if not stats.num_total_runners and not stats.num_running_inputs and not stats.backlog:
                return
            time.sleep(2)
        raise RuntimeError("Old state authority has not stopped; replacement is blocked.")

    def deploy_backend(self, root, secret):
        self._run([sys.executable, "-m", "modal", "deploy", "--env", self.environment,
                   "sandboxes/sandbox/function.py"], root, self._environment(secret))

    def _environment(self, secret):
        env = {k: v for k, v in os.environ.items() if not k.startswith("MODAL_")}
        env.update(self.identity)
        env.pop("SOFTWARE_FACTORY_FORCE_ENV", None)
        env["FACTORY_CONFIG_SECRET"] = secret
        return env

    def preflight_backend(self, root):
        # Import the selected definition in a fresh process, without cloud deployment.
        # Verify actual middleware registration and named-snapshot injection before stopping anything.
        script = '''import pathlib, sys, modal
sys.path.insert(0, str(pathlib.Path.cwd() / "sandboxes"))
modal.is_local = lambda: False
import sandbox.function as backend
assert any(item.cls.__name__ == "MaintenanceMiddleware" for item in backend.web_app.user_middleware), "Maintenance middleware is required"
assert hasattr(backend, "deployment_configuration"), "Configuration export is required"
captured = []
original = modal.Secret.from_dict
def capture(values):
    captured.append(values)
    return original(values)
modal.Secret.from_dict = capture
backend.compile_control_plane_secrets(pathlib.Path.cwd())
assert any(item.get("FACTORY_MAINTENANCE_TRACKING") == "1" and item.get("FACTORY_CONFIG_SECRET") == "factory-validation" for item in captured), "Named configuration snapshots and maintenance tracking are required"
'''
        self._run([sys.executable, "-c", script], root, self._environment("factory-validation"))

    def _run(self, command, root, env):
        lines = queue.Queue()
        with subprocess.Popen(command, cwd=root, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True) as process:
            def collect():
                for line in process.stdout:
                    lines.put(line.rstrip())
                lines.put(None)
            threading.Thread(target=collect, daemon=True).start()
            deadline = time.monotonic() + 1800
            try:
                while True:
                    if time.monotonic() > deadline:
                        raise TimeoutError("Backend deployment exceeded 30 minutes.")
                    try:
                        line = lines.get(timeout=1)
                    except queue.Empty:
                        continue
                    if line is None:
                        break
                    for value in (*self.values.values(), *self.identity.values()):
                        if len(value) >= 8:
                            line = line.replace(value, "[redacted]")
                    self.log(line)
                if process.wait(timeout=10):
                    raise RuntimeError("Factory Backend deployment command failed; see deployment logs.")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()

    def verify_backend(self, commit):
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

    def deploy_dashboard(self, root, commit):
        ensure_headless_ssh_config()
        key = root.parent / "vps-key"
        key.write_text(self.values["RESOURCE_PLANE_SSH_PRIVATE_KEY"] + "\n")
        key.chmod(0o600)
        config = resolve_vps_ssh_config(key_path=key, dotenv=self.values)
        code = deploy_dashboard(config, factory_root=root, dotenv=self.values,
            control_plane_url=self.origin, dashboard_commit=commit, stream=False, log_cb=self.log)
        if code:
            raise RuntimeError("Factory Dashboard build/start failed; retry the dashboard from the pinned commit.")
        origin = f"https://{self.domain}"
        response = httpx.get(f"{origin}/api/health", timeout=30)
        response.raise_for_status()
        if response.json().get("dashboard_commit") != commit:
            raise RuntimeError("Live dashboard does not report the pinned deployment revision.")
        return origin
