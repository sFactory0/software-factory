"""Modal multi-profile configuration and client management.

Discovers configured workspace profiles and supplies authenticated modal.Client instances scoped to them.

On a Factory Host or Local Factory the profiles are the Modal Profiles of the Host Configuration store
(MODAL_TOKENS is imported into it once). Local CLI launches read MODAL_TOKENS in the environment or ~/.modal.toml.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import tomllib
from typing import Any, NamedTuple

import modal

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path.home() / ".modal.toml"

_CLIENT_CACHE: dict[str | tuple[str, str], modal.Client] = {}


def get_config_path(override_path: Path | str | None = None) -> Path:
    """Returns the effective modal toml configuration file path."""
    if override_path is not None:
        return Path(override_path).expanduser().resolve()
    env_path = os.environ.get("MODAL_CONFIG_PATH")
    if env_path:
        return Path(env_path).expanduser().resolve()
    return DEFAULT_CONFIG_PATH.expanduser().resolve()


def parse_modal_tokens_data(raw: str | Any) -> dict[str, dict[str, Any]]:
    """Parses a JSON string or list structure into profile configurations."""
    if not raw:
        return {}
    if isinstance(raw, str):
        cleaned = raw.strip()
        if (cleaned.startswith("'") and cleaned.endswith("'")) or (cleaned.startswith('"') and cleaned.endswith('"')):
            if cleaned[1:].strip().startswith(("{", "[")):
                cleaned = cleaned[1:-1].strip()
        try:
            data = json.loads(cleaned)
        except Exception as exc:
            logger.warning("Failed to parse MODAL_TOKENS JSON: %s", exc)
            return {}
    elif isinstance(raw, list):
        data = raw
    elif isinstance(raw, dict):
        data = [raw]
    else:
        return {}

    if isinstance(data, dict):
        data = [data]

    if not isinstance(data, list):
        return {}

    profiles: dict[str, dict[str, Any]] = {}
    for idx, entry in enumerate(data):
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or entry.get("profile") or f"profile-{idx+1}").strip()
        slug = re.sub(r"[^a-zA-Z0-9_-]", "-", name.lower().strip()).strip("-") or f"profile-{idx+1}"
        token_id = entry.get("token_id")
        token_secret = entry.get("token_secret")
        if token_id and token_secret:
            prof: dict[str, Any] = {
                "token_id": str(token_id),
                "token_secret": str(token_secret),
                "environment": str(entry.get("environment", "main")),
            }
            if entry.get("active") is True:
                prof["active"] = True
            profiles[slug] = prof
    return profiles


def parse_modal_tokens_env() -> dict[str, dict[str, Any]]:
    """Parses MODAL_TOKENS environment variable containing a JSON array of profile objects."""
    return parse_modal_tokens_data(os.environ.get("MODAL_TOKENS", ""))


def _stored_profiles() -> dict[str, dict[str, Any]] | None:
    """The Host Configuration's Modal Profiles in this module's shape, or ``None`` off a Factory Host."""
    from sandbox.host_config import ModalProfiles, on_factory_host

    if not on_factory_host():
        return None
    profiles: dict[str, dict[str, Any]] = {}
    for entry in ModalProfiles().entries():
        profiles[entry.name] = {
            "token_id": entry.token_id,
            "token_secret": entry.token_secret,
            "environment": entry.environment or "main",
        }
        if entry.default:
            profiles[entry.name]["active"] = True
    return profiles


def load_profiles_config(config_path: Path | str | None = None) -> dict[str, dict[str, Any]]:
    """Loads profiles from the host store, else from MODAL_TOKENS env or the modal configuration file."""
    if config_path is None:
        stored = _stored_profiles()
        if stored is not None:
            # The store is authoritative on a host: a stale environment never adds or overrides a profile.
            return stored
        env_profiles = parse_modal_tokens_env()
        if env_profiles:
            return env_profiles

    path = get_config_path(config_path)
    try:
        present = path.is_file()
    except OSError:
        present = False
    if not present:
        return {}
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        profiles: dict[str, dict[str, Any]] = {}
        for key, val in data.items():
            if isinstance(val, dict) and "token_id" in val:
                profiles[key] = dict(val)
        return profiles
    except Exception as exc:
        logger.warning("Failed to load modal config from %s: %s", path, exc)
        return {}


def get_active_profile_name(config_path: Path | str | None = None) -> str | None:
    """Determines the active profile name from environment or loaded profiles."""
    stored = _stored_profiles() if config_path is None else None
    if stored:
        # The default profile saved on a host wins over a MODAL_PROFILE left in the environment.
        return next((name for name, data in stored.items() if data.get("active") is True), next(iter(stored)))

    env_profile = os.environ.get("MODAL_PROFILE")
    if env_profile:
        return env_profile

    profiles = load_profiles_config(config_path)
    for name, data in profiles.items():
        if data.get("active") is True:
            return name

    # Fall back to first profile if none marked explicitly active
    if profiles:
        return next(iter(profiles.keys()))

    return None


def get_available_profiles(config_path: Path | str | None = None) -> list[dict[str, Any]]:
    """Lists configured profiles without exposing secrets."""
    profiles = load_profiles_config(config_path)
    active_name = get_active_profile_name(config_path)

    result: list[dict[str, Any]] = []
    for name, data in profiles.items():
        result.append({
            "name": name,
            "active": (name == active_name),
            "environment": data.get("environment", "main"),
        })

    return result


def get_client_for_profile(
    profile_name: str | None = None,
    config_path: Path | str | None = None,
    use_cache: bool = True,
) -> modal.Client:
    """Builds or retrieves a cached modal.Client for the given profile name."""
    from sandbox.host_config import on_factory_host

    active_profile = get_active_profile_name(config_path)
    target_profile = profile_name if profile_name and profile_name != "all" else active_profile

    # The key covers the config source and the profile name. The Factory Host store keeps the bare name, since every
    # change to it clears this cache (_modal_profiles); any other source is keyed by its resolved config file path, so
    # one name in two files never shares a client. MODAL_TOKENS is not part of the key: nothing sets it at runtime.
    cache_key: str | tuple[str, str] = "__default__"
    if target_profile:
        if config_path is None and on_factory_host():
            cache_key = target_profile
        else:
            cache_key = (str(get_config_path(config_path)), target_profile)
    if use_cache and cache_key in _CLIENT_CACHE:
        return _CLIENT_CACHE[cache_key]

    profiles = load_profiles_config(config_path)

    if target_profile and target_profile in profiles:
        creds = profiles[target_profile]
        token_id = creds.get("token_id")
        token_secret = creds.get("token_secret")
        if token_id and token_secret:
            client = modal.Client.from_credentials(token_id, token_secret)
            if use_cache:
                _CLIENT_CACHE[cache_key] = client
            return client

    # Fallback to default client from environment. A named target stays uncached, so a name that gains credentials
    # later gets them; only the default target keeps its environment client cached.
    client = modal.Client.from_env()
    if use_cache and not target_profile:
        _CLIENT_CACHE[cache_key] = client
    return client


def get_all_clients(
    config_path: Path | str | None = None,
    use_cache: bool = True,
) -> dict[str, modal.Client]:
    """Returns authenticated modal.Client instances for all configured profiles."""
    profiles = load_profiles_config(config_path)
    clients: dict[str, modal.Client] = {}

    for name in profiles:
        try:
            clients[name] = get_client_for_profile(name, config_path=config_path, use_cache=use_cache)
        except Exception as exc:
            logger.warning("Could not initialize client for profile %s: %s", name, exc)

    if not clients:
        try:
            clients["default"] = modal.Client.from_env()
        except Exception as exc:
            logger.warning("Could not initialize default modal client: %s", exc)

    return clients


PROFILE_OK = "ok"
PROFILE_UNKNOWN = "unknown"
PROFILE_CREDENTIAL_LESS = "credential-less"
PROFILE_ERROR = "error"


class ProfileStatus(NamedTuple):
    """An explicit outcome for one named profile; ``error`` explains every outcome except ``ok``."""

    outcome: str
    error: str | None


def get_profile_status(
    profile_name: str,
    config_path: Path | str | None = None,
    use_cache: bool = True,
) -> ProfileStatus:
    """Reports whether a named profile can be used with its own credentials, never falling back to the environment.

    get_client_for_profile keeps its environment fallback for launch and billing callers. Callers that must not
    act through the environment client read this status instead of silently receiving it.
    """
    creds = load_profiles_config(config_path).get(profile_name)
    if creds is None:
        return ProfileStatus(PROFILE_UNKNOWN, f"profile '{profile_name}' is not configured")
    if not (creds.get("token_id") and creds.get("token_secret")):
        return ProfileStatus(PROFILE_CREDENTIAL_LESS, f"profile '{profile_name}' has no token credentials")
    try:
        get_client_for_profile(profile_name, config_path=config_path, use_cache=use_cache)
    except Exception as exc:
        return ProfileStatus(PROFILE_ERROR, str(exc))
    return ProfileStatus(PROFILE_OK, None)


def clear_client_cache() -> None:
    """Clears cached modal.Client instances."""
    _CLIENT_CACHE.clear()
