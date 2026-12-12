"""Where a Resource Plane admin token came from, so a rejected token can be explained.

``resolve_db_host_config`` tags the token it returns with an :class:`AdminToken`
(a ``str`` that also carries its :class:`TokenOrigin`). Callers keep passing the
token around as a plain string; ``call_mcp_tool`` reads the origin when the
Resource Plane answers ``401``. The value itself is never part of a message.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os

PRIMARY_SETTING = "RESOURCE_PLANE_ADMIN_TOKEN"
LIVE_VALUE_HINT = (
    "The live value is ADMIN_TOKEN in the Resource Plane .env on the Factory Host "
    "(by default /opt/resource-plane/.env)."
)


@dataclass(frozen=True)
class TokenOrigin:
    """The setting that supplied a token and the place it was read from."""

    setting: str
    source: str  # "environment", "saved-settings" or "argument"


class AdminToken(str):
    """A token string that remembers its origin. Behaves exactly like ``str``."""

    origin: TokenOrigin | None = None

    def __new__(cls, value: str, origin: TokenOrigin | None = None) -> "AdminToken":
        obj = super().__new__(cls, value)
        obj.origin = origin
        return obj


def origin_of(token: str) -> TokenOrigin | None:
    return getattr(token, "origin", None)


def credential_sources(environ: dict[str, str] | None = None) -> dict[str, str]:
    """The non-secret ``FACTORY_CREDENTIAL_SOURCES`` map delivered to a Dashboard-launched sandbox."""
    raw = (os.environ if environ is None else environ).get("FACTORY_CREDENTIAL_SOURCES", "")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(name): str(source) for name, source in data.items() if isinstance(source, str)}


def rejected_token_message(origin: TokenOrigin | None, url: str) -> str:
    """Explains a 401: which setting, where it was read, how to refresh it. No secret value."""
    if origin is None:
        where = (
            f"The token was passed to the call directly, not read from a setting. "
            f"Normally it comes from {PRIMARY_SETTING}."
        )
        setting = PRIMARY_SETTING
    elif origin.source == "saved-settings":
        setting = origin.setting
        where = (
            f"The value was read from the saved Resource Plane admin token "
            f"(Factory Settings > Connections; it is exported as {setting})."
        )
        return _compose(url, setting, where, saved=True)
    elif origin.source == "argument":
        setting = PRIMARY_SETTING
        where = (
            f"The value was passed on the command line (--token), not read from {PRIMARY_SETTING}."
        )
    elif origin.source == "dashboard-launch":
        setting = origin.setting
        where = (
            f"This sandbox started with a copy of the Resource Plane admin token saved under "
            f"Factory Settings > Connections (exported as {setting})."
        )
        return _compose(url, setting, where, saved=True, launch_copy=True)
    else:
        setting = origin.setting
        where = (
            f"The value was read from {setting} in the process environment "
            f"(a factory-root .env only counts if it was loaded into the environment)."
        )
    return _compose(url, setting, where, saved=False)


def _compose(url: str, setting: str, where: str, *, saved: bool, launch_copy: bool = False) -> str:
    fallback = (
        f" ({setting} is a fallback name; {PRIMARY_SETTING} is preferred.)"
        if setting != PRIMARY_SETTING and not saved
        else ""
    )
    if launch_copy:
        refresh = (
            "Refresh it: save the live value again under Resource Plane in Factory Settings > Connections, "
            "then relaunch this sandbox. A running sandbox keeps the copy it started with."
        )
    elif saved:
        refresh = (
            "Refresh it: copy the live value from the Factory Host and save it again under "
            "Resource Plane in Factory Settings > Connections."
        )
    else:
        refresh = (
            f"Refresh it: copy the live value into {setting} (factory-root .env or your environment). "
            f"`modal-sandbox infra deploy` also syncs it into the factory-root .env, but only when "
            f"{PRIMARY_SETTING} is missing or empty there; it keeps an existing value, so a stale "
            f"one must be replaced by hand."
        )
    return (
        f"The Resource Plane rejected the admin token (401 Unauthorized from {url}). "
        f"{where}{fallback} It is stale or wrong. {LIVE_VALUE_HINT} {refresh} "
        f"The token value is not shown."
    )
