"""Resolve the legacy stored T3 Connect ``default`` profile label against configured Modal Profiles."""

from __future__ import annotations

from typing import Any

from sandbox.profiles import ProfileConfigError, get_active_profile_name, load_profiles_config

LEGACY_DEFAULT = "default"


def resolve_link_profile(
    profile: str | None,
    configured: dict[str, Any] | None = None,
) -> str | None:
    """Maps a legacy ``default`` link profile to the active configured Modal Profile when profiles exist.

    A link stored as ``default`` was created while no Modal Profile was configured (ADR 0045 amendment
    2026-12-27). Once profiles are configured it follows the active configured profile, or the first
    configured one when the active name is not configured. A configured profile literally named
    ``default`` is a normal named profile and stays unchanged. With no configured profile the label
    stays ``default``, which still resolves to the environment client.
    """
    if profile != LEGACY_DEFAULT:
        return profile
    if configured is None:
        try:
            configured = load_profiles_config()
        except ProfileConfigError:
            return profile
    if not configured or LEGACY_DEFAULT in configured:
        return profile
    try:
        active = get_active_profile_name()
    except ProfileConfigError:
        active = None
    return active if active in configured else next(iter(configured))
