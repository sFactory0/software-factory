"""One-time inventory and removal of the retired Codex and Claude Modal working Volumes.

Only Volumes named ``<prefix>-a``, ``<prefix>-b`` or ``<prefix>-c`` for the configured (or legacy
environment-seeded) Codex and Claude prefixes are targets. Unrelated Volumes, including T3 usage
storage, are never selected. The command defaults to a read-only inventory; ``--delete`` clears
only the listed targets.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping, Sequence

DEFAULT_PREFIXES = {"codex": "factory-codex", "claude": "factory-claude"}
PREFIX_VARIABLES = {
    "codex": "CODEX_PROFILE_VOLUME_PREFIX",
    "claude": "CLAUDE_PROFILE_VOLUME_PREFIX",
}
RETIRED_SLOTS = ("a", "b", "c")


@dataclass(frozen=True)
class ProfileScope:
    profile: str | None
    environment: str
    client: Any


def _stored_settings(store: Any) -> dict[str, str]:
    from sandbox.host_config import _state

    try:
        with store._tx(read_only=True) as conn:
            record = store._db_get_singleton(conn, _state.SETTINGS_RECORD, _state.Record)
    except Exception:  # noqa: BLE001 - a missing record means no stored overrides
        return {}
    if record is None:
        return {}
    return {name: entry.value for name, entry in record.entries.items()}


def retired_prefixes(store: Any, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The Codex and Claude working-Volume prefixes, from old Host Configuration or environment/defaults."""
    env = os.environ if environ is None else environ
    stored = _stored_settings(store)
    result: dict[str, str] = {}
    for provider, default in DEFAULT_PREFIXES.items():
        value = (
            stored.get(f"{provider}_pool_prefix")
            or env.get(PREFIX_VARIABLES[provider])
            or default
        )
        result[provider] = str(value).strip()
    return result


def retired_volume_names(prefixes: Mapping[str, str]) -> set[str]:
    """Every exact retired working-Volume name for the given Provider prefixes."""
    names: set[str] = set()
    for prefix in prefixes.values():
        prefix = str(prefix).strip()
        if not prefix:
            continue
        for slot in RETIRED_SLOTS:
            names.add(f"{prefix}-{slot}")
    return names


def configured_scopes(
    store: Any,
    *,
    environ: Mapping[str, str] | None = None,
    client_builder: Callable[[Any], Any] | None = None,
) -> list[ProfileScope]:
    """One scope per stored Modal Profile, with its environment and credentials."""
    import modal

    from sandbox.host_config import ModalProfiles

    entries = ModalProfiles(store=store, environ=os.environ if environ is None else environ).entries()
    scopes: list[ProfileScope] = []
    for entry in entries:
        client = client_builder(entry) if client_builder is not None else modal.Client.from_credentials(
            entry.token_id, entry.token_secret,
        )
        scopes.append(ProfileScope(entry.name, entry.environment or "main", client))
    return scopes


def find_targets(
    scopes: Sequence[ProfileScope],
    prefixes: Mapping[str, str],
    volume_lister: Callable[[ProfileScope], Iterable[str]],
) -> tuple[list[tuple[ProfileScope, str]], list[dict[str, Any]]]:
    """List configured profiles and match only retired Codex/Claude working-Volume names."""
    wanted = retired_volume_names(prefixes)
    targets: list[tuple[ProfileScope, str]] = []
    views: list[dict[str, Any]] = []
    for scope in scopes:
        names = sorted({str(name) for name in volume_lister(scope) if name})
        matched = [name for name in names if name in wanted]
        for name in matched:
            targets.append((scope, name))
        views.append({
            "profile": scope.profile,
            "environment": scope.environment,
            "volumes": names,
            "targets": matched,
        })
    return targets, views


def inventory_report(
    prefixes: Mapping[str, str],
    scopes: Sequence[ProfileScope],
    targets: Sequence[tuple[ProfileScope, str]],
    views: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "dry_run": True,
        "prefixes": dict(prefixes),
        "target_volume_names": sorted(retired_volume_names(prefixes)),
        "profiles": list(views),
        "targets": [
            {"profile": scope.profile, "environment": scope.environment, "volume": name}
            for scope, name in targets
        ],
    }


def clear_targets(
    targets: Sequence[tuple[ProfileScope, str]],
    delete_volume: Callable[[ProfileScope, str], None],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Delete only the listed targets; report each deletion or error without touching anything else."""
    deleted: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for scope, name in targets:
        item = {"profile": scope.profile, "environment": scope.environment, "volume": name}
        try:
            delete_volume(scope, name)
            deleted.append(item)
        except Exception as exc:  # noqa: BLE001 - one failed volume must not hide the rest
            errors.append({**item, "error": f"{type(exc).__name__}: {exc}"})
    return deleted, errors
