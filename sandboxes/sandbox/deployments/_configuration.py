"""Complete, immutable factory configuration snapshots and explicit deployment identity."""

import hashlib
import json
import os
from pathlib import Path

import modal

from sandbox.config import collect_control_plane_secrets_dict
from sandbox.profiles import get_profile_credentials, get_active_profile_name, load_profiles_config, parse_modal_tokens_data

APP_NAME = "sandbox-deployment-backend"
CONFIG_KEY = "DEPLOYMENT_FACTORY_CONFIG"
PROVENANCE_KEYS = {"SOFTWARE_FACTORY_COMMIT", "SOFTWARE_FACTORY_COMMIT_SHORT", "SOFTWARE_FACTORY_REF", "SOFTWARE_FACTORY_DIRTY"}


def encode_configuration(values: dict[str, str]) -> dict[str, str]:
    clean = {k: v for k, v in values.items() if k not in PROVENANCE_KEYS
             and k not in (CONFIG_KEY, "FACTORY_CONFIG_ID", "FACTORY_CONFIG_SECRET")}
    raw = json.dumps(clean, sort_keys=True, separators=(",", ":"))
    return {**clean, CONFIG_KEY: raw, "FACTORY_CONFIG_ID": hashlib.sha256(raw.encode()).hexdigest()}


def configuration() -> dict[str, str]:
    raw = os.environ.get(CONFIG_KEY, "")
    if not raw:
        raise ValueError("Complete factory configuration is missing; bootstrap Deployment Backend through the CLI.")
    values = json.loads(raw)
    if not isinstance(values, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in values.items()):
        raise ValueError("Factory configuration must be a string-to-string mapping.")
    return values


def deployment_identity(values: dict[str, str]) -> dict[str, str]:
    token_id, token_secret = values.get("MODAL_TOKEN_ID"), values.get("MODAL_TOKEN_SECRET")
    environment = values.get("MODAL_ENVIRONMENT") or "main"
    if not (token_id and token_secret):
        profiles = parse_modal_tokens_data(values.get("MODAL_TOKENS", ""))
        name = values.get("MODAL_PROFILE")
        selected = profiles.get(name) if name else next((p for p in profiles.values() if p.get("active")), None)
        if selected is None and not name and len(profiles) == 1:
            selected = next(iter(profiles.values()))
        if selected:
            token_id, token_secret = selected["token_id"], selected["token_secret"]
            environment = values.get("MODAL_ENVIRONMENT") or selected.get("environment", "main")
    if not (token_id and token_secret):
        raise ValueError("Configure MODAL_TOKEN_ID/MODAL_TOKEN_SECRET, or select an active MODAL_TOKENS profile for deployments.")
    return {"MODAL_TOKEN_ID": token_id, "MODAL_TOKEN_SECRET": token_secret, "MODAL_ENVIRONMENT": environment}


def bootstrap_configuration(root: Path) -> dict[str, str]:
    values = collect_control_plane_secrets_dict(repo_root=root)
    for key in ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "MODAL_PROFILE", "MODAL_ENVIRONMENT"):
        if os.environ.get(key):
            values.setdefault(key, os.environ[key])
    if not values.get("MODAL_TOKENS") and not values.get("MODAL_TOKEN_ID"):
        creds = get_profile_credentials()
        if creds:
            values.update({"MODAL_TOKEN_ID": creds["token_id"], "MODAL_TOKEN_SECRET": creds["token_secret"]})
            selected = load_profiles_config().get(get_active_profile_name(), {})
            values.setdefault("MODAL_ENVIRONMENT", selected.get("environment", "main"))
    deployment_identity(values)  # Fail before publishing an unusable deployment service.
    return encode_configuration(values)


def snapshot_secret(values: dict[str, str], client, environment: str) -> str:
    encoded = encode_configuration(values)
    name = f"factory-config-{encoded['FACTORY_CONFIG_ID'][:40]}"
    modal.Secret.objects.create(name, encoded, allow_existing=True, client=client, environment_name=environment)
    return name


def deployment_client_kwargs() -> dict[str, object]:
    """Returns explicit Modal client kwargs only when running on the Factory Host."""
    if os.environ.get("FACTORY_BACKEND_LOCAL") != "1":
        return {}
    profiles = load_profiles_config()
    target = get_active_profile_name()
    creds = profiles.get(target) if target else None
    if not creds or not creds.get("token_id") or not creds.get("token_secret"):
        return {}
    kwargs: dict[str, object] = {
        "client": modal.Client.from_credentials(str(creds["token_id"]), str(creds["token_secret"]))
    }
    env_name = os.environ.get("MODAL_ENVIRONMENT") or creds.get("environment")
    if env_name:
        kwargs["environment_name"] = str(env_name)
    return kwargs
