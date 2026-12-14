"""Deployment configuration boundary: runtime Connections never enter new worker snapshots."""

from collections.abc import Mapping

DEPLOYMENT_KEYS = frozenset({
    "WEB_UI_USERNAME",
    "WEB_UI_PASSWORD",
    "STAGING_WEB_UI_USERNAME",
    "STAGING_WEB_UI_PASSWORD",
    "APPS_BASE_DOMAIN",
    "RESOURCE_PLANE_SSH_HOST",
    "RESOURCE_PLANE_SSH_USER",
    "RESOURCE_PLANE_SSH_PORT",
    "RESOURCE_PLANE_SSH_KEY",
    "RESOURCE_PLANE_SSH_PRIVATE_KEY",
    "GH_TOKEN",
    "GH_ORG_NAME",
    "GHCR_TOKEN",
    "GHCR_USERNAME",
    "GHCR_OWNER",
    "GHCR_REPO",
    "CLOUDFLARE_DNS_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_PAGES_PROJECT",
    "CLOUDFLARE_PAGES_BRANCH",
    "CADDY_STORE_PROFILE",
    "SANDBOX_DASHBOARD_UPSTREAM",
    "DEPLOYMENT_BACKEND_URL",
    "FACTORY_HOST_KNOWN_HOSTS",
    "DEPLOYMENT_HOST_SSH_HOST", "DEPLOYMENT_HOST_SSH_USER", "DEPLOYMENT_HOST_SSH_PORT", "DEPLOYMENT_HOST_SSH_KEY",
})

def deployment_values(values: Mapping[str, str]) -> dict[str, str]:
    return {key: value for key, value in values.items() if key in DEPLOYMENT_KEYS}
