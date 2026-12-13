"""Resolve and validate the authenticated host API origin."""

from __future__ import annotations

import os
import urllib.parse

from sandbox.caddy_wildcard import normalize_base_domain, resolve_apps_base_domain

DEFAULT_HOST_API_LABEL = "api"


def _explicit_origin(env: dict[str, str] | None = None) -> str:
    values = env if env is not None else os.environ
    for name in ("FACTORY_HOST_API_ORIGIN", "HOST_API_ORIGIN"):
        raw = (values.get(name) or "").strip()
        if raw:
            return raw
    return ""


def validate_host_api_origin(raw: str) -> str:
    """Return a normalized https origin, refusing paths, credentials, and non-HTTPS schemes."""
    candidate = raw.strip()
    if not candidate:
        raise ValueError("Host API origin must not be empty.")
    if "://" not in candidate:
        candidate = f"https://{candidate}"
    parsed = urllib.parse.urlsplit(candidate)
    if parsed.scheme != "https":
        raise ValueError("Host API origin must use HTTPS.")
    if not parsed.hostname:
        raise ValueError("Host API origin must name a host.")
    if parsed.username or parsed.password:
        raise ValueError("Host API origin must not include credentials.")
    if (parsed.path and parsed.path != "/") or parsed.query or parsed.fragment:
        raise ValueError("Host API origin must not include a path, query, or fragment.")
    return f"https://{parsed.hostname.lower()}" + (f":{parsed.port}" if parsed.port else "")


def resolve_host_api_origin(
    base_domain: str | None = None,
    *,
    dotenv: dict[str, str] | None = None,
    env: dict[str, str] | None = None,
) -> str:
    """Resolve ``FACTORY_HOST_API_ORIGIN``, else derive ``https://api.<App Base Domain>``."""
    explicit = _explicit_origin({**(dotenv or {}), **(env or {})})
    if explicit:
        return validate_host_api_origin(explicit)
    values = dotenv or {}
    base = base_domain or (
        (env or {}).get("APPS_BASE_DOMAIN")
        or values.get("APPS_BASE_DOMAIN")
    )
    resolved = resolve_apps_base_domain(base, dotenv=values)
    return validate_host_api_origin(f"https://{DEFAULT_HOST_API_LABEL}.{resolved}")


def resolve_host_api_public_url(
    base_domain: str | None = None,
    *,
    dotenv: dict[str, str] | None = None,
    env: dict[str, str] | None = None,
) -> str | None:
    """The browser-facing host API origin, or ``None`` when no App Base Domain is configured."""
    values = {**(dotenv or {}), **(env or os.environ)}
    if (values.get("FACTORY_INSTANCE_ROLE") or "").strip().lower() == "staging" and not (
        values.get("FACTORY_HOST_API_ORIGIN") or values.get("HOST_API_ORIGIN") or ""
    ).strip():
        return None
    try:
        return resolve_host_api_origin(base_domain, dotenv=dotenv, env=env)
    except ValueError:
        return None


def host_api_domain(origin: str) -> str:
    return validate_host_api_origin(origin).removeprefix("https://").split(":", 1)[0]


def host_api_is_configured(
    base_domain: str | None = None,
    *,
    dotenv: dict[str, str] | None = None,
) -> bool:
    """Whether the host API origin can be resolved without inventing a domain."""
    try:
        resolve_host_api_origin(base_domain, dotenv=dotenv)
    except ValueError:
        return False
    return True


def normalize_base_domain_or_none(raw: str | None) -> str | None:
    """A best-effort normalized base domain for optional config paths."""
    if not raw or not raw.strip():
        return None
    try:
        return normalize_base_domain(raw)
    except ValueError:
        return None
