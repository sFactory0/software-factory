"""The authenticated host API origin used by Vercel-hosted dashboards.

The dashboards no longer call the Factory Backend over a private Docker origin when
they are served from Vercel. They call ``api.<App Base Domain>`` instead. That origin
is public, so only bounded control responses belong there; bulk bytes use the same
origin with a short-lived, path-scoped grant (see ``_grants``).
"""

from ._caddy import HOST_API_APP_SLUG, PREVIEW_API_LABEL, render_host_api_route, render_preview_api_route
from ._grants import (
    DEFAULT_GRANT_TTL_SECONDS,
    MAX_GRANT_TTL_SECONDS,
    HostGrantError,
    grant_secret,
    mint_grant,
    verify_grant,
)
from ._origin import (
    DEFAULT_HOST_API_LABEL,
    resolve_host_api_origin,
    resolve_host_api_public_url,
    validate_host_api_origin,
)
from ._routes import create_router

__all__ = [
    "DEFAULT_GRANT_TTL_SECONDS",
    "DEFAULT_HOST_API_LABEL",
    "HOST_API_APP_SLUG",
    "MAX_GRANT_TTL_SECONDS",
    "PREVIEW_API_LABEL",
    "HostGrantError",
    "create_router",
    "grant_secret",
    "mint_grant",
    "render_host_api_route",
    "render_preview_api_route",
    "resolve_host_api_origin",
    "resolve_host_api_public_url",
    "validate_host_api_origin",
    "verify_grant",
]
