"""Raw Note reads, commits and deletes over the Factory Config Store (ADR 0095, ADR 0210)."""

from __future__ import annotations

from pathlib import Path

from sandbox.config_store import ConfigStoreHTTPError
from sandbox.factory_records import ConfigRecordStore

from ._models import ScratchpadNoteDetail, ScratchpadNoteSummary, ScratchpadSaveResult, ScratchpadSection
from ._slug import (
    FILENAME_RE,
    derive_title_from_body,
    resolve_section_dir,
    resolve_unique_slug,
    title_from_filename,
    validate_note_filename,
)

_MAX_CREATE_ATTEMPTS = 8


def list_scratchpad_notes(store: ConfigRecordStore, *, section: ScratchpadSection = "raw") -> list[ScratchpadNoteSummary]:
    """The Raw Notes under raw/, sorted by filename."""
    clean_section, directory = resolve_section_dir(section)
    notes: list[ScratchpadNoteSummary] = []
    for entry in store.list_tree():
        path = str(entry.get("path") or "")
        name = path.removeprefix(f"{directory}/")
        if not path.startswith(f"{directory}/") or "/" in name or not FILENAME_RE.match(name):
            continue
        notes.append(
            ScratchpadNoteSummary(
                section=clean_section,
                filename=name,
                slug=Path(name).stem,
                path=path,
                title=title_from_filename(name),
                sha=str(entry.get("sha") or ""),
                size=int(entry.get("size") or 0),
            )
        )
    notes.sort(key=lambda item: item.filename)
    return notes


def read_scratchpad_note(store: ConfigRecordStore, filename: str, *, section: ScratchpadSection = "raw") -> ScratchpadNoteDetail:
    """One Raw Note, decoded as UTF-8. A missing note raises FileNotFoundError."""
    clean_section, directory = resolve_section_dir(section)
    clean_name = validate_note_filename(filename)
    stored = store.read(f"{directory}/{clean_name}")
    if stored is None:
        raise FileNotFoundError(f"Scratchpad note '{directory}/{clean_name}' was not found.")
    return ScratchpadNoteDetail(
        section=clean_section,
        filename=clean_name,
        slug=Path(clean_name).stem,
        path=stored.path,
        title=title_from_filename(clean_name),
        content=stored.content.decode("utf-8"),
        sha=stored.sha,
    )


def commit_scratchpad_note(
    store: ConfigRecordStore,
    *,
    title: str,
    content: str,
    section: ScratchpadSection = "raw",
) -> ScratchpadSaveResult:
    """Store a verbatim Raw Note under a unique filename, creating it only if the name is free."""
    clean_section, directory = resolve_section_dir(section)
    if not content or not content.strip():
        raise ValueError("Raw note content cannot be empty.")
    clean_title = " ".join((title or "").strip().splitlines()).strip() or derive_title_from_body(content)
    encoded = content.encode("utf-8")
    taken: set[str] = set()
    for attempt in range(_MAX_CREATE_ATTEMPTS):
        existing = {note.filename for note in list_scratchpad_notes(store, section=clean_section)}
        slug, filename = resolve_unique_slug(clean_title, existing | taken)
        try:
            stored = store.write(f"{directory}/{filename}", encoded, f"Add Raw Note {filename}")
        except ConfigStoreHTTPError as error:
            if error.creation_collision and attempt < _MAX_CREATE_ATTEMPTS - 1:
                taken.add(filename)
                continue
            raise
        return ScratchpadSaveResult(
            section=clean_section,
            filename=filename,
            slug=slug,
            path=stored.path,
            title=clean_title,
            sha=stored.sha,
            content=content,
            size=stored.size or len(encoded),
        )
    raise RuntimeError(f"Could not resolve a unique filename for {clean_section} note '{clean_title}'.")


def delete_scratchpad_note(store: ConfigRecordStore, *, filename: str, section: ScratchpadSection = "raw") -> str:
    """Delete one Raw Note and return its path. A changed note between read and delete is refused, not overwritten."""
    _, directory = resolve_section_dir(section)
    clean_name = validate_note_filename(filename)
    rel_path = f"{directory}/{clean_name}"
    stored = store.read(rel_path)
    if stored is None:
        raise FileNotFoundError(f"Scratchpad note '{clean_name}' not found in {rel_path}.")
    store.delete(rel_path, stored.sha, f"Delete Raw Note {clean_name}")
    return rel_path
