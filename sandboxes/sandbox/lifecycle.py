"""Modal Sandbox Lifecycle and Inspection Services.

Provides functions to discover, inspect, and terminate running sandboxes
across Modal Apps, environments, and multi-tenant workspace profiles.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
from typing import Any, NamedTuple

import modal

from sandbox._sandbox_listing import list_raw_sandboxes
from sandbox._sandbox_metadata import (  # re-exported: callers import these from sandbox.lifecycle
    _METADATA_CACHE_LOCK,
    _SANDBOX_METADATA_CACHE,
    clear_sandbox_metadata_cache,
    record_sandbox_connection_info,
    resolve_app_name,
    resolve_instance_name,
    resolve_sandbox_connection_info,
    update_sandbox_t3_pair_url,
)
from sandbox.profiles import (
    PROFILE_CREDENTIAL_LESS,
    PROFILE_ERROR,
    PROFILE_OK,
    PROFILE_UNKNOWN,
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
        name = resolve_instance_name(sb)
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
        name = resolve_instance_name(sb, allow_exec=False)
        ssh_command = None
        ssh_config = None
        t3_pair_url = None
        with _METADATA_CACHE_LOCK:
            _SANDBOX_METADATA_CACHE.pop(sb.object_id, None)

    app_id_fallback = getattr(sb, "app_id", getattr(sb, "_app_id", None))
    app_label = target_app
    if all_apps or not app_label:
        resolved = resolve_app_name(sb, fallback=app_id_fallback, allow_exec=is_running)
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
            _record_failure(lookup_failures, "all", "profile list", str(exc))
            return []
        if lookup_failures is not None:
            # get_all_clients omits a profile whose client cannot be built; name each omitted profile here.
            try:
                configured = load_profiles_config()
            except Exception as exc:
                _record_failure(lookup_failures, "all", "profile list", str(exc))
                configured = {}
            for name in configured:
                if name not in all_clients:
                    error = get_profile_status(name).error or "client could not be built"
                    _record_failure(lookup_failures, name, "client creation", error)
        if not all_clients:
            if lookup_failures is not None:
                # get_all_clients logs the environment client's failure and returns nothing; ask again to name it.
                _, error = _client_or_error("default")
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
        client = get_client_for_profile(target_profile)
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
    The leftover list is None when the profile list cannot be read, so the caller never reports that no others exist.
    """
    if profile == "all":
        return "all", []
    try:
        active = profile or get_active_profile_name() or "default"
        return active, [name for name in load_profiles_config() if name != active]
    except Exception as exc:
        logger.warning("Profile list could not be read for the listing scope: %s", exc)
        return profile or "default", None


