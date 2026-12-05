"""GET /api/launch-options: the structural Launch Options manifest read by the Factory Dashboard (ADR 0150)."""

from __future__ import annotations

from fastapi import APIRouter

from ._manifest import LaunchOptionManifest, launch_option_manifest

router = APIRouter(tags=["launch-options"])


@router.get("/api/launch-options", response_model=list[LaunchOptionManifest])
def list_launch_options() -> list[LaunchOptionManifest]:
    return launch_option_manifest()
