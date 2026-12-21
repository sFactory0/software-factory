"""Bounded encodings of one stored value for the Factory Database browser (ADR 0229).

A row carries a short preview of each value. A detail request carries the whole value when it fits a window, or the
window at a byte offset otherwise. Every response stays within RESPONSE_BYTES, so one large JSON value cannot turn a
page into an unbounded transfer through the Vercel-hosted Dashboard.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ._policy import is_masked_column, mask_json, mask_singleton, mask_text

PREVIEW_CHARS = 200
DETAIL_WINDOW_BYTES = 64 * 1024
RESPONSE_BYTES = 256 * 1024
_HEADROOM_BYTES = 4 * 1024
_MIN_WINDOW_BYTES = 1024


@dataclass(frozen=True)
class StoredValue:
    """One value after the policy. ``text`` is the masked text, or the masked compact JSON for a ``json`` value."""

    kind: str  # null | integer | real | text | json | blob | masked
    number: int | float | None = None
    text: str | None = None
    structure: Any = None
    size: int | None = None


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def json_size(value: Any) -> int:
    """The bytes a value occupies once it is encoded in a response."""
    return len(compact_json(value).encode("utf-8"))


def _parse_structure(text: str) -> Any:
    if not text.lstrip().startswith(("{", "[")):
        return None
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    return parsed if isinstance(parsed, (dict, list)) else None


def read_value(table: str, column: str, raw: Any, record_name: str | None = None) -> StoredValue:
    """Apply the credential policy to one raw SQLite value. ``record_name`` is the singleton name of its row, if any."""
    if raw is None:
        return StoredValue("null")
    if is_masked_column(table, column):
        return StoredValue("masked")
    if isinstance(raw, int):
        return StoredValue("integer", number=raw)
    if isinstance(raw, float):
        return StoredValue("real", number=raw)
    if isinstance(raw, (bytes, bytearray)):
        # A blob is never rendered: a Factory Config Store file may hold anything, so only its size is shown.
        return StoredValue("blob", size=len(raw))
    text = str(raw)
    structure = _parse_structure(text)
    if structure is not None:
        if table == "singletons" and column == "data_json":
            masked = mask_singleton(record_name, structure)
        else:
            masked = mask_json(structure)
        serialized = compact_json(masked)
        return StoredValue("json", text=serialized, structure=masked, size=len(serialized.encode("utf-8")))
    masked_text = mask_text(text)
    return StoredValue("text", text=masked_text, size=len(masked_text.encode("utf-8")))


def preview(value: StoredValue) -> dict[str, Any]:
    """The compact form used for every cell of a table page."""
    if value.kind in ("null", "masked"):
        return {"kind": value.kind}
    if value.kind in ("integer", "real"):
        return {"kind": value.kind, "value": value.number}
    if value.kind == "blob":
        return {"kind": "blob", "bytes": value.size}
    text = value.text or ""
    return {
        "kind": value.kind,
        "value": text[:PREVIEW_CHARS],
        "bytes": value.size,
        "truncated": len(text) > PREVIEW_CHARS,
    }


def text_window(text: str, offset: int) -> tuple[str, int | None]:
    """The UTF-8 window of ``text`` at byte ``offset``, and the offset of the next window, or None at the end.

    The window shrinks until its JSON encoding fits, because escaping can grow a control character six-fold.
    """
    data = text.encode("utf-8")
    start = min(max(offset, 0), len(data))
    limit = DETAIL_WINDOW_BYTES
    while True:
        chunk = data[start : start + limit].decode("utf-8", errors="ignore")
        if json_size(chunk) <= RESPONSE_BYTES - _HEADROOM_BYTES or limit <= _MIN_WINDOW_BYTES:
            break
        limit //= 2
    end = start + len(chunk.encode("utf-8"))
    return chunk, (end if end < len(data) else None)


def detail(value: StoredValue, offset: int) -> dict[str, Any]:
    """The detail form of one value: the structure when it fits a window, otherwise a text window at ``offset``."""
    base: dict[str, Any] = {"kind": value.kind, "view": None, "bytes": value.size, "offset": 0, "next_offset": None}
    if value.kind in ("null", "masked", "blob"):
        return base
    if value.kind in ("integer", "real"):
        return {**base, "view": "value", "value": value.number}
    if value.kind == "json" and offset == 0 and (value.size or 0) <= DETAIL_WINDOW_BYTES:
        return {**base, "view": "json", "value": value.structure}
    window, next_offset = text_window(value.text or "", offset)
    return {**base, "view": "text", "text": window, "offset": offset, "next_offset": next_offset}


__all__ = [
    "DETAIL_WINDOW_BYTES",
    "PREVIEW_CHARS",
    "RESPONSE_BYTES",
    "StoredValue",
    "compact_json",
    "detail",
    "json_size",
    "preview",
    "read_value",
    "text_window",
]
