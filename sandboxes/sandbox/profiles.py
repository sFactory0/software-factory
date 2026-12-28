"""Modal multi-profile configuration and client management.

Discovers configured workspace profiles and supplies authenticated modal.Client instances scoped to them.

On a Factory Host or Local Factory the profiles are the Modal Profiles of the Host Configuration store
(MODAL_TOKENS is imported into it once). Local CLI launches read MODAL_TOKENS in the environment or ~/.modal.toml.
"""

from __future__ import annotations

import hashlib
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
# The digest of the token pair each named entry in _CLIENT_CACHE was built from, never the secret itself. Compared with
# the pair the source holds now (see _cached_pair_is_current).
_CLIENT_PAIR_DIGESTS: dict[str | tuple[str, str], str] = {}


def get_config_path(override_path: Path | str | None = None) -> Path:
    """Returns the effective modal toml configuration file path."""
    if override_path is not None:
        return Path(override_path).expanduser().resolve()
    env_path = os.environ.get("MODAL_CONFIG_PATH")
    if env_path:
        return Path(env_path).expanduser().resolve()
    return DEFAULT_CONFIG_PATH.expanduser().resolve()


class ProfileConfigError(Exception):
    """A profile cannot be used: a configured source cannot be read or parsed, or a named profile is unknown or has no
    token credentials. The message names the source or profile and its error's type and position; it never carries
    file contents, token values or key material."""


def _failure_text(exc: Exception) -> str:
    """The error's type and where it failed. The parser's own message is left out: tomllib can echo file text."""
    name = type(exc).__name__
    if isinstance(exc, json.JSONDecodeError):
        return f"{name} at line {exc.lineno}, column {exc.colno}"
    if isinstance(exc, tomllib.TOMLDecodeError):
        where = re.search(r"\(at (line \d+, column \d+|end of document)\)$", str(exc))
        return f"{name} at {where.group(1)}" if where else name
    if isinstance(exc, UnicodeDecodeError):
        return f"{name} at byte {exc.start}"
    if isinstance(exc, OSError) and exc.strerror:
        return f"{name}: {exc.strerror}"
    return name


def parse_modal_tokens_data(raw: str | Any) -> dict[str, dict[str, Any]]:
    """Parses a JSON string or list structure into profile configurations. Unusable JSON logs and yields {}."""
    try:
        return _profiles_from_tokens(raw)
    except ProfileConfigError as exc:
        logger.warning("%s", exc)
        return {}


def _profiles_from_tokens(raw: str | Any) -> dict[str, dict[str, Any]]:
    """The profiles in a MODAL_TOKENS value. Raises ProfileConfigError for malformed JSON or a non-container value."""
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
            raise ProfileConfigError(f"MODAL_TOKENS could not be parsed as JSON ({_failure_text(exc)})") from None
    elif isinstance(raw, list):
        data = raw
    elif isinstance(raw, dict):
        data = [raw]
    else:
        return {}

    if isinstance(data, dict):
        data = [data]

    if not isinstance(data, list):
        raise ProfileConfigError("MODAL_TOKENS must be a JSON object or array")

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


def _read_toml_profiles(path: Path) -> dict[str, dict[str, Any]]:
    """Profiles in a modal configuration file: each table that has a token_id. Raises on a read or parse failure."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return {key: dict(val) for key, val in data.items() if isinstance(val, dict) and "token_id" in val}


def _load_profiles_strictly(
    config_path: Path | str | None, *, log_problems: bool = False
) -> dict[str, dict[str, Any]]:
    """The sources and order of load_profiles_config, with its failures kept. A configured source that cannot be read or
    parsed is reported only when no source supplies a profile. An absent source supplies none and is not an error.

    With ``log_problems`` a sanitized warning names each broken source; the parser's own message is never logged."""
    problems: list[str] = []
    if config_path is None:
        stored = _stored_profiles()
        if stored is not None:
            return stored
        try:
            env_profiles = _profiles_from_tokens(os.environ.get("MODAL_TOKENS", ""))
        except ProfileConfigError as exc:
            problems.append(str(exc))
        else:
            if env_profiles:
                return env_profiles

    path = get_config_path(config_path)
    explicit = config_path is not None or bool(os.environ.get("MODAL_CONFIG_PATH"))
    try:
        path.stat()
    except FileNotFoundError:
        present = False
    except OSError as exc:
        present = False
        if explicit:
            problems.append(f"modal config {path} could not be read or parsed ({_failure_text(exc)})")
        # An unreadable default probe path (such as /root on a non-root sandbox) counts as absent (#674).
    else:
        present = path.is_file() or path.is_dir()
    if present:
        try:
            profiles = _read_toml_profiles(path)
        except FileNotFoundError:
            profiles = {}
        except (OSError, ValueError) as exc:
            problems.append(f"modal config {path} could not be read or parsed ({_failure_text(exc)})")
            profiles = {}
    else:
        profiles = {}
    if profiles:
        if log_problems:
            for problem in problems:
                logger.warning("%s", problem)
        return profiles
    if problems:
        message = "; ".join(problems)
        if log_problems:
            logger.warning("%s", message)
        raise ProfileConfigError(message)
    return {}


