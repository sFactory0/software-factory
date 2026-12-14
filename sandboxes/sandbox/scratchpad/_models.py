"""Raw Note values for the Dashboard Scratchpad, held in the Factory Config Store (ADR 0095, ADR 0210).

Only Raw Notes exist. The Scratchpad Catalog Cache of ADR 0095 is retired: the list and the bodies are read
straight from the Factory Host, so there is no cached copy to refresh.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ScratchpadSection = Literal["raw"]


@dataclass(frozen=True)
class ScratchpadNoteSummary:
    """Metadata for one Raw Note under raw/."""

    filename: str
    slug: str
    path: str
    title: str
    sha: str
    size: int
    section: ScratchpadSection = "raw"


@dataclass(frozen=True)
class ScratchpadNoteDetail:
    """A full UTF-8 Raw Note."""

    filename: str
    slug: str
    path: str
    title: str
    content: str
    sha: str
    section: ScratchpadSection = "raw"


@dataclass(frozen=True)
class ScratchpadSaveResult:
    """The result of committing a new Raw Note."""

    filename: str
    slug: str
    path: str
    title: str
    sha: str
    content: str
    size: int = 0
    section: ScratchpadSection = "raw"
