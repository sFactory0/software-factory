"""Scratchpad Catalog Cache models and atomic merge transitions for SQLite state.

Only Raw Notes are catalogued; legacy Idea Note files stay in the Central Config Store
untouched (ADR 0115), and any ``ideas`` key in an older stored record is ignored.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ScratchpadSection = Literal["raw"]


class CachedScratchpadNote(BaseModel):
    """Persisted metadata for one Raw Note in Central Config Store."""

    model_config = ConfigDict(extra="ignore")
    section: ScratchpadSection = "raw"
    filename: str
    slug: str
    path: str
    title: str
    sha: str
    size: int = 0
    html_url: str | None = None


class CachedScratchpadBody(BaseModel):
    """Cached UTF-8 content for an individual Scratchpad note keyed by repo path and SHA."""

    sha: str
    content: str
    title: str
    html_url: str | None = None


class ScratchpadCatalogCache(BaseModel):
    """Persisted index of Raw Notes stored in SQLite state."""

    model_config = ConfigDict(extra="ignore")
    config_repo: str | None = None
    refreshed_at: str | None = None
    raw: list[CachedScratchpadNote] = Field(default_factory=list)
    bodies: dict[str, CachedScratchpadBody] = Field(default_factory=dict)

    def find_note(self, section: ScratchpadSection, filename: str) -> CachedScratchpadNote | None:
        """Finds a cached summary entry by filename."""
        return next((item for item in self.raw if item.filename == filename), None)


def _retained_bodies(existing: ScratchpadCatalogCache, config_repo: str) -> dict[str, CachedScratchpadBody]:
    if existing.config_repo and existing.config_repo != config_repo:
        return {}
    # Cached Idea Note bodies from before ADR 0115 are no longer reachable.
    return {path: body for path, body in existing.bodies.items() if path.startswith("raw/")}


def merge_refreshed_scratchpad_catalog(
    existing: ScratchpadCatalogCache,
    config_repo: str,
    refreshed_at: str,
    raw: list[CachedScratchpadNote],
) -> ScratchpadCatalogCache:
    """Replaces the Raw index on refresh while retaining body caches with matching SHAs."""
    prior_bodies = _retained_bodies(existing, config_repo)
    next_bodies: dict[str, CachedScratchpadBody] = {}
    items: list[CachedScratchpadNote] = []
    for item in sorted(raw, key=lambda n: n.filename):
        cached = prior_bodies.get(item.path)
        if cached is not None and cached.sha == item.sha:
            next_bodies[item.path] = cached
        items.append(item)
    return ScratchpadCatalogCache(
        config_repo=config_repo, refreshed_at=refreshed_at, raw=items, bodies=next_bodies,
    )


def _cache_note(existing: ScratchpadCatalogCache, config_repo: str, note: CachedScratchpadNote,
                content: str, *, upsert: bool) -> ScratchpadCatalogCache:
    same_repo = not existing.config_repo or existing.config_repo == config_repo
    raw = list(existing.raw) if same_repo else []
    bodies = _retained_bodies(existing, config_repo)
    bodies[note.path] = CachedScratchpadBody(
        sha=note.sha, content=content, title=note.title, html_url=note.html_url,
    )
    if upsert:
        raw = sorted([n for n in raw if n.filename != note.filename] + [note], key=lambda n: n.filename)
    else:
        raw = [note if n.filename == note.filename else n for n in raw]
    return ScratchpadCatalogCache(
        config_repo=config_repo,
        refreshed_at=existing.refreshed_at if same_repo else None,
        raw=raw,
        bodies=bodies,
    )


def apply_scratchpad_commit(
    existing: ScratchpadCatalogCache, config_repo: str, note: CachedScratchpadNote, content: str,
) -> ScratchpadCatalogCache:
    """Upserts a newly committed note and its body into the persisted catalog."""
    return _cache_note(existing, config_repo, note, content, upsert=True)


def apply_scratchpad_body(
    existing: ScratchpadCatalogCache, config_repo: str, note: CachedScratchpadNote, content: str,
) -> ScratchpadCatalogCache:
    """Caches an individual lazily fetched note body and updates its matching summary."""
    return _cache_note(existing, config_repo, note, content, upsert=False)


def apply_scratchpad_delete(
    existing: ScratchpadCatalogCache, config_repo: str, section: ScratchpadSection, filename: str,
) -> ScratchpadCatalogCache:
    """Removes a deleted Raw Note and its cached body from the Scratchpad Catalog Cache."""
    if existing.config_repo and existing.config_repo != config_repo:
        return existing
    target_path = f"raw/{filename}"
    return ScratchpadCatalogCache(
        config_repo=existing.config_repo or config_repo,
        refreshed_at=existing.refreshed_at,
        raw=[n for n in existing.raw if n.filename != filename],
        bodies={path: body for path, body in existing.bodies.items() if path != target_path},
    )
