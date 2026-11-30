"""Dashboard Scratchpad deep module interface (Raw notes; Issue Drafts live in ``sandbox.issues``)."""

from sandbox.apps._scratchpad_cache import (
    CachedScratchpadBody,
    CachedScratchpadNote,
    ScratchpadCatalogCache,
    ScratchpadSection,
)

from ._github import (
    ScratchpadNoteDetail,
    ScratchpadNoteSummary,
    ScratchpadSaveResult,
    commit_scratchpad_note,
    delete_scratchpad_note,
    list_scratchpad_notes,
    read_scratchpad_note,
    resolve_config_repo_context,
)
from ._routes import scratchpad_router, set_scratchpad_overrides
from ._slug import (
    RAW_SCRATCHPAD_DIR,
    SECTION_DIRS,
    derive_title_from_body,
    resolve_section_dir,
    resolve_unique_slug,
    slugify_title,
    validate_note_filename,
)

__all__ = [
    "CachedScratchpadBody",
    "CachedScratchpadNote",
    "RAW_SCRATCHPAD_DIR",
    "SECTION_DIRS",
    "ScratchpadCatalogCache",
    "ScratchpadNoteDetail",
    "ScratchpadNoteSummary",
    "ScratchpadSaveResult",
    "ScratchpadSection",
    "commit_scratchpad_note",
    "delete_scratchpad_note",
    "derive_title_from_body",
    "list_scratchpad_notes",
    "read_scratchpad_note",
    "resolve_config_repo_context",
    "resolve_section_dir",
    "resolve_unique_slug",
    "scratchpad_router",
    "set_scratchpad_overrides",
    "slugify_title",
    "validate_note_filename",
]
