"""Consolidated deep module for Modal sandbox provisioning.

Provides SandboxLauncher and RunningSandbox behind a clean execution seam,
encapsulating container image resolution, credential mounting, environment
compilation, tunnel negotiation, lifecycle registration, and SSH configuration.
"""

from __future__ import annotations

import os
from pathlib import Path
import json
from typing import Any, Callable
import uuid
from datetime import datetime, timezone
import base64
import modal

from sandbox.env_store import (
    VaultBundle, parse_env_text, resolve_sandbox_bundle, sandbox_env_flags, serialize_env_dict,
)
from sandbox import host_config
from sandbox.github_app._modal import bind_modal_access, guard_modal_access, issue_modal_access
from sandbox.host_config._registry import factory_repository_launch_signal
from sandbox.provenance import (
    factory_repository_identity, normalize_factory_commit, resolve_host_git_identity,
    resolve_host_software_factory_provenance, resolve_launch_creation_provenance, resolve_launch_repository,
)
from sandbox.config import (
    DEFAULT_T3_PORT, DEFAULT_WEB_PORT,
    IDLE_TIMEOUT_SECS, TIMEOUT_SECS, is_file_accessible, resolve_factory_credentials,
    resolve_factory_root, resolve_timezone,
)
from sandbox.sign_in_volumes import working_copies_for_launch
from sandbox.t3_usage._tokens import mint_launch_usage_env
from sandbox.core import LaunchRequest, LaunchResponse, validate_launch_request
from sandbox.running_sandbox import RunningSandbox
from sandbox.launch_options import apply_launch_options, launch_values, resolve_snapshot_launch_request
from sandbox._sandbox_startup import STARTUP_READY_CHECK, _sandbox_has_t3, sandbox_startup_args, wait_for_startup
from sandbox.agent_config._compiler import install_modal_context, resolve_effective_spec
from sandbox.skills import load_skills_for_launch, modal_startup_files
from sandbox.formatting import append_ssh_config, generate_ssh_config_snippet
from sandbox.t3 import configure_t3 as _configure_t3
from shared.image import REMOTE_STARTUP_SCRIPT, build_sandbox_image, load_ssh_pub_key


def _snapshot_repository(image_id: str) -> str | None:
    """Returns a snapshot's recorded source repository for launch-scope evaluation."""
    from sandbox.snapshots import snapshot_repository
    return snapshot_repository(image_id)


def _snapshot_repository_identity(image_id: str) -> str | None:
    """Returns the fully qualified source repository, or None when its owner was not recorded."""
    from sandbox.snapshots import snapshot_repository_identity
    return snapshot_repository_identity(image_id)


