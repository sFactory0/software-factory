"""Profile-scoped Modal Sandbox listing: the active profile, every configured profile, or one named profile.

A profile whose client or Sandbox listing fails, or whose App lookup fails with anything other than NotFound, is
recorded in the caller's `lookup_failures` when the caller asks, so a failed profile is never read as an empty one. A
NotFound App lookup is an empty profile, as in costs.py. `profile_listing_status` reports each profile's outcome.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
from typing import Any

import modal

from sandbox._sandbox_listing import list_raw_sandboxes
from sandbox._sandbox_metadata import (
    _METADATA_CACHE_LOCK,
    _SANDBOX_METADATA_CACHE,
    resolve_app_name,
    resolve_instance_name,
    resolve_sandbox_connection_info,
)
from sandbox.profiles import (
    get_active_profile_name,
    get_all_clients,
    get_client_for_profile,
    get_profile_status,
    load_profiles_config,
)

logger = logging.getLogger(__name__)


def _inspect_sandbox(
    sb: modal.Sandbox,
    profile_name: str,
    target_app: str | None,
    all_apps: bool,
) -> dict[str, Any]:
    """Inspects one Modal sandbox handle for status, tags, lifespan, and connection info."""
    poll_code = sb.poll()
    is_running = poll_code is None
    tags = sb.get_tags() if hasattr(sb, "get_tags") else {}
    if not isinstance(tags, dict):
        tags = {}
    with _METADATA_CACHE_LOCK:
        cached = dict(_SANDBOX_METADATA_CACHE.get(sb.object_id, {}))
    created_at = (
        cached.get("created_at")
        or (tags.get("created_at") if isinstance(tags, dict) else None)
        or getattr(sb, "created_at", None)
        or getattr(sb, "_created_at", None)
    )
    if isinstance(created_at, (int, float)):
        from datetime import datetime, timezone
        created_at = datetime.fromtimestamp(created_at, timezone.utc).isoformat()

    raw_timeout = (
        cached.get("timeout_secs")
        or (tags.get("timeout_secs") if isinstance(tags, dict) else None)
        or getattr(sb, "timeout_secs", None)
        or getattr(sb, "_timeout_secs", None)
    )
    try:
        timeout_secs = int(raw_timeout) if raw_timeout is not None else None
    except (ValueError, TypeError):
        timeout_secs = None

    if is_running:
        name = resolve_instance_name(sb, tags=tags)
        ssh_command, t3_pair_url = resolve_sandbox_connection_info(sb)
        with _METADATA_CACHE_LOCK:
            cached_meta = _SANDBOX_METADATA_CACHE.get(sb.object_id, {})
            ssh_config = cached_meta.get("ssh_config")
            if not ssh_config and cached_meta.get("ssh_host") and cached_meta.get("ssh_port"):
                from sandbox.formatting import generate_ssh_config_snippet
                ssh_config = generate_ssh_config_snippet(
                    instance_name=name or sb.object_id,
                    ssh_host=cached_meta["ssh_host"],
                    ssh_port=cached_meta["ssh_port"],
                )
                cached_meta["ssh_config"] = ssh_config
    else:
        name = resolve_instance_name(sb, allow_exec=False, tags=tags)
        ssh_command = None
        ssh_config = None
        t3_pair_url = None
        with _METADATA_CACHE_LOCK:
            _SANDBOX_METADATA_CACHE.pop(sb.object_id, None)

    app_id_fallback = getattr(sb, "app_id", getattr(sb, "_app_id", None))
    app_label = target_app
    if all_apps or not app_label:
        resolved = resolve_app_name(sb, fallback=app_id_fallback, allow_exec=is_running, tags=tags)
        app_label = resolved or target_app
    return {
        "id": sb.object_id,
        "name": name,
        "running": is_running,
        "exit_code": poll_code,
        "app_name": app_label,
        "profile": profile_name,
        "ssh_command": ssh_command,
        "ssh_config": ssh_config,
        "t3_pair_url": t3_pair_url,
        "created_at": created_at,
        "timeout_secs": timeout_secs,
        "software_factory_commit": tags.get("software_factory_commit") if isinstance(tags, dict) else None,
    }


def _record_failure(lookup_failures: list[dict[str, str]] | None, profile: str, step: str, error: str) -> None:
    """Names a failed listing step (App lookup, client creation, Sandbox.list) for the caller, when it asked."""
    if lookup_failures is not None:
        lookup_failures.append({"profile": profile, "step": step, "error": error})


def _record_profile_list_failure(lookup_failures: list[dict[str, str]], exc: Exception) -> None:
    """Names an unreadable profile list under the `all` profile, once: a failure already recorded stands, so the joined
    error never repeats the same message."""
    if any(failure["profile"] == "all" and failure["step"] == "profile list" for failure in lookup_failures):
        return
    _record_failure(lookup_failures, "all", "profile list", str(exc))


def _no_configured_profile() -> bool:
    """Whether no Modal Profile is configured. An unreadable profile list is already named under `all`, so it is False."""
    try:
        return not load_profiles_config()
    except Exception:
        return False


def _query_profile_sandboxes(
    client: modal.Client,
    profile_name: str,
    app_name: str | None,
    all_apps: bool,
    lookup_failures: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Queries sandboxes for a single profile client."""
    target_app = app_name
    if not all_apps and target_app is None:
        target_app = "software-factory"

    app_id = None
    if target_app and not all_apps:
        try:
            app = modal.App.lookup(target_app, client=client)
            app_id = app.app_id
        except modal.exception.NotFoundError as exc:
            # A profile without this App holds no Sandboxes in this scope: it was read, and it is empty.
            logger.debug("App '%s' not found for profile '%s': %s", target_app, profile_name, exc)
            return []
        except Exception as exc:
            logger.debug("App '%s' not found for profile '%s': %s", target_app, profile_name, exc)
            _record_failure(lookup_failures, profile_name, f"App '{target_app}' lookup", str(exc))
            return []

    try:
        raw_sandboxes = list_raw_sandboxes(client, app_id)
    except Exception as exc:
        logger.warning(
            "Failed listing sandboxes under profile '%s': %s", profile_name, exc
        )
        _record_failure(lookup_failures, profile_name, "sandbox listing", str(exc))
        return []

    if len(raw_sandboxes) <= 1:
        return [_inspect_sandbox(sb, profile_name, target_app, all_apps) for sb in raw_sandboxes]

    workers = min(6, len(raw_sandboxes))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        return list(
            executor.map(
                lambda sb: _inspect_sandbox(sb, profile_name, target_app, all_apps),
                raw_sandboxes,
            )
        )


