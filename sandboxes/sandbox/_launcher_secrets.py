"""Builds filtered Modal Secret definitions for child sandboxes."""

from __future__ import annotations

import json
import os
from pathlib import Path

import modal

_HOST_ONLY_EXCLUDED_KEYS: frozenset[str] = frozenset(
    {
        "SSH_AUTHORIZED_KEY",
        "CODEX_STATUS_SECRET",
        "CLAUDE_STATUS_SECRET",
        "T3_USAGE_SECRET",
        "FACTORY_BACKEND_LOCAL",
        "FACTORY_STATE_DB_PATH",
        "FACTORY_STATE_DIR",
        "FACTORY_MAINTENANCE_TRACKING",
        "FACTORY_INSTANCE_ROLE",
        "FACTORY_STAGING_BACKGROUND_WORKERS",
        "FACTORY_COMPOSE_FILE",
        "FACTORY_COMPOSE_BUILD_FILE",
        "FACTORY_ENABLE_TESTING_WORKER",
        "STAGING_WEB_UI_USERNAME",
        "STAGING_WEB_UI_PASSWORD",
        "T3_HOST_STATE_DIR",
        "SANDBOX_CONTROL_PLANE_URL",
        "DASHBOARD_CONTAINER_NAME",
        "DASHBOARD_COMPOSE_PROJECT",
    }
)

_FACTORY_HOST_ONLY_KEYS: tuple[str, ...] = (
    "RESOURCE_PLANE_SSH_HOST", "RESOURCE_PLANE_SSH_USER", "RESOURCE_PLANE_SSH_PORT",
    "RESOURCE_PLANE_SSH_KEY", "RESOURCE_PLANE_SSH_PRIVATE_KEY", "FACTORY_HOST_KNOWN_HOSTS",
    "DEPLOYMENT_HOST_SSH_HOST", "DEPLOYMENT_HOST_SSH_USER", "DEPLOYMENT_HOST_SSH_PORT", "DEPLOYMENT_HOST_SSH_KEY",
)

_SANDBOX_ENV_PASSTHROUGH_KEYS: tuple[str, ...] = (
    "GH_TOKEN",
    "GH_ORG_NAME",
    "CLOUDFLARE_TUNNEL_TOKEN",
    "OPENCODE_GO_API_KEY",
    "EXA_API_KEY",
    "CONTEXT7_API_KEY",
    "ANTIGRAVITY_TOKENS",
    "AGE_PRIVATE_KEY",
    "SOPS_AGE_KEY",
    "MODAL_TOKENS",
    "WEB_UI_USERNAME",
    "WEB_UI_PASSWORD",
    "RESOURCE_PLANE_DOMAIN",
    "RESOURCE_PLANE_ADMIN_TOKEN",
    "APPS_BASE_DOMAIN",
    "DEFAULT_TIMEZONE",
    "MODAL_SANDBOX_ENDPOINT_URL",
    "CODEX_PROFILE_VOLUME_PREFIX",
    "CLAUDE_PROFILE_VOLUME_PREFIX",
)


def build_sandbox_secrets(
    dotenv_file: Path,
    *,
    target_repository_name: str | None = None,
    host_antigravity: bool = False,
    host_opencode: bool = False,
    host_config: bool = False,
    log_cb=None,
) -> list[modal.Secret]:
    """Resolves Modal Secrets injected into child sandboxes while excluding host-only backend vars."""
    if dotenv_file.is_file():
        from dotenv import dotenv_values

        filtered = {
            k: v
            for k, v in dotenv_values(dotenv_file).items()
            if k not in _HOST_ONLY_EXCLUDED_KEYS and v is not None
        }
    else:
        filtered = {
            k: os.environ[k]
            for k in _SANDBOX_ENV_PASSTHROUGH_KEYS
            if k in os.environ and os.environ[k]
        }
    from sandbox.host_config import REGISTRY
    from sandbox.host_config._registry import launch_scope_allows
    from sandbox.provenance import FACTORY_REPOSITORY_NAME

    for key in REGISTRY.keys:
        if key.launch_env and not launch_scope_allows(key, target_repository_name):
            filtered.pop(key.launch_env, None)
    if target_repository_name != FACTORY_REPOSITORY_NAME:
        # The Factory Host connection belongs to the factory's own repository: a project or standalone
        # sandbox never inherits host-administration credentials from a stale .env (ADR 0185).
        for variable in _FACTORY_HOST_ONLY_KEYS:
            filtered.pop(variable, None)
    credential_sources: dict[str, str] = {}
    if host_config and os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        from sandbox.host_config import apply_to_secrets

        # The store beats dotenv and process environment; an unset value removes a stale one.
        apply_to_secrets(filtered, target_repository_name, credential_sources)
        if credential_sources:
            filtered["FACTORY_CREDENTIAL_SOURCES"] = json.dumps(credential_sources, sort_keys=True)
    if host_antigravity and os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        from sandbox.antigravity import AccountService

        # Override dotenv as well as process environment, even when the store is empty.
        accounts = AccountService().export()
        filtered["ANTIGRAVITY_TOKENS"] = json.dumps(accounts)
        if not accounts and log_cb:
            log_cb("Antigravity sign-in required: sandbox creation will continue. Add an account in Antigravity Profiles or sign in manually in the sandbox.")
    if host_opencode and os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        from sandbox.opencode import SignInService

        # The host sign-in overrides dotenv and process environment; an empty store removes a stale key.
        key = SignInService().export()
        if key:
            filtered["OPENCODE_GO_API_KEY"] = key
        else:
            filtered.pop("OPENCODE_GO_API_KEY", None)
            if log_cb:
                log_cb("OpenCode sign-in required: sandbox creation will continue. Add an OpenCode Sign-in in Settings → Providers or set the key manually in the sandbox.")
    if filtered.get("ANTIGRAVITY_TOKENS"):
        # The sandbox's startup script reads the CLI's client from its own environment. It comes from the repository
        # constants, never from the operator's environment or .env (ADR 0130, decision 10).
        from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET

        filtered["ANTIGRAVITY_CLIENT_ID"] = ANTIGRAVITY_CLIENT_ID
        filtered["ANTIGRAVITY_CLIENT_SECRET"] = ANTIGRAVITY_CLIENT_SECRET
    else:
        filtered.pop("ANTIGRAVITY_CLIENT_ID", None)
        filtered.pop("ANTIGRAVITY_CLIENT_SECRET", None)
    return [modal.Secret.from_dict(filtered)] if filtered else []
