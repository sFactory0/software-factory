"""Dashboard Scratchpad: Raw Notes in the Factory Config Store (ADR 0095, ADR 0211). Issue Drafts live in ``sandbox.issues``."""

from ._github import resolve_github_context
from ._models import ScratchpadNoteDetail, ScratchpadNoteSummary, ScratchpadSaveResult, ScratchpadSection
from ._notes import (
    commit_scratchpad_note,
    delete_scratchpad_note,
    list_scratchpad_notes,
    read_scratchpad_note,
)
from ._routes import scratchpad_router
from ._slug import (
    RAW_SCRATCHPAD_DIR,
    derive_title_from_body,
    resolve_section_dir,
    resolve_unique_slug,
    slugify_title,
    validate_note_filename,
)

__all__ = [
    "RAW_SCRATCHPAD_DIR",
    "ScratchpadNoteDetail",
    "ScratchpadNoteSummary",
    "ScratchpadSaveResult",
    "ScratchpadSection",
    "commit_scratchpad_note",
    "delete_scratchpad_note",
    "derive_title_from_body",
    "list_scratchpad_notes",
    "read_scratchpad_note",
    "resolve_github_context",
    "resolve_section_dir",
    "resolve_unique_slug",
    "scratchpad_router",
    "slugify_title",
    "validate_note_filename",
]
