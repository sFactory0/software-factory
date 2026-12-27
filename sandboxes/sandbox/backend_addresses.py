"""Where the Factory Backends and the Deployment Backend are reached (issue #880, S1).

Each default is the Docker DNS name the Factory Host uses today, declared once here. Configuration overrides it, so a
host service (S2) can be reached by the same callers without a code change. With no configuration every function
returns its default, unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping
import os

DEFAULT_FACTORY_BACKEND_CONTAINER = "factory-backend"
DEFAULT_STAGING_BACKEND_CONTAINER = "factory-staging-backend"
DEFAULT_FACTORY_BACKEND_UPSTREAM = "factory-backend:8000"
DEFAULT_STAGING_BACKEND_UPSTREAM = "factory-staging-backend:8000"
DEFAULT_DEPLOYMENT_BACKEND_URL = "http://deployment-backend-api:8000"
DEFAULT_DEPLOYMENT_BACKEND_UPSTREAM = "deployment-backend-api:8000"

# Configuration names. SANDBOX_DASHBOARD_UPSTREAM and DEPLOYMENT_BACKEND_URL predate this module.
FACTORY_BACKEND_UPSTREAM_VAR = "SANDBOX_DASHBOARD_UPSTREAM"
STAGING_BACKEND_UPSTREAM_VAR = "FACTORY_STAGING_BACKEND_UPSTREAM"
DEPLOYMENT_BACKEND_URL_VAR = "DEPLOYMENT_BACKEND_URL"


def _configured(name: str, default: str, values: Mapping[str, str] | None) -> str:
    """The process environment wins over the given values (a Bootstrap Configuration or a worker snapshot).

    A blank value counts as unset at each layer, so a blank environment variable defers to the values and a blank
    everywhere yields the default.
    """
    for source in (os.environ.get(name), (values or {}).get(name)):
        raw = (source or "").strip().rstrip("/")
        if raw:
            return raw
    return default


def _origin(upstream: str) -> str:
    """Matches normalize_dashboard_upstream: a bare host:port is HTTP, any other bare host is HTTPS."""
    if "://" in upstream:
        return upstream.rstrip("/")
    return ("http://" if ":" in upstream else "https://") + upstream


def factory_backend_upstream(values: Mapping[str, str] | None = None) -> str:
    """The production Factory Backend as the Caddy routes reach it: host:port or an origin."""
    return _configured(FACTORY_BACKEND_UPSTREAM_VAR, DEFAULT_FACTORY_BACKEND_UPSTREAM, values)


def factory_backend_origin(values: Mapping[str, str] | None = None) -> str:
    """The same production Factory Backend as the origin the Dashboard BFF calls."""
    return _origin(factory_backend_upstream(values))


def staging_backend_upstream(values: Mapping[str, str] | None = None) -> str:
    """The Preview (staging) Factory Backend as the Caddy routes reach it: host:port or an origin."""
    return _configured(STAGING_BACKEND_UPSTREAM_VAR, DEFAULT_STAGING_BACKEND_UPSTREAM, values)


def staging_backend_origin(values: Mapping[str, str] | None = None) -> str:
    """The same Preview Factory Backend as the origin its Dashboard BFF and Caddy route use."""
    return _origin(staging_backend_upstream(values))


def deployment_backend_origin() -> str:
    """The private Deployment Backend origin that the Factory Backend forwards to and probes.

    A blank DEPLOYMENT_BACKEND_URL is unset, as host_config's sync_deployment treats it, so the probe never requests a
    relative path.
    """
    return _configured(DEPLOYMENT_BACKEND_URL_VAR, DEFAULT_DEPLOYMENT_BACKEND_URL, None)
