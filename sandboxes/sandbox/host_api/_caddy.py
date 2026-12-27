"""Render the authenticated host API route installed inside the wildcard Caddy site."""

from __future__ import annotations

from sandbox.backend_addresses import (
    DEFAULT_DEPLOYMENT_BACKEND_UPSTREAM,
    factory_backend_upstream,
    staging_backend_upstream,
)
from sandbox.caddy_wildcard import normalize_base_domain, normalize_dashboard_upstream

from ._origin import host_api_domain, validate_host_api_origin

HOST_API_APP_SLUG = "factory-host-api"
DEPLOYMENT_API_PREFIX = "/deployment-api"
PREVIEW_API_LABEL = "preview-api"


def _host_header_line(upstream: str) -> str:
    """An https upstream keeps its own Host header, as the wildcard and split routes do (caddy_wildcard/_rendering.py)."""
    if upstream.strip().lower().startswith("https://"):
        return "\t\theader_up Host {upstream_hostport}\n"
    return ""


def render_host_api_route(
    origin: str,
    *,
    factory_upstream: str | None = None,
    deployment_upstream: str = DEFAULT_DEPLOYMENT_BACKEND_UPSTREAM,
    secrets_store_upstream: str | None = None,
    base_domain: str | None = None,
) -> str:
    """Render ``conf/apps/factory-host-api.caddy``.

    The route is host-matched so it is imported by the wildcard site and reuses
    that site's Cloudflare DNS-01 certificate. The Deployment Backend is reached
    through ``/deployment-api`` so one browser-facing origin serves both dashboards.
    When ``secrets_store_upstream`` is set (ADR 0241), ``/secrets-api`` reaches the Secrets Store API
    with the prefix stripped; the route is omitted otherwise, so the rendered file is unchanged.

    The factory upstream goes through the apex route's normalizer, with the same base domain check, so a bare hostname
    renders as https in both routes (issue #880, S1).
    """
    host = host_api_domain(validate_host_api_origin(origin))
    factory_upstream = normalize_dashboard_upstream(
        factory_upstream or factory_backend_upstream(), base_domain=base_domain,
    )
    matcher = "factory_host_api"
    secrets_block = ""
    if secrets_store_upstream and secrets_store_upstream.strip():
        secrets_block = (
            f"@{matcher}_secrets {{\n"
            f"\thost {host}\n"
            "\tpath /secrets-api/*\n"
            "}\n"
            f"handle @{matcher}_secrets {{\n"
            "\turi strip_prefix /secrets-api\n"
            f"\treverse_proxy {secrets_store_upstream.strip()}\n"
            "}\n"
        )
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
        f"{_host_header_line(factory_upstream)}"
        "\t\tflush_interval -1\n"
        "\t}\n"
        "}\n"
        + secrets_block
        + f"handle @{matcher} {{\n"
        '\trespond "Not Found" 404\n'
        "}\n"
    )


def render_preview_api_route(base_domain: str, *, upstream: str | None = None) -> str:
    """Render the Preview backend's API host, ``preview-api.<App Base Domain>`` (ADR 0184).

    The Preview dashboard on Vercel calls this origin, and an agent's Agent Session login exchange and validation
    go through it. It serves the same paths as the Production host API and carries no Basic Auth gate: the backend's
    own bearer and session checks guard it. The browser pages stay behind the dashboard's Basic Auth gate.
    """
    host = f"{PREVIEW_API_LABEL}.{normalize_base_domain(base_domain)}"
    upstream = normalize_dashboard_upstream(upstream or staging_backend_upstream())
    matcher = "factory_preview_api"
    return (
        f"@{matcher}_factory {{\n"
        f"\thost {host}\n"
        "\tpath /api/* /launch* /snapshot* /health\n"
        "}\n"
        f"handle @{matcher}_factory {{\n"
        f"\treverse_proxy {upstream.strip()} {{\n"
        f"{_host_header_line(upstream)}"
        "\t\tflush_interval -1\n"
        "\t}\n"
        "}\n"
        f"@{matcher} host {host}\n"
        f"handle @{matcher} {{\n"
        '\trespond "Not Found" 404\n'
        "}\n"
    )
