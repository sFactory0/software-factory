"""Sandbox Features: what a Development Sandbox was launched with, and the Builder's matching rule (ADR 0121)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from sandbox.config import TIMEOUT_SECS
from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.provenance import normalize_factory_commit, resolve_host_software_factory_provenance
from sandbox.launch_options import (
    LAUNCH_OPTIONS,
    SandboxLaunchConfiguration,
    active_options,
    launch_config_from_request,
    launch_values,
)

from ._models import utc_now_iso

BUILDER_APP_NAME = "builder-sandbox"
BOOTING_PREFIX = "booting-"

# Features match as "at least these": the Launch Options marked `match_rank` (ADR 0150), listed in that
# order. Modal Profile and testing mode match exactly and a T3 Code Server is always required.
FEATURE_FLAGS = tuple(
    option.feature_name for option in sorted((o for o in LAUNCH_OPTIONS if o.matched), key=lambda o: o.match_rank)
)

FeaturesOrigin = Literal["builder", "sandboxes", "snapshot", "cli"]
FeaturesStatus = Literal["booting", "ready"]


class SandboxFeatures(BaseModel):
    """Recorded launch facts for one Development Sandbox; `booting-<request_id>` ids precede the real one."""

    sandbox_id: str
    sandbox_name: str | None = None
    app_name: str | None = None
    profile: str | None = None
    testing: bool = False
    origin: FeaturesOrigin = "sandboxes"
    status: FeaturesStatus = "ready"
    backend: Literal["modal", "openshell", "docker"] = "modal"
    device_id: str | None = None
    device_name: str | None = None
    t3: bool = False
    t3_url: str | None = None
    t3_pair_url: str | None = None
    expires_at: str | None = None
    timeout_secs: int | None = None
    device_port: int | None = None
    providers: dict[str, str] = Field(default_factory=dict)
    provider_leases: list[dict[str, Any]] = Field(default_factory=list)
    vm: bool = False
    memory: int | None = None
    react_native: bool = False
    browser: bool = False
    xfce: bool = False
    modal: bool = False
    sops: bool = False
    t3_persist: bool = False
    launch_config: SandboxLaunchConfiguration | None = None
    software_factory_commit: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class FeatureRequirements(BaseModel):
    """What the Builder currently has selected; sandboxes must cover it to be offered."""

    profile: str | None = None
    testing: bool = False
    vm: bool = False
    react_native: bool = False
    browser: bool = False
    xfce: bool = False
    modal: bool = False
    sops: bool = False
    t3_persist: bool = False

    @classmethod
    def for_app(cls, app: Any) -> FeatureRequirements:
        """Derives requirements from a CreateAppPayload or FactoryAppRecord."""
        return cls(
            profile=getattr(app, "profile", None) or None,
            testing=bool(getattr(app, "testing", False)),
            vm="vm" in active_options({"vm": getattr(app, "vm", False), "xfce": getattr(app, "xfce", False)}),
            react_native=bool(getattr(app, "react_native", False) or getattr(app, "mobile_app", False)),
            browser=True,
            xfce=bool(getattr(app, "xfce", False)),
            modal=bool(getattr(app, "modal", False)),
            sops=bool(getattr(app, "sops", False)),
            t3_persist=True,
        )


def unmet(required: FeatureRequirements, features: SandboxFeatures) -> list[str]:
    """Names what a sandbox's recorded features lack for the Builder's requirements."""
    missing = [] if features.t3 else ["t3"]
    if (features.profile or None) != (required.profile or None):
        missing.append("profile")
    if features.testing != required.testing:
        missing.append("testing")
    return missing + [flag for flag in FEATURE_FLAGS if getattr(required, flag) and not getattr(features, flag)]


def satisfies(required: FeatureRequirements, features: SandboxFeatures) -> bool:
    """True when a sandbox's recorded features cover the Builder's requirements."""
    return not unmet(required, features)


def features_for_app(app: Any) -> SandboxFeatures:
    """The features a new Builder sandbox will have, published while it boots."""
    required = FeatureRequirements.for_app(app)
    return SandboxFeatures(
        sandbox_id="pending", app_name=BUILDER_APP_NAME, profile=required.profile, testing=required.testing,
        origin="builder", t3=True, vm=required.vm, memory=getattr(app, "memory", None) if required.vm else None,
        react_native=required.react_native, browser=True, xfce=required.xfce, modal=required.modal,
        sops=required.sops, t3_persist=required.t3_persist, timeout_secs=TIMEOUT_SECS if required.modal else None,
    )


def features_from_launch(
    req: LaunchRequest,
    response: LaunchResponse,
    *,
    origin: FeaturesOrigin,
    profile: str | None = None,
    source_config: SandboxLaunchConfiguration | None = None,
) -> SandboxFeatures:
    """Builds the record for a sandbox the backend just launched."""
    active = active_options(launch_values(req))
    t3 = bool(response.t3_port is not None or response.t3_url or response.t3_pair_url)
    launch_config = launch_config_from_request(req, source_config=source_config)
    commit = normalize_factory_commit(response.software_factory_commit)
    if commit is None and not req.from_snapshot:
        commit = normalize_factory_commit(resolve_host_software_factory_provenance().get("SOFTWARE_FACTORY_COMMIT"))
    return SandboxFeatures(
        sandbox_id=response.sandbox_id,
        sandbox_name=response.sandbox_name,
        app_name=response.app_name,
        profile=(profile or req.profile) or None,
        testing=bool(req.testing),
        origin=origin,
        backend=response.backend,
        device_id=response.device_id,
        device_name=response.device_name,
        t3=t3,
        t3_url=response.t3_url,
        t3_pair_url=response.t3_pair_url,
        expires_at=response.expires_at,
        timeout_secs=TIMEOUT_SECS if response.backend == "modal" else None,
        device_port=response.device_port,
        providers=dict(response.providers),
        provider_leases=list(response.sign_ins),
        vm="vm" in active,
        memory=req.memory if "vm" in active else None,
        react_native=bool(req.react_native),
        browser=True,
        xfce=bool(req.xfce),
        modal=bool(req.modal),
        sops=bool(req.sops),
        t3_persist=t3,
        launch_config=launch_config,
        software_factory_commit=commit,
    )
