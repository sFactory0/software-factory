"""GET /api/providers: the structural manifest of Providers, read by the Factory Dashboard (ADR 0149, decision 4)."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from ._registry import PROVIDERS, Provider, sharing_of


class ProviderManifest(BaseModel):
    id: str
    title: str
    sharing: str
    quota: bool
    automation: bool
    device_signin: bool


router = APIRouter(tags=["providers"])


def _manifest(row: Provider) -> ProviderManifest:
    return ProviderManifest(id=row.id, title=row.title, sharing=sharing_of(row.id),
                            quota=row.quota is not None, automation=row.automation is not None,
                            device_signin=row.device_signin)


@router.get("/api/providers", response_model=list[ProviderManifest])
def list_providers() -> list[ProviderManifest]:
    return [_manifest(row) for row in PROVIDERS]