class SandboxLauncher:
    """Deep module for provisioning and configuring Modal sandboxes."""

    def __init__(
        self,
        client: modal.Client | None = None,
        build_image_fn: Callable[..., modal.Image] | None = None,
        load_pubkey_fn: Callable[[], str] | None = None,
        append_ssh_fn: Callable[..., bool] | None = None,
        resolve_git_identity_fn: Callable[[], dict[str, str]] | None = None,
        resolve_provenance_fn: Callable[[Path | None], dict[str, str]] | None = None,
        fetch_vault_env_fn: Callable[..., dict[str, str] | None] | None = None,
        fetch_vault_env_raw_fn: Callable[..., str | None] | None = None,
        fetch_vault_env_bundle_fn: Callable[..., dict[str, Any] | None] | None = None,
        fetch_vault_git_identity_fn: Callable[..., dict[str, str] | None] | None = None,
        resolve_vault_bundle_fn: Callable[..., VaultBundle | None] | None = None,
        log_cb: Callable[[str], None] | None = None, repo_root: Path | None = None,
        working_copies_fn: Callable[..., Any] | None = None,
        mint_usage_env_fn: Callable[..., dict[str, str]] | None = None,
    ) -> None:
        self.client = client
        self.working_copies_fn = working_copies_fn or working_copies_for_launch
        self.mint_usage_env_fn = mint_usage_env_fn or mint_launch_usage_env
        self.build_image_fn = build_image_fn or build_sandbox_image
        self.load_pubkey_fn = load_pubkey_fn or (lambda: host_config.ssh_public_key(load_ssh_pub_key))
        self.append_ssh_fn = append_ssh_fn or append_ssh_config
        self.resolve_git_identity_fn = resolve_git_identity_fn or (lambda: host_config.git_identity(resolve_host_git_identity))
        self.resolve_provenance_fn = resolve_provenance_fn or resolve_host_software_factory_provenance
        self.fetch_vault_env_fn = fetch_vault_env_fn
        self.fetch_vault_env_raw_fn = fetch_vault_env_raw_fn
        self.fetch_vault_env_bundle_fn = fetch_vault_env_bundle_fn
        self.fetch_vault_git_identity_fn = fetch_vault_git_identity_fn
        self.resolve_vault_bundle_fn = resolve_vault_bundle_fn or (
            resolve_sandbox_bundle
            if (fetch_vault_env_fn is None and fetch_vault_env_raw_fn is None and fetch_vault_env_bundle_fn is None)
            else None
        )
        self.log_cb = log_cb
        self.repo_root = repo_root

    def _emit_log(self, msg: str) -> None:
        if self.log_cb:
            try:
                self.log_cb(msg)
            except Exception:
                pass
        print(msg)

    def _resolve_repo_root(self) -> Path:
        if self.repo_root is not None:
            return self.repo_root
        root = resolve_factory_root()
        if is_file_accessible(root / "GLOSSARY.md") or not is_file_accessible(Path("/root/.env")):
            return root
        return Path("/root")

    @guard_modal_access
    def launch(
        self,
        req: LaunchRequest,
        register_ssh_config: bool = False,
    ) -> RunningSandbox:
        """Provisions a Modal sandbox and executes the post-launch setup pipeline."""
        self._emit_log("▶ Validating launch request...")
        if req.from_snapshot:
            req, _ = resolve_snapshot_launch_request(req)
        validate_launch_request(req)
        repo_root = self._resolve_repo_root()
        dotenv_file = repo_root / ".env"
        clean_repo = req.repo.strip().rstrip("/") if req.repo else None
        target_repo, org_name, bare_repo = None, None, None
        testing_baseline = False

        creds = resolve_factory_credentials(repo_root=repo_root, mutate_environ=True)
        effective_spec, spec_note = resolve_effective_spec({**os.environ, **creds.extra_env})
        if spec_note:
            self._emit_log(f"ℹ️ {spec_note}")
        on_host = host_config.on_factory_host()
        default_org = (host_config.github_org() if on_host else creds.gh_org_name) or ""
        factory_repository = factory_repository_identity(default_org)

        if req.modal:
            from sandbox.profiles import parse_modal_tokens_env
            if host_config.on_factory_host():
                if not host_config.modal_tokens():
                    raise ValueError("Modal development tooling (--modal) requires a Modal Profile in Factory Settings.")
            elif not parse_modal_tokens_env():
                raise ValueError("Modal development tooling (--modal) requires valid MODAL_TOKENS in environment or .env.")

        if clean_repo:
            launch_repository = resolve_launch_repository(
                clean_repo, default_org=default_org, testing=req.testing, on_factory_host=on_host
            )
            if launch_repository is not None:
                org_name = launch_repository.owner
                bare_repo = launch_repository.name
                target_repo = launch_repository.full_name
                testing_baseline = launch_repository.testing_baseline

        random_id = uuid.uuid4().hex[:8]
        default_app_name = f"test-{bare_repo}" if testing_baseline else bare_repo
        app_name = req.name or default_app_name or "sandbox"
        sandbox_name = f"{app_name}-{random_id}"
        self._emit_log(f"🔑 Resolving App '{app_name}' and sandbox instance '{sandbox_name}'...")

        snapshot_t3: bool | None = None
        if req.from_snapshot:
            snapshot_t3 = req.snapshot_has_t3
            if snapshot_t3 is None:
                from sandbox.snapshots import snapshot_has_t3 as read_snapshot_t3
                snapshot_t3 = read_snapshot_t3(req.from_snapshot)
        skills = None if req.from_snapshot else load_skills_for_launch()

        pubkey_content = self.load_pubkey_fn()
        target_client = self.client
        if target_client is None:
            from sandbox.profiles import get_client_for_profile
            target_client = get_client_for_profile(req.profile)

        app = (
            modal.App.lookup(app_name, client=target_client, create_if_missing=True)
            if target_client
            else modal.App.lookup(app_name, create_if_missing=True)
        )

        effects = apply_launch_options({
            **launch_values(req), "testing": req.testing or snapshot_t3 is False, "instance_name": sandbox_name,
        })
        browser_active = True

        if req.from_snapshot:
            self._emit_log(f"🏗️ Loading container image from snapshot {req.from_snapshot}...")
            image = modal.Image.from_id(req.from_snapshot)
        else:
            self._emit_log("🏗️ Resolving container base image and tooling layers...")
            image = self.build_image_fn(
                modal_tooling=req.modal,
                react_native=req.react_native,
                xfce=req.xfce,
            )

        cloudflare_active = not req.no_cloudflare
        from sandbox._launcher_secrets import build_sandbox_secrets

        on_host = os.environ.get("FACTORY_BACKEND_LOCAL") == "1"
        secret_options = {"host_config": True} if on_host else {}
        snapshot_identity = (
            _snapshot_repository_identity(req.from_snapshot) if req.from_snapshot else None
        )
        if snapshot_identity and not target_repo:
            target_repo = snapshot_identity
            org_name, bare_repo = snapshot_identity.split("/", 1)
        target_repo_name = target_repo or (
            _snapshot_repository(req.from_snapshot) if req.from_snapshot else None
        )
        from sandbox.sandbox_credentials import mint_launch_credential

        launch_api_env = mint_launch_credential(
            target_repo, {**os.environ, **creds.extra_env}, warn=self._emit_log
        )
        access_env = issue_modal_access(target_repo_name, sandbox_name)
        if access_env:
            launch_api_env = {**launch_api_env, **access_env}
            self._modal_access_id = sandbox_name
        launch_secrets = build_sandbox_secrets(
            dotenv_file,
            target_repository_name=target_repo_name,
            factory_repository=factory_repository or factory_repository_identity(
                creds.gh_org_name
            ),
            launch_api_env=launch_api_env,
            modal_requested=req.modal, tunnel_requested=cloudflare_active,
            **secret_options,
        )
        sandbox_secrets = launch_secrets.secrets

        target_tz = host_config.timezone(lambda: resolve_timezone(repo_root))
        env: dict[str, str | None] = {
            "SSH_AUTHORIZED_KEY": pubkey_content, "PORT": str(DEFAULT_WEB_PORT),
            "HOSTNAME": "0.0.0.0", "APP_NAME": sandbox_name,
            "MODAL_APP_NAME": app_name, "SANDBOX_NAME": sandbox_name,
            **factory_repository_launch_signal(target_repo_name, factory_repository),
            "TZ": target_tz, "DEFAULT_TIMEZONE": target_tz,
            "OPENCODE_ENV_PATH": "/root/.config/opencode/opencode.env",
        }
        env.update(self.resolve_git_identity_fn())
        provenance = resolve_launch_creation_provenance(self.resolve_provenance_fn, repo_root, from_snapshot=req.from_snapshot)
        env.update(provenance)

        if bare_repo:
            try:
                vault_bundle: VaultBundle | None = None
                if self.resolve_vault_bundle_fn:
                    vault_bundle = self.resolve_vault_bundle_fn(bare_repo, org_name=org_name)
                elif self.fetch_vault_env_bundle_fn:
                    b = self.fetch_vault_env_bundle_fn(bare_repo, org_name=org_name)
                    if b:
                        all_v = {k: v for c in b.get("files", {}).values() if isinstance(c, str) for k, v in parse_env_text(c).items()}
                        raw = b.get("files", {}).get("default.env") or (next(iter(b["files"].values())) if b.get("files") else None)
                        git_id = self.fetch_vault_git_identity_fn(bare_repo, org_name=org_name) if self.fetch_vault_git_identity_fn else {}
                        vault_bundle = VaultBundle(
                            env_dict=all_v, encoded_bundle=base64.b64encode(json.dumps(b).encode("utf-8")).decode("ascii"),
                            dotenv_b64=base64.b64encode(raw.encode("utf-8")).decode("ascii") if raw else None,
                            git_author_name=(git_id or {}).get("GIT_AUTHOR_NAME"),
                            git_author_email=(git_id or {}).get("GIT_AUTHOR_EMAIL"), tz=all_v.get("TZ"),
                        )
                if vault_bundle is None and (self.fetch_vault_env_raw_fn or self.fetch_vault_env_fn or self.fetch_vault_git_identity_fn):
                    raw_v, v_dict = None, None
                    if self.fetch_vault_env_raw_fn:
                        raw_v = self.fetch_vault_env_raw_fn(bare_repo, org_name=org_name)
                        if raw_v is not None: v_dict = parse_env_text(raw_v)
                    if v_dict is None and self.fetch_vault_env_fn:
                        v_dict = self.fetch_vault_env_fn(bare_repo, org_name=org_name)
                        if v_dict is not None: raw_v = serialize_env_dict(v_dict)
                    git_id = self.fetch_vault_git_identity_fn(bare_repo, org_name=org_name) if self.fetch_vault_git_identity_fn else {}
                    vault_bundle = VaultBundle(
                        env_dict=v_dict or {},
                        dotenv_b64=base64.b64encode(raw_v.encode("utf-8")).decode("ascii") if raw_v else None,
                        git_author_name=(git_id or {}).get("GIT_AUTHOR_NAME"),
                        git_author_email=(git_id or {}).get("GIT_AUTHOR_EMAIL"), tz=(v_dict or {}).get("TZ"),
                    )
                if vault_bundle:
                    if vault_bundle.encoded_bundle: env["VAULT_ENV_BUNDLE_B64"] = vault_bundle.encoded_bundle
                    env.update(sandbox_env_flags())
                    if vault_bundle.dotenv_b64: env["VAULT_DOTENV_B64"] = vault_bundle.dotenv_b64
                    if vault_bundle.git_author_name: env["TARGET_GIT_AUTHOR_NAME"] = vault_bundle.git_author_name
                    if vault_bundle.git_author_email:
                        env["TARGET_GIT_AUTHOR_EMAIL"] = vault_bundle.git_author_email
                        self._emit_log(f"👤 Resolved repo-specific Git identity from Central Config Store (config) for {bare_repo}...")
                    if vault_bundle.tz: env["TZ"] = vault_bundle.tz
                    if vault_bundle.env_dict:
                        from sandbox._launcher_secrets import filter_repository_env

                        repository_env = filter_repository_env(vault_bundle.env_dict)
                        if repository_env:
                            sandbox_secrets.append(modal.Secret.from_dict(repository_env))
                        self._emit_log(f"🔐 Injected {len(repository_env)} secrets from Central Config Store (config) into {bare_repo}...")
                    else:
                        self._emit_log(f"ℹ️ No secrets found for {bare_repo} in Central Config Store (config).")
            except Exception as e:
                self._emit_log(f"⚠️ Central Config Store (config) resolution skipped: {e}")

        if req.from_snapshot: env["RESUME_SNAPSHOT"] = "1"
        if clean_repo is None: env["NO_REPO"] = "1"
        if target_repo: env["GH_REPO"] = target_repo
        env.update(effects.env)  # Launch Options: variables, tunnel ports and volumes come from the registry
        limits = host_config.modal_limits(req.vm)  # one resolved result feeds the create call and the context
        compiled_defaults = install_modal_context(
            env, effective_spec, request=req, sandbox_name=sandbox_name,
            repository=bare_repo, has_github=bool(access_env),
            effects_env=effects.env, has_t3=snapshot_t3 is not False,
            has_factory_host=host_config.factory_host_delivered(launch_secrets.env),
            resources=host_config.workstation_resources(limits, backend="modal"),
        )
        if "MODAL_PROFILE" not in env and os.environ.get("MODAL_PROFILE"): env["MODAL_PROFILE"] = os.environ["MODAL_PROFILE"]
        encrypted_ports, volumes, memory_gb = effects.encrypted_ports, effects.volumes, effects.memory_gb
        # A snapshot without T3 is launched as testing, but it has no T3 usage to sync, so persistence stays off.
        t3_persist_enabled = effects.t3_persist and snapshot_t3 is not False
        if snapshot_t3 is False: env["ENABLE_T3_PERSISTENCE"] = "0"

        feature_flags = [
            (not req.no_cloudflare, "Cloudflare Tunnel"), (req.full_clone, "Full Git Clone"),
            (req.react_native, "React Native"), (snapshot_t3 is not False, "T3 Code"),
            (t3_persist_enabled, "T3 Usage Persistence"), (req.modal, "Modal"),
            (req.sops, "SOPS"), (browser_active, "Browser"),
            (req.xfce, "XFCE Desktop"),
        ]
        features = [label for active, label in feature_flags if active]
        runtime_desc = "VM Sandbox" if req.vm else "Sandbox"
        self._emit_log(f"📋 Configuration: {runtime_desc} | Features: {', '.join(features)}")

        created_at_iso = datetime.now(timezone.utc).isoformat()
        tags: dict[str, str] = {
            "instance_name": sandbox_name, "app_name": app_name,
            **({"repository": bare_repo} if bare_repo else {}),
            **({"repository_owner": org_name} if bare_repo and org_name else {}),
            "software_factory_commit": normalize_factory_commit(provenance.get("SOFTWARE_FACTORY_COMMIT")) or normalize_factory_commit(provenance.get("SOFTWARE_FACTORY_COMMIT_SHORT")) or "unknown",
            "software_factory_dirty": provenance.get("SOFTWARE_FACTORY_DIRTY", "0"),
            "created_at": created_at_iso, "timeout_secs": str(TIMEOUT_SECS),
        }

        sandbox_kwargs: dict[str, Any] = {
            "timeout": TIMEOUT_SECS, "idle_timeout": IDLE_TIMEOUT_SECS, "image": image,
            "app": app, "name": sandbox_name, "tags": tags,
            "volumes": volumes, "unencrypted_ports": [22], "encrypted_ports": encrypted_ports,
            "env": env, "runtime": "vm" if req.vm else "gvisor",
            **host_config.modal_resource_kwargs(limits),
            "readiness_probe": modal.Probe.with_exec("python3", "-c", STARTUP_READY_CHECK, interval_ms=500),
        }
        if target_client is not None:
            sandbox_kwargs["client"] = target_client

        enabled = snapshot_t3 is not False
        config = {**os.environ, **creds.extra_env} if enabled else {}
        if enabled and t3_persist_enabled:
            env.update(self.mint_usage_env_fn(config, sandbox_name, self._emit_log))
        with self.working_copies_fn(config, req, target_client, env, volumes, tags, self._emit_log, enabled=enabled) as claims:
            # A secret-free plan lets the shared interpreter configure Providers for new images;
            # older snapshots and pinned images keep the inline startup fallback. Extra accounts (ADR 0214) are
            # named by instance, display name and home only; a plan never carries a credential.
            extra_accounts = {provider: rows for provider, rows in claims.instance_plan().items() if rows}
            env["FACTORY_PROVIDER_PLAN_B64"] = base64.b64encode(json.dumps(
                {
                    "home": "/root",
                    "t3_base": "/root/.t3",
                    "opencode_env": "/root/.config/opencode/opencode.env",
                    "t3_defaults_path": "/run/factory/t3-defaults.json",
                    **({"accounts": extra_accounts} if extra_accounts else {}),
                },
                separators=(",", ":"),
            ).encode("utf-8")).decode("ascii")
            self._emit_log("🚀 Instantiating Modal Sandbox container...")
            startup_defaults = {**compiled_defaults, **(modal_startup_files(skills) if skills is not None else {})}
            startup_args = sandbox_startup_args(
                req.github_branch, REMOTE_STARTUP_SCRIPT, from_snapshot=bool(req.from_snapshot), defaults=startup_defaults,
            )
            with modal.enable_output():
                sandbox = modal.Sandbox.create(
                    *startup_args,
                    secrets=[*sandbox_secrets, *claims.secrets], **sandbox_kwargs,
                )
            claims.bind(sandbox.object_id)

        if access_env:
            bind_modal_access(sandbox_name, sandbox.object_id)
            self._modal_access_id = sandbox.object_id
        self._emit_log(f"📦 Modal Sandbox container created: {sandbox.object_id}")
        wait_for_startup(sandbox, self._emit_log)

        t3_presence = _sandbox_has_t3(sandbox) if req.from_snapshot else True
        has_t3 = t3_presence is True
        if t3_presence is False:
            self._emit_log("ℹ️ T3 Code is absent in this snapshot; restored without T3 services.")
            t3_persist_enabled = False
        elif t3_presence is None:
            self._emit_log("⚠️ Could not determine whether this snapshot contains T3; pairing setup was skipped.")
            t3_persist_enabled = False

        self._emit_log("🌐 Resolving network tunnels and connection endpoints...")
        ssh_info, metro_url, t3_url, xfce_url = None, None, None, None
        try:
            tunnels = sandbox.tunnels()
            if 22 in tunnels: ssh_info = tunnels[22].tcp_socket
            if req.react_native and req.metro_port in tunnels: metro_url = tunnels[req.metro_port].url
            if has_t3 and DEFAULT_T3_PORT in tunnels: t3_url = tunnels[DEFAULT_T3_PORT].url
            if req.xfce:
                if req.xfce_port != DEFAULT_WEB_PORT and req.xfce_port in tunnels:
                    xfce_url = tunnels[req.xfce_port].url
                elif cloudflare_active:
                    tunnel_domain = host_config.tunnel_domain(lambda: os.getenv("MODAL_SANDBOX_TUNNEL_DOMAIN") or os.getenv("CLOUDFLARE_TUNNEL_DOMAIN", ""))
                    if tunnel_domain:
                        domain_url = tunnel_domain if tunnel_domain.startswith(("http://", "https://")) else f"https://{tunnel_domain}"
                        xfce_url = f"{domain_url}/vnc.html?autoconnect=true&resize=remote"
                    else:
                        xfce_url = f"http://localhost:{req.xfce_port}/vnc.html?autoconnect=true&resize=remote"
                else:
                    xfce_url = f"http://localhost:{req.xfce_port}/vnc.html?autoconnect=true&resize=remote"
        except Exception as exc:
            self._emit_log(f"⚠️ Failed resolving tunnel URLs: {exc}")

        if has_t3 and t3_url:
            self._emit_log("⚡ Configuring T3 Code server access...")
            _configure_t3(sandbox, t3_url, sandbox_name)
            self._emit_log(f"✓ T3 Code server ready: {t3_url}")
            from sandbox.writing_model import apply_on_launch
            apply_on_launch(sandbox, {**os.environ, **creds.extra_env}, self._emit_log)

        ssh_cmd, ssh_config_snippet = None, None
        instance_name = sandbox_name
        if ssh_info:
            ssh_cmd = f"ssh -i ~/.ssh/modal-sandbox -o StrictHostKeyChecking=no -p {ssh_info[1]} root@{ssh_info[0]}"
            ssh_config_snippet = generate_ssh_config_snippet(
                instance_name=instance_name, ssh_host=ssh_info[0], ssh_port=ssh_info[1],
            )

        try:
            from sandbox.lifecycle import record_sandbox_connection_info
            record_sandbox_connection_info(
                sandbox.object_id, ssh_command=ssh_cmd, ssh_config=ssh_config_snippet,
                t3_pair_url=None, has_t3=has_t3,
                created_at=created_at_iso, timeout_secs=TIMEOUT_SECS,
            )
        except Exception:
            pass

        if register_ssh_config and ssh_info and not getattr(req, "no_ssh_config", False):
            try:
                self.append_ssh_fn(
                    instance_name=instance_name, ssh_host=ssh_info[0], ssh_port=ssh_info[1],
                )
            except Exception as exc:
                self._emit_log(f"⚠️ Could not update SSH config: {exc}")

        self._emit_log(f"📡 SSH connection ready: {ssh_cmd}")
        self._emit_log("✨ Sandbox launched successfully! All background services active.")

        self._modal_access_id = None
        response = LaunchResponse(
            sandbox_id=sandbox.object_id, app_name=app_name, sandbox_name=sandbox_name,
            ssh_info=ssh_info, ssh_command=ssh_cmd, ssh_config=ssh_config_snippet,
            metro_url=metro_url, metro_port=req.metro_port if req.react_native else None,
            t3_url=t3_url, t3_port=DEFAULT_T3_PORT if has_t3 else None,
            t3_pair_url=None, t3_qr_code=None,
            codex_profile=claims.label("codex"),
            claude_profile=claims.label("claude"),
            sign_ins=claims.report(),
            t3_persist=t3_persist_enabled,
            xfce_url=xfce_url, xfce_port=req.xfce_port if req.xfce else None,
            xfce_password=req.xfce_password if req.xfce else None,
            memory_gb=memory_gb, software_factory_commit=normalize_factory_commit(provenance.get("SOFTWARE_FACTORY_COMMIT")) or normalize_factory_commit(provenance.get("SOFTWARE_FACTORY_COMMIT_SHORT")),
            cloudflare_enabled=cloudflare_active, sops_enabled=req.sops, is_vm=req.vm,
        )
        return RunningSandbox(sandbox=sandbox, response=response)

    @classmethod
    def run(
        cls,
        req: LaunchRequest,
        repo_root: Path | None = None,
        register_ssh_config: bool = False,
        **kwargs: Any,
    ) -> RunningSandbox:
        """Instantiates a SandboxLauncher and launches the requested sandbox."""
        launcher = cls(repo_root=repo_root, **kwargs)
        return launcher.launch(req, register_ssh_config=register_ssh_config)


def launch_sandbox(
    req: LaunchRequest,
    repo_root: Path | None = None,
    register_ssh_config: bool = False,
    **kwargs: Any,
) -> Any:
    """Convenience functional seam dispatching to the selected Sandbox Backend."""
    if req.backend in {"openshell", "docker"}:
        from importlib import import_module

        from sandbox.apps._store import get_default_store

        launch_backend = import_module(f"sandbox.{req.backend}._launch").launch
        return launch_backend(req, store=get_default_store(), log_cb=kwargs.get("log_cb"))
    return SandboxLauncher.run(req=req, repo_root=repo_root, register_ssh_config=register_ssh_config, **kwargs)
