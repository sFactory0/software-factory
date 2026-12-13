"""Compatibility seam: the GHCR digest lookup moved to `shared.image._registry` (ADR 0201)."""

from __future__ import annotations

from shared.image._registry import GHCR_REGISTRY, RegistryError, published_digest

__all__ = ["GHCR_REGISTRY", "RegistryError", "published_digest"]
