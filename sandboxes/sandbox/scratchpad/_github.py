"""The GitHub organization and token that Issue Drafts publish with. Raw Notes no longer use GitHub (ADR 0211)."""

from __future__ import annotations

from sandbox.config import resolve_factory_credentials
from sandbox.env_store import resolve_gh_org, resolve_gh_token


def resolve_github_context(
    *,
    org_name: str | None = None,
    gh_token: str | None = None,
) -> tuple[str, str]:
    """Resolves (organization, token) from explicit overrides, the saved GitHub access on a Factory Host, else env or factory .env."""
    creds = resolve_factory_credentials(mutate_environ=False)
    extra = creds.extra_env
    owner = resolve_gh_org(org_name, extra) or ""
    token = resolve_gh_token(gh_token, extra)
    if not owner:
        raise ValueError(
            "The GitHub organization is not configured. Connect a GitHub Organization in Factory Settings > Connections."
        )
    if not token:
        raise ValueError(
            "GitHub is not connected. Connect a GitHub Organization in Factory Settings > Connections."
        )
    return owner, token