def get_sandboxes(
    app_name: str | None = "software-factory",
    all_apps: bool = False,
    profile: str | None = None,
    lookup_failures: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Fetches and inspects active Modal sandboxes scoped or aggregated across profiles.

    An unreadable profile list is named in `lookup_failures` when given, and raises otherwise.
    """
    if profile == "all":
        try:
            all_clients = get_all_clients()
        except Exception as exc:
            if lookup_failures is None:
                raise
            _record_profile_list_failure(lookup_failures, exc)
            return []
        if lookup_failures is not None:
            # get_all_clients omits a profile whose client cannot be built; name each omitted profile here.
            try:
                configured = load_profiles_config()
            except Exception as exc:
                _record_profile_list_failure(lookup_failures, exc)
                configured = {}
            for name in configured:
                if name not in all_clients:
                    try:
                        error = get_profile_status(name).error or "client could not be built"
                    except Exception as exc:
                        # A failed re-read is the list's failure; this profile's client is still not built.
                        _record_profile_list_failure(lookup_failures, exc)
                        error = "client could not be built"
                    _record_failure(lookup_failures, name, "client creation", error)
        if not all_clients:
            # With configured profiles, each failed profile is named above and no environment "default" row stands in
            # (#827 Q3). With no configured profile, the environment client is the target: name its failure.
            if lookup_failures is not None and _no_configured_profile():
                _, error = _client_or_error(None)
                _record_failure(
                    lookup_failures, "default", "client creation", error or "no Modal client could be built"
                )
            return []

        def _query_one(item: tuple[str, modal.Client]) -> list[dict[str, Any]]:
            prof_name, client = item
            try:
                return _query_profile_sandboxes(client, prof_name, app_name, all_apps, lookup_failures)
            except Exception as exc:
                logger.warning("Error aggregating sandboxes for profile '%s': %s", prof_name, exc)
                _record_failure(lookup_failures, prof_name, "sandbox query", str(exc))
                return []

        items = list(all_clients.items())
        if len(items) == 1:
            return _query_one(items[0])
        aggregated: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=min(4, len(items))) as executor:
            for chunk in executor.map(_query_one, items):
                aggregated.extend(chunk)
        return aggregated

    try:
        target_profile = profile or get_active_profile_name()
    except Exception as exc:
        if lookup_failures is None:
            raise
        _record_failure(lookup_failures, "default", "active profile lookup", str(exc))
        return []
    profile_label = target_profile or "default"
    try:
        # The caller's name, not the resolved active one: a named profile must be usable with its own credentials.
        client = get_client_for_profile(profile)
    except Exception as exc:
        logger.error("Failed to create client for profile '%s': %s", profile_label, exc)
        _record_failure(lookup_failures, profile_label, "client creation", str(exc))
        return []
    try:
        return _query_profile_sandboxes(client, profile_label, app_name, all_apps, lookup_failures)
    except Exception as exc:
        logger.error("Failed to query sandboxes for profile '%s': %s", profile_label, exc)
        _record_failure(lookup_failures, profile_label, "sandbox query", str(exc))
        return []


def profile_scope(profile: str | None) -> tuple[str, list[str] | None]:
    """The profile a listing with this selection shows, and the configured profiles it leaves out.

    A default listing queries only the active profile; `all` queries every configured profile and leaves none out.
    The active name resolves before the profile list is read, so a list that then fails still names the profile the
    listing queried; `default` is named only when no active name resolves. The leftover list is None when the profile
    list cannot be read, so the caller never reports that no others exist.
    """
    if profile == "all":
        return "all", []
    try:
        active = profile or get_active_profile_name() or "default"
    except Exception as exc:
        logger.warning("Active profile could not be resolved for the listing scope: %s", exc)
        return "default", None
    try:
        return active, [name for name in load_profiles_config() if name != active]
    except Exception as exc:
        logger.warning("Profile list could not be read for the listing scope: %s", exc)
        return active, None


def profile_listing_status(
    sandboxes: list[dict[str, Any]],
    lookup_failures: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """Reports each profile the all-profiles listing asked: `ok`, or `error` with every failed step's message.

    Names come from the configured profiles and from any profile that appears in the rows or the failures. A failed
    profile contributes no rows, so its `error` status with zero `rows` tells a failure apart from an empty profile.
    If the profile list cannot be read, that failure is recorded under the `all` profile and configured profiles without
    rows are not named: the list that would name them is unreadable.
    """
    try:
        configured = list(load_profiles_config())
    except Exception as exc:
        # An unreadable profile list is recorded once under `all`; never drop to an empty success.
        logger.warning("Profile list could not be read for profile statuses: %s", exc)
        _record_profile_list_failure(lookup_failures, exc)
        configured = {}
    names = dict.fromkeys([
        *configured,
        *(failure["profile"] for failure in lookup_failures),
        *(row["profile"] for row in sandboxes if row.get("profile")),
    ])
    statuses: list[dict[str, Any]] = []
    for name in names:
        errors = [failure["error"] for failure in lookup_failures if failure["profile"] == name]
        statuses.append({
            "profile": name,
            "status": "error" if errors else "ok",
            "error": "; ".join(errors) if errors else None,
            "rows": sum(1 for row in sandboxes if row.get("profile") == name),
        })
    return statuses


def _client_or_error(profile: str) -> tuple[modal.Client | None, str | None]:
    try:
        return get_client_for_profile(profile), None
    except Exception as exc:
        return None, str(exc)
