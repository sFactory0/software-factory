"""Recording and reconciling stopped Development Sandboxes and their evidence."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from ._models import (
    SandboxTermination,
    TerminationReason,
    classify_observed_termination,
    parse_iso,
    utc_now_iso,
)
from ._store import get_termination, list_terminations, record_termination

ProbeFn = Callable[[str, str | None], Any]


def _features_metadata(features: Any) -> dict[str, Any]:
    if features is None:
        return {}
    return _clean_metadata({
        "backend": getattr(features, "backend", "modal") or "modal",
        "sandbox_name": getattr(features, "sandbox_name", None),
        "app_name": getattr(features, "app_name", None),
        "profile": getattr(features, "profile", None),
        "software_factory_commit": getattr(features, "software_factory_commit", None),
        "created_at": getattr(features, "created_at", None),
        "timeout_secs": getattr(features, "timeout_secs", None),
    })


def _sandbox_metadata(sandbox: dict[str, Any] | None) -> dict[str, Any]:
    if not sandbox:
        return {}
    backend = sandbox.get("backend", "modal")
    return _clean_metadata({
        "backend": backend if backend in {"modal", "openshell", "docker"} else "modal",
        "sandbox_name": sandbox.get("sandbox_name") or sandbox.get("name"),
        "app_name": sandbox.get("app_name"),
        "profile": sandbox.get("profile"),
        "software_factory_commit": sandbox.get("software_factory_commit"),
        "created_at": sandbox.get("created_at"),
        "timeout_secs": sandbox.get("timeout_secs"),
    })


def _clean_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    cleaned = {key: value for key, value in (metadata or {}).items() if value is not None}
    if cleaned.get("backend") not in (None, "modal", "openshell", "docker"):
        cleaned["backend"] = "modal"
    if cleaned.get("timeout_secs") is not None:
        try:
            cleaned["timeout_secs"] = int(cleaned["timeout_secs"])
        except (TypeError, ValueError):
            cleaned["timeout_secs"] = None
    return cleaned


def _revoke_launch_access(sandbox_id: str) -> None:
    """Best-effort launch capability revocation when a sandbox stops; pending cleanup remains recorded."""
    try:
        from sandbox.github_app._modal import revoke_modal_access

        revoke_modal_access(sandbox_id)
    except Exception:  # noqa: BLE001 - termination evidence must still be recorded
        pass


def record_factory_termination(
    store,
    sandbox_id: str,
    *,
    exit_code: int | None = None,
    profile: str | None = None,
    backend: str | None = None,
) -> SandboxTermination:
    """Records an explicit termination observed and performed by the Factory Backend."""
    features = store.get_sandbox_features(sandbox_id)
    existing = get_termination(store, sandbox_id)
    top = {
        **_features_metadata(features),
        **_features_metadata(existing),
        **({"backend": backend} if backend else {}),
        **({"profile": profile} if profile else {}),
    }
    now = utc_now_iso()
    _revoke_launch_access(sandbox_id)
    record = SandboxTermination(
        sandbox_id=sandbox_id,
        **_clean_metadata(top),
        reason="operator_terminated",
        source="factory",
        stopped_at=now,
        observed_at=now,
        exit_code=exit_code,
        updated_at=now,
    )
    return record_termination(store, record)


def record_observed_termination(
    store,
    sandbox_id: str,
    *,
    exit_code: int | None = None,
    created_at: str | None = None,
    timeout_secs: int | None = None,
    features: Any = None,
    observed_at: str | None = None,
    stopped_at: str | None = None,
    confirmed_reason: TerminationReason | None = None,
    metadata: dict[str, Any] | None = None,
) -> SandboxTermination:
    """Records a stop observed without a Factory termination request.

    A Factory-confirmed operator termination is never overwritten by an
    observation. Missing metadata falls back to the existing record or Sandbox
    Features when present.
    """
    existing = get_termination(store, sandbox_id)
    if existing is not None and existing.source == "factory":
        return existing
    merged = {
        **_features_metadata(existing),
        **_features_metadata(features),
        **_clean_metadata(metadata),
    }
    if created_at is not None:
        merged["created_at"] = created_at
    if timeout_secs is not None:
        merged["timeout_secs"] = timeout_secs
    if not merged.get("created_at") and features is not None:
        merged["created_at"] = getattr(features, "created_at", None)
    observed_now = observed_at or utc_now_iso()
    _revoke_launch_access(sandbox_id)
    reason = confirmed_reason or classify_observed_termination(
        created_at=merged.get("created_at"),
        timeout_secs=merged.get("timeout_secs"),
        observed_at=observed_now,
        exit_code=exit_code if exit_code is not None else (existing.exit_code if existing else None),
    )
    record = SandboxTermination(
        sandbox_id=sandbox_id,
        **_clean_metadata(merged),
        reason=reason,
        source="observed",
        stopped_at=stopped_at,
        observed_at=observed_now,
        exit_code=exit_code if exit_code is not None else (existing.exit_code if existing else None),
        updated_at=observed_now,
    )
    return record_termination(store, record)


def _default_probe(sandbox_id: str, profile: str | None) -> Any:
    from modal import Sandbox

    from sandbox.apps._hosting import probe_sandbox_observation
    from sandbox.profiles import get_client_for_profile

    return probe_sandbox_observation(
        get_client_for_profile, Sandbox.from_id, sandbox_id, profile
    )


def _profile_matches(record_profile: str | None, requested: str | None) -> bool:
    if not requested or requested == "all":
        return True
    return (record_profile or None) == (requested or None)


def _app_matches(record_app: str | None, requested: str | None) -> bool:
    return not requested or (record_app or None) == requested


def _probe_many(
    pairs: list[tuple[str, str | None]], probe_fn: ProbeFn
) -> dict[tuple[str, str | None], Any]:
    unique = list(dict.fromkeys(pairs))
    if not unique:
        return {}
    if len(unique) == 1:
        sandbox_id, profile = unique[0]
        try:
            return {unique[0]: probe_fn(sandbox_id, profile)}
        except Exception:  # noqa: BLE001
            return {unique[0]: None}
    with ThreadPoolExecutor(max_workers=min(6, len(unique))) as executor:
        results = list(
            executor.map(
                lambda pair: _safe_probe(probe_fn, pair[0], pair[1]),
                unique,
            )
        )
    return dict(zip(unique, results))


def _safe_probe(probe_fn: ProbeFn, sandbox_id: str, profile: str | None) -> Any:
    try:
        return probe_fn(sandbox_id, profile)
    except Exception:  # noqa: BLE001
        return None


def reconcile_terminations(
    store,
    sandboxes: list[dict[str, Any]],
    *,
    profile: str | None = None,
    app_name: str | None = None,
    probe_fn: ProbeFn | None = None,
) -> list[SandboxTermination]:
    """Detects newly stopped recorded sandboxes and stores their termination evidence.

    Stopped entries already present in the Modal listing are recorded directly.
    Recorded Modal sandboxes that disappeared from the active list are probed.
    Expired Docker Cloud records are confirmed lifetime endings. A probe error
    leaves the sandbox undecided and out of the stopped list.
    """
    now = utc_now_iso()
    listed = {str(item["id"]): item for item in sandboxes if item.get("id")}
    running_ids = {sandbox_id for sandbox_id, item in listed.items() if item.get("running")}
    recorded = {item.sandbox_id: item for item in list_terminations(store)}

    for sandbox_id, item in listed.items():
        if item.get("running") or sandbox_id in recorded:
            continue
        if not _profile_matches(item.get("profile"), profile):
            continue
        if not _app_matches(item.get("app_name"), app_name):
            continue
        recorded[sandbox_id] = record_observed_termination(
            store,
            sandbox_id,
            exit_code=item.get("exit_code"),
            created_at=item.get("created_at"),
            timeout_secs=item.get("timeout_secs"),
            observed_at=now,
            metadata=_sandbox_metadata(item),
        )

    features_rows = [
        record
        for record in store.list_sandbox_features()
        if record.status != "booting"
        and record.sandbox_id not in running_ids
        and record.sandbox_id not in recorded
        and _profile_matches(record.profile, profile)
        and _app_matches(record.app_name, app_name)
    ]
    probe_pairs: list[tuple[str, str | None]] = []
    for features in features_rows:
        if features.backend == "docker":
            expires_at, current = parse_iso(features.expires_at), parse_iso(now)
            if expires_at is not None and current is not None and expires_at <= current:
                recorded[features.sandbox_id] = _record_docker_expiry(store, features, now)
            continue
        if features.backend == "modal":
            probe_pairs.append((features.sandbox_id, features.profile))

    observations = _probe_many(probe_pairs, probe_fn or _default_probe)
    for features in features_rows:
        if features.backend != "modal":
            continue
        observation = observations.get((features.sandbox_id, features.profile))
        if observation is None or getattr(observation, "state", None) != "terminated":
            continue
        recorded[features.sandbox_id] = record_observed_termination(
            store,
            features.sandbox_id,
            exit_code=getattr(observation, "exit_code", None),
            created_at=getattr(observation, "created_at", None) or features.created_at,
            timeout_secs=getattr(observation, "timeout_secs", None) or getattr(features, "timeout_secs", None),
            features=features,
            observed_at=now,
        )
    return list(recorded.values())


def _record_docker_expiry(store, features: Any, now: str) -> SandboxTermination:
    """Docker Cloud deletes a sandbox at its fixed deadline; that is a confirmed lifetime stop."""
    return record_observed_termination(
        store,
        features.sandbox_id,
        features=features,
        observed_at=now,
        stopped_at=features.expires_at,
        confirmed_reason="lifetime_reached",
        metadata={"profile": features.profile, "backend": "docker"},
    )


def listing_entry(termination: SandboxTermination, *, workspace_count: int = 0) -> dict[str, Any]:
    """The Sandbox summary projection for one recently stopped sandbox."""
    return {
        "id": termination.sandbox_id,
        "name": termination.sandbox_name,
        "running": False,
        "booting": False,
        "exit_code": termination.exit_code,
        "app_name": termination.app_name,
        "profile": termination.profile,
        "backend": termination.backend,
        "created_at": termination.created_at,
        "timeout_secs": termination.timeout_secs,
        "software_factory_commit": termination.software_factory_commit,
        "workspace_count": workspace_count,
        "termination": termination.model_dump(),
    }
