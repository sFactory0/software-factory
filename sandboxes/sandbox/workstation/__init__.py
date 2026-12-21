"""Workstation Context: where an agent runs, its isolation, parent, and capabilities."""

from ._context import ELASTIC_BURST, KIND_LABELS, KINDS, Resources, WorkstationContext, detect
from ._inject import (
    CONTEXT_JSON_PATH,
    CONTEXT_MARKDOWN_PATH,
    append_context,
    context_files,
    context_markdown,
    opencode_settings,
)

__all__ = [
    "CONTEXT_JSON_PATH",
    "CONTEXT_MARKDOWN_PATH",
    "ELASTIC_BURST",
    "KIND_LABELS",
    "KINDS",
    "Resources",
    "WorkstationContext",
    "append_context",
    "context_files",
    "context_markdown",
    "detect",
    "opencode_settings",
]
