"""Retained Sandbox Launch Configuration and snapshot restore resolution (ADR 0166)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, model_validator

from sandbox.config import DEFAULT_METRO_PORT, DEFAULT_XFCE_PORT

from ._rules import active_options
from ._table import LAUNCH_OPTIONS, MEMORY_ERROR

if TYPE_CHECKING:
    from sandbox.core import LaunchRequest

RETAINED_OPTION_NAMES: tuple[str, ...] = tuple(
    option.name for option in LAUNCH_OPTIONS if option.dashboard and option.dashboard.retained
)
RETAINED_RUNTIME_FIELDS: tuple[str, ...] = (*RETAINED_OPTION_NAMES, "testing")


class SnapshotLaunchConfigError(ValueError):
    """Raised when a sandbox or snapshot lacks a complete retained launch configuration."""


class SnapshotFrozenError(SnapshotLaunchConfigError):
    """Raised when attempting to restore a frozen snapshot without a complete launch configuration."""


class SandboxLaunchConfiguration(BaseModel):
    """Complete resolved runtime, tooling, and source context choices for a Development Sandbox."""

    model_config = ConfigDict(extra="forbid")

    vm: bool
    memory: int | None
    modal: bool
    sops: bool
    react_native: bool
    metro_port: int
    no_cloudflare: bool
    xfce: bool
    xfce_port: int
    xfce_password: str | None
    admin: bool = False
    testing: bool
    repo: str | None
    github_branch: str | None

    @model_validator(mode="after")
    def _validate_invariants(self) -> SandboxLaunchConfiguration:
        if self.xfce and not self.vm:
            raise ValueError("xfce requires vm to be enabled.")
        if not self.vm and self.memory is not None:
            raise ValueError(MEMORY_ERROR)
        if self.memory is not None and self.memory < 1:
            raise ValueError(MEMORY_ERROR)
        if self.xfce_password is not None:
            cleaned = self.xfce_password.strip()
            self.xfce_password = cleaned or None
        if self.repo is not None:
            cleaned_repo = self.repo.strip().rstrip("/")
            self.repo = cleaned_repo or None
        if self.repo is None:
            self.github_branch = None
        elif self.github_branch is not None:
            self.github_branch = self.github_branch.strip() or "main"
        return self

    def runtime_values(self) -> dict[str, Any]:
        """Returns the fixed runtime and tooling fields enforced during snapshot restore."""
        return {field: getattr(self, field) for field in RETAINED_RUNTIME_FIELDS}


def _normalize_optional_str(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    return value


def _normalize_field_value(field: str, value: Any) -> Any:
    if field == "xfce_password":
        return _normalize_optional_str(value)
    return value


def parse_launch_configuration(raw: Any) -> SandboxLaunchConfiguration | None:
    """Validates a persisted configuration dict; returns None for missing, legacy, or partial data."""
    if raw is None:
        return None
    if isinstance(raw, SandboxLaunchConfiguration):
        return raw
    if not isinstance(raw, Mapping):
        return None
    try:
        return SandboxLaunchConfiguration.model_validate(dict(raw))
    except Exception:
        return None


def launch_config_from_request(
    req: LaunchRequest,
    *,
    source_config: SandboxLaunchConfiguration | None = None,
) -> SandboxLaunchConfiguration:
    """Builds the resolved SandboxLaunchConfiguration actually used for a launch."""
    option_values = {option.name: getattr(req, option.name, option.default) for option in LAUNCH_OPTIONS}
    active = active_options(option_values)
    effective_vm = "vm" in active
    effective_memory = req.memory if effective_vm else None
    clean_repo = _normalize_optional_str(req.repo)
    if clean_repo:
        clean_repo = clean_repo.rstrip("/")
        clean_branch = _normalize_optional_str(req.github_branch) or "main"
    elif source_config is not None:
        clean_repo = source_config.repo
        clean_branch = source_config.github_branch
    else:
        clean_branch = None

    return SandboxLaunchConfiguration(
        vm=effective_vm,
        memory=effective_memory,
        modal=bool(req.modal),
        sops=bool(req.sops),
        react_native=bool(req.react_native),
        metro_port=req.metro_port if req.metro_port is not None else DEFAULT_METRO_PORT,
        no_cloudflare=bool(req.no_cloudflare),
        xfce=bool(req.xfce),
        xfce_port=req.xfce_port if req.xfce_port is not None else DEFAULT_XFCE_PORT,
        xfce_password=_normalize_optional_str(req.xfce_password),
        admin=bool(getattr(req, "admin", False)),
        testing=bool(req.testing),
        repo=clean_repo,
        github_branch=clean_branch,
    )


def resolve_snapshot_launch_request(
    req: LaunchRequest,
    *,
    snapshot_record: Mapping[str, Any] | None = None,
    explicit_fields: Iterable[str] | None = None,
) -> tuple[LaunchRequest, SandboxLaunchConfiguration]:
    """Resolves a snapshot-restore LaunchRequest against the snapshot's fixed configuration.

    Omitted runtime/tooling fields inherit from the retained configuration; explicit matching
    values are accepted; conflicting overrides and frozen snapshots are rejected.
    """
    if not req.from_snapshot:
        raise ValueError("from_snapshot is required to resolve snapshot launch configuration.")

    record = snapshot_record
    if record is None:
        from sandbox.snapshots import get_snapshot

        record = get_snapshot(req.from_snapshot)
    if record is None:
        raise FileNotFoundError(f"Snapshot {req.from_snapshot} not found")

    retained = parse_launch_configuration(record.get("launch_config"))
    if retained is None:
        raise SnapshotFrozenError(
            f"Snapshot {req.from_snapshot} has no complete retained launch configuration and is frozen; "
            "restore is disabled. Delete this snapshot and capture a new one from a newly launched sandbox."
        )

    fields_set = set(explicit_fields) if explicit_fields is not None else set(req.model_fields_set)
    if "full_clone" in fields_set and bool(req.full_clone):
        raise ValueError("full_clone cannot be used when restoring from a snapshot.")

    conflicts: list[str] = []
    for field in RETAINED_RUNTIME_FIELDS:
        if field not in fields_set:
            continue
        supplied = _normalize_field_value(field, getattr(req, field))
        expected = _normalize_field_value(field, getattr(retained, field))
        if supplied != expected:
            displayed_supplied = "***" if field == "xfce_password" and supplied is not None else repr(supplied)
            displayed_expected = "***" if field == "xfce_password" and expected is not None else repr(expected)
            conflicts.append(f"{field}={displayed_supplied} (retained {displayed_expected})")

    if conflicts:
        raise ValueError(
            f"Snapshot {req.from_snapshot} keeps its retained launch configuration fixed and cannot override: "
            + ", ".join(conflicts)
            + "."
        )

    updates = {
        **retained.runtime_values(),
        "full_clone": False,
    }
    resolved = req.model_copy(update=updates)
    return resolved, retained


def build_snapshot_launch_request(image_id: str, payload: BaseModel) -> LaunchRequest:
    """Constructs a LaunchRequest from a SnapshotLaunchPayload preserving explicit fields."""
    from sandbox.core import LaunchRequest

    fields_set = set(payload.model_fields_set)
    if "full_clone" in fields_set and bool(getattr(payload, "full_clone", False)):
        raise ValueError("full_clone cannot be used when restoring from a snapshot.")

    data: dict[str, Any] = {
        "from_snapshot": image_id,
        "name": getattr(payload, "name", "resumed-sandbox"),
    }
    if "profile" in fields_set or getattr(payload, "profile", None) is not None:
        data["profile"] = getattr(payload, "profile", None)
    for field in RETAINED_RUNTIME_FIELDS:
        if field in fields_set:
            data[field] = getattr(payload, field)
    return LaunchRequest.model_validate(data)
