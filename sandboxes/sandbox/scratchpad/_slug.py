"""Slugification, collision resolution, and Markdown normalization for Scratchpad notes."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
import re
import unicodedata

from sandbox.apps._scratchpad_cache import ScratchpadSection

RAW_SCRATCHPAD_DIR = "raw"
SECTION_DIRS: dict[ScratchpadSection, str] = {"raw": RAW_SCRATCHPAD_DIR}
MAX_SLUG_LENGTH = 80
FILENAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\.md$")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def resolve_section_dir(section: str) -> tuple[ScratchpadSection, str]:
    """Validates a Scratchpad section identifier and returns (section, config_directory)."""
    if section == "raw":
        return "raw", RAW_SCRATCHPAD_DIR
    raise ValueError(f"Unsupported scratchpad section: '{section}'.")


def derive_title_from_body(body: str, fallback: str = "Untitled Note") -> str:
    """Derives a short display/slug title from the first non-empty line of a note."""
    first_line = next((ln.strip().lstrip("#").strip() for ln in (body or "").splitlines() if ln.strip()), "")
    words = first_line.split()[:7]
    return " ".join(words) if words else fallback


def slugify_title(title: str, fallback: str = "untitled-note") -> str:
    """Converts an arbitrary note title into lowercase kebab-case without extension."""
    normalized = unicodedata.normalize("NFKD", title or "").encode("ascii", "ignore").decode("ascii")
    slug = _NON_ALNUM_RE.sub("-", normalized.lower()).strip("-")
    if len(slug) > MAX_SLUG_LENGTH:
        slug = slug[:MAX_SLUG_LENGTH].rstrip("-")
    return slug or fallback


def validate_note_filename(filename: str) -> str:
    """Validates and normalizes a Scratchpad filename to prevent traversal."""
    clean = (filename or "").strip()
    if "/" in clean or "\\" in clean or ".." in clean or not FILENAME_RE.match(clean):
        raise ValueError(f"Invalid scratchpad note filename: '{filename}'.")
    return clean


def resolve_unique_slug(title: str, existing_filenames: Iterable[str]) -> tuple[str, str]:
    """Resolves a collision-free (slug, '<slug>.md') pair using -2, -3 suffixes."""
    existing_lower = {Path(name).name.lower() for name in existing_filenames if name}
    base_slug = slugify_title(title)
    candidate_slug = base_slug
    counter = 2
    while f"{candidate_slug}.md" in existing_lower:
        suffix = f"-{counter}"
        stem = base_slug[: max(1, MAX_SLUG_LENGTH - len(suffix))].rstrip("-")
        candidate_slug = f"{stem}{suffix}"
        counter += 1
    return candidate_slug, f"{candidate_slug}.md"


def title_from_filename(filename: str) -> str:
    """Human-readable label derived from '<slug>.md'."""
    stem = Path(filename).stem
    return stem.replace("-", " ").strip().title() or filename