def profile_listing_status(
    sandboxes: list[dict[str, Any]],
    lookup_failures: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """Reports each profile the all-profiles listing asked: `ok`, or `error` with every failed step's message.

    Names come from the configured profiles and from any profile that appears in the rows or the failures. A failed
    profile contributes no rows, so its `error` status with zero `rows` tells a failure apart from an empty profile.
    """
    names = dict.fromkeys([
        *load_profiles_config(),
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


class _Candidate(NamedTuple):
    """One profile a lookup asks: its status, and the client it is asked with (None when none could be built)."""

    profile: str
    status: str
    client: modal.Client | None
    error: str | None


_STATUS_LABELS = {
    PROFILE_OK: "ok",
    PROFILE_UNKNOWN: "not configured, environment client",
    PROFILE_CREDENTIAL_LESS: "no token credentials, environment client",
    PROFILE_ERROR: "client could not be built",
}


def _client_or_error(profile: str) -> tuple[modal.Client | None, str | None]:
    try:
        return get_client_for_profile(profile), None
    except Exception as exc:
        return None, str(exc)


def _lookup_candidates(preferred: str | None) -> list[_Candidate]:
    """Profiles to ask, the preferred one first. The clients are the ones termination has always used."""
    clients = get_all_clients()
    names = [preferred] if preferred else []
    names += [name for name in clients if name != preferred]
    names += [name for name in load_profiles_config() if name not in clients and name != preferred]
    candidates = []
    for name in names:
        status = get_profile_status(name).outcome
        if name == preferred or name not in clients:
            client, error = _client_or_error(name)
        else:
            client, error = clients[name], None
        candidates.append(_Candidate(name, status, client, error))
    return candidates


def _probe_profile(sandbox_id: str, candidate: _Candidate) -> dict[str, Any]:
    """Asks one profile whether it holds the sandbox. from_id alone is no check; poll() asks Modal, read-only."""
    report: dict[str, Any] = {"profile": candidate.profile, "status": candidate.status}
    if candidate.client is None:
        return {**report, "outcome": "error", "error": candidate.error}
    try:
        sb = modal.Sandbox.from_id(sandbox_id, client=candidate.client)
        sb.poll()
    except modal.exception.NotFoundError:
        return {**report, "outcome": "not_found"}
    except Exception as exc:
        return {**report, "outcome": "error", "error": str(exc)}
    return {**report, "outcome": "found", "sandbox": sb}


def _describe_probe(probe: dict[str, Any]) -> str:
    detail = {"found": "found", "not_found": "not found"}.get(probe["outcome"]) or f"error: {probe['error']}"
    return f"{probe['profile']} ({_STATUS_LABELS[probe['status']]}): {detail}"


def _unresolved_message(sandbox_id: str, owner: str | None, probes: list[dict[str, Any]]) -> str:
    """Explains a lookup that returns no handle: an owner in another profile, or a result that is not absence."""
    details = "; ".join(_describe_probe(probe) for probe in probes)
    if owner is not None:
        return (
            f"Sandbox {sandbox_id} is owned by profile '{owner}'. No handle is returned for another profile, "
            f"so nothing was terminated or redirected. Checked: {details}."
        )
    if not probes:
        return f"Sandbox {sandbox_id} could not be checked: no Modal profile client is available."
    if all(probe["outcome"] == "not_found" and probe["status"] == PROFILE_OK for probe in probes):
        return f"Sandbox {sandbox_id} not found in any profile: {details}."
    return (
        f"Sandbox {sandbox_id} not found in the profiles that could be checked; absence is not proven: {details}."
    )


def lookup_sandbox(
    sandbox_id: str,
    profile: str | None = None,
) -> tuple[modal.Sandbox | None, str | None, str | None]:
    """Resolves a sandbox handle. A named profile is exclusive: other owners are named in the error, never returned.

    With no profile named, the active profile is asked first, then the others, and the first owner found supplies the
    handle. Every profile is checked with a read-only poll(); one that cannot be checked is reported, never read as absence.
    """
    named = profile if profile and profile != "all" else None
    try:
        candidates = _lookup_candidates(named or get_active_profile_name())
    except Exception as exc:
        detail = f"the profile list could not be loaded ({exc}); absence is not proven"
        return None, named, f"Sandbox {sandbox_id} could not be checked: {detail}."
    probes: list[dict[str, Any]] = []
    for index, candidate in enumerate(candidates):
        probe = _probe_profile(sandbox_id, candidate)
        probes.append(probe)
        if probe["outcome"] == "error":
            logger.warning("Sandbox %s lookup failed under profile %s: %s", sandbox_id, candidate.profile, probe["error"])
        if (index == 0 or named is None) and probe["outcome"] == "found":
            if candidate.status != PROFILE_OK:
                logger.warning(
                    "Sandbox %s was found through the environment client under profile %s (%s)",
                    sandbox_id,
                    candidate.profile,
                    _STATUS_LABELS[candidate.status],
                )
            return probe["sandbox"], candidate.profile, None
    owner = next((probe["profile"] for probe in probes[1:] if probe["outcome"] == "found"), None)
    return None, named, _unresolved_message(sandbox_id, owner, probes)


def _credential_probe(sandbox_id: str, name: str, creds: dict[str, Any]) -> dict[str, Any]:
    """Asks one profile, with only its own credentials, whether it holds the sandbox. Never raises."""
    try:
        if not (creds.get("token_id") and creds.get("token_secret")):
            return {"profile": name, "outcome": "inconclusive", "error": "no credentials"}
        client = modal.Client.from_credentials(creds["token_id"], creds["token_secret"])
        code = modal.Sandbox.from_id(sandbox_id, client=client).poll()
    except modal.exception.NotFoundError:
        return {"profile": name, "outcome": "not_found"}
    except Exception as exc:
        return {"profile": name, "outcome": "inconclusive", "error": str(exc)}
    return {"profile": name, "outcome": "running" if code is None else "exited", "exit_code": code}


def _credential_outcomes(sandbox_id: str) -> list[dict[str, Any]]:
    """One outcome per configured profile. A profile list that cannot be loaded is one inconclusive outcome."""
    try:
        profiles = load_profiles_config()
    except Exception as exc:
        return [{"profile": None, "outcome": "inconclusive", "error": f"profiles could not be loaded: {exc}"}]
    if not profiles:
        return [{"profile": None, "outcome": "inconclusive", "error": "no configured profiles"}]
    return [_credential_probe(sandbox_id, name, creds) for name, creds in profiles.items()]


def probe_sandbox_by_id(sandbox_id: str) -> dict[str, Any]:
    """Read-only per-ID probe: asks each configured profile, with only its own credentials, about one sandbox.

    Never uses Client.from_env(), lists sandboxes or terminates. An empty listing is never absence, and a profile list
    that cannot be loaded is inconclusive, never absent.
    """
    outcomes = _credential_outcomes(sandbox_id)
    hit = next((o for o in outcomes if o["outcome"] in ("running", "exited")), None)
    absent = all(o["outcome"] == "not_found" for o in outcomes)
    status = "found" if hit else "absent" if absent else "inconclusive"
    return {
        "id": sandbox_id,
        "status": status,
        "owner_profile": hit["profile"] if hit else None,
        "creator": "unresolved" if hit else None,
        "profiles": outcomes,
    }


def terminate_sandbox(sandbox_id: str, profile: str | None = None) -> dict[str, Any]:
    """Terminates a single sandbox by object ID, using the matching profile client."""
    sb, resolved_profile, error_msg = lookup_sandbox(sandbox_id, profile=profile)
    if sb is None:
        result: dict[str, Any] = {
            "id": sandbox_id,
            "status": "error",
            "error": error_msg or "Sandbox not found in any profile",
        }
        if resolved_profile:
            result["profile"] = resolved_profile
        return result

    try:
        sb.terminate(wait=True)
        clear_sandbox_metadata_cache(sandbox_id)
        from sandbox.t3_connect import cleanup_managed_sandbox
        cleanup_managed_sandbox(sandbox_id)
        return {
            "id": sandbox_id,
            "status": "terminated",
            "exit_code": sb.poll(),
            "profile": resolved_profile,
        }
    except Exception as exc:
        logger.error(
            "Failed to terminate sandbox %s with profile %s: %s",
            sandbox_id,
            resolved_profile,
            exc,
        )
        out: dict[str, Any] = {
            "id": sandbox_id,
            "status": "error",
            "error": str(exc),
        }
        if resolved_profile:
            out["profile"] = resolved_profile
        return out


def terminate_sandboxes(
    target_ids: list[str],
    dry_run: bool = False,
    profile: str | None = None,
) -> list[dict[str, Any]]:
    """Terminates multiple sandboxes by their object ID."""
    results = []
    for sb_id in target_ids:
        if dry_run:
            results.append({"id": sb_id, "status": "dry-run", "exit_code": None})
            continue

        results.append(terminate_sandbox(sb_id, profile=profile))
    return results
