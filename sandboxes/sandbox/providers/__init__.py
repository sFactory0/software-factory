"""The Provider Registry: the facts about each Factory Provider, declared once (ADR 0149)."""

from ._registry import (
    PROVIDERS, QUOTA_KINDS, Automation, Provider, get, host_signin_files, ids, sharing_of, titles, with_automation,
    with_quota, with_sharing,
)
from ._routes import router


def sign_in_blob_names(provider_id: str) -> tuple[str, ...]:
    """The blob names a Sign-in's credentials are keyed by in the unified Sign-in store."""
    return get(provider_id).sign_in_files


__all__ = [
    "Automation", "PROVIDERS", "Provider", "QUOTA_KINDS", "get", "host_signin_files", "ids", "router", "sharing_of",
    "sign_in_blob_names", "titles", "with_automation", "with_quota", "with_sharing",
]
