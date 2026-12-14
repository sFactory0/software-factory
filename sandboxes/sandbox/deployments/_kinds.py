"""Declared Deployment Backend job kinds (ADR 0151, ADR 0212).

``DEPLOY_KINDS`` is the table: one entry per kind of job. Record and status classes stay in each kind's module,
because they are the persisted and API contracts. Every list of kinds in the host code derives from this table.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from sandbox.dashboard_self_deploy import DashboardDeployRecord, DashboardDeployStatusResponse
from sandbox.docs_deploy import DocsDeployRecord, DocsDeployStatusResponse
from sandbox.resources_deploy import ResourcesDeployRecord, ResourcesDeployStatusResponse
from sandbox.staging_deploy import StagingDeployRecord, StagingDeployStatusResponse

DISPATCH_FAILURE = "Worker could not be dispatched"


@dataclass(frozen=True)
class DeployKind:
    """One kind of deploy job."""

    name: str
    prefix: str  # identifier prefix before the hyphen: "dash" gives "dash-<12 hex>"
    group: str  # host slot: kinds in one group never run at once (the VPS lock is one slot per group)
    record: type[BaseModel]
    status: type[BaseModel]  # the response of GET /api/<name>/deploy


DEPLOY_KINDS: tuple[DeployKind, ...] = (
    DeployKind(name="dashboard", prefix="dash", group="vps",
               record=DashboardDeployRecord, status=DashboardDeployStatusResponse),
    DeployKind(name="docs", prefix="docs", group="docs",
               record=DocsDeployRecord, status=DocsDeployStatusResponse),
    DeployKind(name="resources", prefix="res", group="vps",
               record=ResourcesDeployRecord, status=ResourcesDeployStatusResponse),
    DeployKind(name="staging", prefix="stg", group="vps",
               record=StagingDeployRecord, status=StagingDeployStatusResponse),
)


def _validate(kinds: tuple[DeployKind, ...]) -> None:
    """Fails at import when the table is inconsistent (ADR 0148 decision 3)."""
    for field in ("name", "prefix"):
        values = [getattr(kind, field) for kind in kinds]
        if len(set(values)) != len(values):
            raise ValueError(f"Deploy kinds must have unique {field}: {values}")


_validate(DEPLOY_KINDS)
KINDS_BY_NAME: dict[str, DeployKind] = {kind.name: kind for kind in DEPLOY_KINDS}


def kind(name: str) -> DeployKind:
    try:
        return KINDS_BY_NAME[name]
    except KeyError as exc:
        raise ValueError(f"Unknown deploy kind: {name}") from exc


def conflicting_kinds(name: str) -> tuple[str, ...]:
    """The kinds that may not run while this one is queued or running: its host slot, itself included."""
    group = kind(name).group
    return tuple(item.name for item in DEPLOY_KINDS if item.group == group)