def load_profiles_config(config_path: Path | str | None = None, *, strict: bool = False) -> dict[str, dict[str, Any]]:
    """Loads profiles from the host store, else from MODAL_TOKENS env or the modal configuration file.

    A configured source that cannot be read or parsed raises ProfileConfigError when no source supplies a profile. The
    message and any warning name the source, error type and position, never parser text or token values. An absent
    configuration is {}. ``strict`` is accepted for existing callers; both paths report a broken configuration."""
    return _load_profiles_strictly(config_path, log_problems=not strict)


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


def _pair_digest(token_id: str, token_secret: str) -> str:
    """SHA-256 of a token pair. A change to either half changes the digest; the secret itself is not kept."""
    return hashlib.sha256(json.dumps([str(token_id), str(token_secret)]).encode("utf-8")).hexdigest()


def _cached_pair_is_current(cache_key: str | tuple[str, str], name: str, config_path: Path | str | None) -> bool:
    """Whether the source still holds the token pair that the named cache entry was built from.

    The strict loader runs on every cached named call, so a removed profile, a rotated secret or a credential-less entry
    is seen without an mtime check or a change hook. An unreadable or malformed source raises ProfileConfigError; it
    never serves the cached client or the environment client.
    """
    creds = load_profiles_config(config_path, strict=True).get(name) or {}
    token_id, token_secret = creds.get("token_id"), creds.get("token_secret")
    if not (token_id and token_secret):
        return False
    return _CLIENT_PAIR_DIGESTS.get(cache_key) == _pair_digest(token_id, token_secret)


def get_client_for_profile(
    profile_name: str | None = None,
    config_path: Path | str | None = None,
    use_cache: bool = True,
) -> modal.Client:
    """Builds or retrieves a cached modal.Client for the given profile name.

    A named profile is used only with its own credentials: an unknown or credential-less name raises
    ProfileConfigError and never falls back to the environment client. With no name, the active profile is the default
    target. Once any profile is configured, an unknown or credential-less active profile raises the same error
    (ADR 0045 amendment 2026-12-28). Only when no profile is configured is the environment client the target. The label
    "default" with no configured profile is the same unnamed target: T3 Connect stores that label on such a host
    (ADR 0045 line 57, the default-profile label).

    A cached named client is served only while the source still holds the token pair it was built from. A removed,
    credential-less or rotated profile is dropped and rebuilt through the build path below (see _cached_pair_is_current).
    """
    from sandbox.host_config import on_factory_host

    named = profile_name if profile_name and profile_name != "all" else None
    if named == "default" and not load_profiles_config(config_path):
        named = None
    active_profile = get_active_profile_name(config_path)
    target_profile = named or active_profile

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
        if not target_profile or _cached_pair_is_current(cache_key, target_profile, config_path):
            return _CLIENT_CACHE[cache_key]
        # The source no longer holds the pair this client was built from: drop it and rebuild. A removed or
        # credential-less profile raises below.
        _CLIENT_CACHE.pop(cache_key, None)
        _CLIENT_PAIR_DIGESTS.pop(cache_key, None)

    profiles = load_profiles_config(config_path)

    if target_profile and target_profile in profiles:
        creds = profiles[target_profile]
        token_id = creds.get("token_id")
        token_secret = creds.get("token_secret")
        if token_id and token_secret:
            client = modal.Client.from_credentials(token_id, token_secret)
            if use_cache:
                _CLIENT_CACHE[cache_key] = client
                _CLIENT_PAIR_DIGESTS[cache_key] = _pair_digest(token_id, token_secret)
            return client

    if named is not None or profiles:
        # A named profile, or the active profile once any profile is configured, is used only with its own credentials.
        reason = "has no token credentials" if target_profile in profiles else "is not configured"
        raise ProfileConfigError(f"profile '{target_profile}' {reason}")

    # No profile is configured, so the environment client is the one target. Only the `__default__` target is cached.
    client = modal.Client.from_env()
    if use_cache and not target_profile:
        _CLIENT_CACHE[cache_key] = client
    return client


def get_all_clients(
    config_path: Path | str | None = None,
    use_cache: bool = True,
) -> dict[str, modal.Client]:
    """Returns authenticated modal.Client instances for the configured profiles whose clients can be built.

    With no configured profile, the environment client is the one target and is returned as "default" (ADR 0045,
    Ambient Cloud Fallback). With configured profiles, a profile whose client cannot be built is logged and omitted,
    and the environment client is never returned: each failed profile is named by get_profile_status."""
    profiles = load_profiles_config(config_path)
    clients: dict[str, modal.Client] = {}

    for name in profiles:
        try:
            clients[name] = get_client_for_profile(name, config_path=config_path, use_cache=use_cache)
        except Exception as exc:
            logger.warning("Could not initialize client for profile %s: %s", name, exc)

    if not profiles:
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
    """Reports whether a named profile can be used with its own credentials, and why when it cannot.

    get_client_for_profile raises for the same cases, so every outcome other than ok carries the error text.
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


def has_own_client(profile_name: str) -> bool:
    """Whether the named profile's own credentials build its client, never the environment client's fallback.

    An unreadable configuration counts as no: the caller then records no profile rather than one it cannot verify.
    """
    try:
        return get_profile_status(profile_name).outcome == PROFILE_OK
    except Exception:
        return False


def clear_client_cache() -> None:
    """Clears cached modal.Client instances."""
    _CLIENT_CACHE.clear()
    _CLIENT_PAIR_DIGESTS.clear()
