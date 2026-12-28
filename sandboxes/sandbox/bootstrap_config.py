"""Deployment configuration boundary: runtime Connections never enter deployment values."""

from collections.abc import Mapping

from sandbox import host_ssh

DEPLOYMENT_KEYS = frozenset({
    "WEB_UI_USERNAME",
    "WEB_UI_PASSWORD",
    "STAGING_WEB_UI_USERNAME",
    "STAGING_WEB_UI_PASSWORD",
    "APPS_BASE_DOMAIN",
    "GH_TOKEN",
    "GH_ORG_NAME",
    "GHCR_TOKEN",
    "GHCR_USERNAME",
    "GHCR_OWNER",
    "GHCR_REPO",
    "DOCKERHUB_OWNER",
    "CLOUDFLARE_DNS_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_PAGES_PROJECT",
    "CLOUDFLARE_PAGES_BRANCH",
    "CADDY_STORE_PROFILE",
    "SANDBOX_DASHBOARD_UPSTREAM",
    "FACTORY_STAGING_BACKEND_UPSTREAM",
    "FACTORY_HOST_KNOWN_HOSTS",
    "FACTORY_DASHBOARD_VERCEL_PROJECT_ID",
    "FACTORY_DOCS_VERCEL_PROJECT_ID",
    "FACTORY_DEPLOYMENT_CHANNEL",
    "FACTORY_RELEASE_MANIFEST_URL",
    "FACTORY_RELEASE_CACHE_DIR",
    "FACTORY_HOST_SERVICE_ROOT",
    "FACTORY_HOST_SERVICE_BIND_ADDRESS",
    "FACTORY_HOST_SERVICE_LIVE_PORT",
    "FACTORY_HOST_SERVICE_STAGING_PORT",
    "SECRETS_STORE_ENABLED",
    "SECRETS_STORE_URL",
    "SECRETS_STORE_TOKEN",
}) | frozenset(host_ssh.DEPLOYMENT_NAMES)

def deployment_values(values: Mapping[str, str]) -> dict[str, str]:
    normalized = host_ssh.canonicalize(values)
    return {key: value for key, value in normalized.items() if key in DEPLOYMENT_KEYS}
