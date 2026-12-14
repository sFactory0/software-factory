"""FastAPI REST router for Dashboard Scratchpad Raw Notes, held in the Factory Config Store (ADR 0095, ADR 0210)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from sandbox.config_store import ConfigStoreError, ConfigStoreHTTPError
from sandbox.factory_records import ConfigRecordStore, default_config_record_store

from ._models import ScratchpadNoteDetail, ScratchpadNoteSummary, ScratchpadSaveResult, ScratchpadSection
from ._notes import commit_scratchpad_note, delete_scratchpad_note, list_scratchpad_notes, read_scratchpad_note
from ._slug import RAW_SCRATCHPAD_DIR, derive_title_from_body

logger = logging.getLogger(__name__)

scratchpad_router = APIRouter(prefix="/api/scratchpad", tags=["scratchpad"])


class ScratchpadSaveRequest(BaseModel):
    """Request body for committing a verbatim Raw Note."""

    title: str = ""
    content: str
    section: ScratchpadSection = "raw"
    mode: Literal["raw"] | None = None


class ScratchpadNoteSummaryView(BaseModel):
    """Serializable Raw Note summary entry."""

    section: ScratchpadSection = "raw"
    filename: str
    slug: str
    path: str
    title: str
    sha: str
    size: int


class ScratchpadNoteListResponse(BaseModel):
    """The Raw Notes under raw/, read from the Factory Config Store."""

    raw_directory: str = RAW_SCRATCHPAD_DIR
    raw: list[ScratchpadNoteSummaryView] = Field(default_factory=list)


class ScratchpadNoteDetailView(BaseModel):
    """Full UTF-8 note payload."""

    section: ScratchpadSection = "raw"
    filename: str
    slug: str
    path: str
    title: str
    content: str
    sha: str


class ScratchpadSaveResponse(BaseModel):
    """Response payload returned after committing a Raw Note."""

    section: ScratchpadSection = "raw"
    filename: str
    slug: str
    path: str
    title: str
    sha: str
    content: str
    size: int = 0


def _store() -> ConfigRecordStore:
    return default_config_record_store()


def _summary_view(note: ScratchpadNoteSummary) -> ScratchpadNoteSummaryView:
    return ScratchpadNoteSummaryView(
        section=note.section,
        filename=note.filename,
        slug=note.slug,
        path=note.path,
        title=note.title,
        sha=note.sha,
        size=note.size,
    )


def _storage_error(exc: Exception) -> HTTPException:
    """A conflict is 409, a Factory Config Store failure is 502, and anything else is a bad request."""
    if isinstance(exc, ConfigStoreHTTPError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Raw Note changed.")
    if isinstance(exc, ConfigStoreError):
        logger.error("Factory Config Store failed for a Raw Note: %s", exc)
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The Factory Config Store could not be used.")
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@scratchpad_router.get("/notes", response_model=ScratchpadNoteListResponse)
def get_scratchpad_notes(response: Response) -> ScratchpadNoteListResponse:
    """Lists the Raw Notes straight from the Factory Host; there is no cache to refresh."""
    response.headers["Cache-Control"] = "no-store"
    try:
        notes = list_scratchpad_notes(_store())
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _storage_error(exc) from None
    return ScratchpadNoteListResponse(raw=[_summary_view(note) for note in notes])


@scratchpad_router.get("/notes/{filename}", response_model=ScratchpadNoteDetailView)
def get_scratchpad_note(
    filename: str,
    section: ScratchpadSection = Query("raw", description="Scratchpad section (only 'raw')"),
) -> ScratchpadNoteDetailView:
    """Reads one Raw Note from the Factory Config Store."""
    try:
        note: ScratchpadNoteDetail = read_scratchpad_note(_store(), filename, section=section)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _storage_error(exc) from None
    return ScratchpadNoteDetailView(
        section=note.section,
        filename=note.filename,
        slug=note.slug,
        path=note.path,
        title=note.title,
        content=note.content,
        sha=note.sha,
    )


@scratchpad_router.post("/notes", response_model=ScratchpadSaveResponse, status_code=status.HTTP_201_CREATED)
def post_scratchpad_note(payload: ScratchpadSaveRequest) -> ScratchpadSaveResponse:
    """Commits a verbatim Raw Note to the Factory Config Store."""
    if not (payload.content or "").strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Note content cannot be empty.")
    raw_title = " ".join((payload.title or "").strip().splitlines()).strip() or derive_title_from_body(payload.content)
    try:
        saved: ScratchpadSaveResult = commit_scratchpad_note(
            _store(), title=raw_title, content=payload.content, section=payload.section
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _storage_error(exc) from None
    return ScratchpadSaveResponse(
        section=saved.section,
        filename=saved.filename,
        slug=saved.slug,
        path=saved.path,
        title=saved.title,
        sha=saved.sha,
        content=saved.content,
        size=saved.size,
    )


@scratchpad_router.delete("/notes/{filename}")
def delete_scratchpad_note_route(
    filename: str,
    section: ScratchpadSection = Query("raw", description="Scratchpad section (only 'raw')"),
) -> dict[str, Any]:
    """Deletes one Raw Note from the Factory Config Store."""
    try:
        deleted_path = delete_scratchpad_note(_store(), filename=filename, section=section)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _storage_error(exc) from None
    return {
        "section": section,
        "filename": Path(deleted_path).name,
        "path": deleted_path,
        "deleted": True,
    }
