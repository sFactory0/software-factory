"""Finds one Modal Sandbox by ID across the configured profiles, and probes whether each profile holds it.

Each profile is asked with a read-only `poll()`. A profile that cannot be checked is reported, never read as absence.
`probe_sandbox_by_id` asks each profile with only its own credentials and never uses the environment client.
"""

from __future__ import annotations

import logging
from typing import Any, NamedTuple

import modal

from sandbox._profile_listing import _client_or_error
from sandbox.profiles import (
    PROFILE_ERROR,
    PROFILE_OK,
    PROFILE_UNKNOWN,
    ProfileConfigError,
    get_active_profile_name,
    get_all_clients,
    get_profile_status,
    load_profiles_config,
)

logger = logging.getLogger(__name__)


class _Candidate(NamedTuple):
    """One profile a lookup asks: its status, and the client it is asked with (None when none could be built)."""

    profile: str
    status: str
    client: modal.Client | None
    error: str | None


def _status_label(candidate: _Candidate) -> str:
    """How a profile was reached, in words. Only the unnamed default target uses the environment client."""
    if candidate.status == PROFILE_OK:
        return "ok"
    if candidate.status == PROFILE_ERROR:
        return "client could not be built"
    reason = "not configured" if candidate.status == PROFILE_UNKNOWN else "no token credentials"
    return f"{reason}, environment client" if candidate.client is not None else reason


def _lookup_candidates(named: str | None) -> list[_Candidate]:
    """Profiles to ask, the named one (or else the active one) first. A named profile is asked only with its own
    credentials. With no configured profile, the environment client is the one unnamed target (ADR 0045, Ambient
    Cloud Fallback), asked under the active name or "default"; a named lookup never uses it."""
    configured = load_profiles_config()
    if named is None and not configured:
        name = get_active_profile_name() or "default"
        client, error = _client_or_error(None)
        return [_Candidate(name, get_profile_status(name).outcome, client, error)]
    preferred = named or get_active_profile_name()
    clients = get_all_clients() if configured else {}
    names = [preferred] if preferred else []
    names += [name for name in clients if name != preferred]
    names += [name for name in configured if name not in clients and name != preferred]
    candidates = []
    for name in names:
        status = get_profile_status(name).outcome
        if name == preferred:
            client, error = _client_or_error(name if named else None)
        elif name in clients:
            client, error = clients[name], None
        else:
            client, error = _client_or_error(name)
        candidates.append(_Candidate(name, status, client, error))
    return candidates


def _probe_profile(sandbox_id: str, candidate: _Candidate) -> dict[str, Any]:
    """Asks one profile whether it holds the sandbox. from_id alone is no check; poll() asks Modal, read-only."""
    report: dict[str, Any] = {
        "profile": candidate.profile,
        "label": _status_label(candidate),
        "status": candidate.status,
    }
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
    return f"{probe['profile']} ({probe['label']}): {detail}"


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
        candidates = _lookup_candidates(named)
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
                    _status_label(candidate),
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


def _profile_list_failure(detail: str) -> list[dict[str, Any]]:
    """The one inconclusive outcome for a profile list that cannot be loaded. The detail names the error."""
    return [{"profile": None, "outcome": "inconclusive", "error": f"profiles could not be loaded: {detail}"}]


def _credential_outcomes(sandbox_id: str) -> list[dict[str, Any]]:
    """One outcome per configured profile. A profile list that cannot be loaded is one inconclusive outcome that names
    the error; an absent configuration is one inconclusive outcome that says no profile is configured."""
    try:
        profiles = load_profiles_config(strict=True)
    except ProfileConfigError as exc:
        return _profile_list_failure(str(exc))
    except Exception as exc:
        return _profile_list_failure(f"{type(exc).__name__}: {exc}")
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
