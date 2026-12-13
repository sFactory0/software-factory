"""Render the authenticated host API route installed inside the wildcard Caddy site."""

from __future__ import annotations

from ._origin import host_api_domain, validate_host_api_origin

HOST_API_APP_SLUG = "factory-host-api"
DEPLOYMENT_API_PREFIX = "/deployment-api"


def render_host_api_route(
    origin: str,
    *,
    factory_upstream: str = "factory-backend:8000",
    deployment_upstream: str = "deployment-backend-api:8000",
) -> str:
    """Render ``conf/apps/factory-host-api.caddy``.

    The route is host-matched so it is imported by the wildcard site and reuses
    that site's Cloudflare DNS-01 certificate. The Deployment Backend is reached
    through ``/deployment-api`` so one browser-facing origin serves both dashboards.
    """
    host = host_api_domain(validate_host_api_origin(origin))
    matcher = "factory_host_api"
    return (
        "# Managed by modal-sandbox infra dashboard (authenticated host API).\n"
        f"@{matcher} host {host}\n"
        f"@{matcher}_deploy {{\n"
        f"\thost {host}\n"
        f"\tpath {DEPLOYMENT_API_PREFIX}/*\n"
        "}\n"
        f"@{matcher}_factory {{\n"
        f"\thost {host}\n"
        f"\tpath /api/* /launch* /snapshot* /health\n"
        "}\n"
        f"handle @{matcher}_deploy {{\n"
        f"\turi strip_prefix {DEPLOYMENT_API_PREFIX}\n"
        f"\treverse_proxy {deployment_upstream.strip()}\n"
        "}\n"
        f"handle @{matcher}_factory {{\n"
        f"\treverse_proxy {factory_upstream.strip()} {{\n"
        "\t\tflush_interval -1\n"
        "\t}\n"
        "}\n"
        f"handle @{matcher} {{\n"
        '\trespond "Not Found" 404\n'
        "}\n"
    )
