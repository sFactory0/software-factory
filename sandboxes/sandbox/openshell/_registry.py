"""Compatibility seam: the Docker Hub digest lookup lives in `shared.image._registry` (ADR 0221)."""

from __future__ import annotations

from shared.image._registry import DOCKER_HUB, RegistryError, is_docker_hub, published_digest

__all__ = ["DOCKER_HUB", "RegistryError", "is_docker_hub", "published_digest"]
