"""Usage Copies: the only OpenCode and Antigravity data that leaves a Development Sandbox (ADR 0156, ADR 0169).

A Usage Copy keeps the schema and row identities of a provider database, so T3 Code's own usage reader
reads it unchanged, and keeps only the fields that reader consumes. Conversation text (prompts, replies,
tool output, summaries, diffs, titles, paths) is removed. The sandbox writes Usage Copies, the Factory Host
refuses any upload that carries more, and archive restores and imports pass through the same redaction.

The allowlists mirror the usage readers of T3 Code READER_T3_VERSION: the OpenCode message query and
parseOpenCodeMessage, the Antigravity metadata, usageCandidates and trajectory timestamp decoders, and the
session_v2 fork query. Re-derive them from the installed T3 bundle before any pin change.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import tempfile
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

FORMAT_VERSION = 1
READER_T3_VERSION = "0.1.15"

OPENCODE_MESSAGE_TABLES = ("session_message", "message")
OPENCODE_MESSAGE_KEYS = frozenset(
    {"role", "time", "model", "modelID", "providerID", "tokens", "cost", "id", "sessionID"}
)
OPENCODE_SESSION_TABLE = "session_v2"
OPENCODE_SESSION_KEYS = frozenset(
    {"id", "parent_id", "fork_session_id", "fork_boundary", "time_created", "time_updated"}
)

ANTIGRAVITY_COLUMNS: dict[str, tuple[str, ...]] = {
    "gen_metadata": ("idx", "data"),
    "steps": ("idx", "metadata"),
    "trajectory_metadata_blob": ("data",),
}
ANTIGRAVITY_TABLES = tuple(ANTIGRAVITY_COLUMNS)

# Protobuf field allowlists. A value of None keeps the field verbatim (numbers, identifiers and model
# names); a dict keeps the field as a message and filters it with that dict. Anything else is dropped.
_TIMESTAMP = {1: None, 2: None}
_USAGE = {field: None for field in (1, 2, 3, 4, 5, 7, 9, 10, 11, 12)}
_ANTIGRAVITY_SPECS: dict[str, dict[int, Any]] = {
    # gen_metadata: top field 1 is the generation; the reader reads its fields 3, 4, 9, 17, 19 and 21.
    "gen_metadata": {1: {3: None, 4: _USAGE, 9: {4: _TIMESTAMP}, 17: {2: _USAGE}, 19: None, 21: None}},
    # steps.metadata: the reader reads fields 1, 8, 9, 24 (model names in 8 and 12) and 28.
    "steps": {1: _TIMESTAMP, 8: _TIMESTAMP, 9: _USAGE, 24: {1: None, 8: None, 12: None}, 28: {2: _USAGE}},
    # trajectory_metadata_blob: only the timestamp at field 2. Workspace ownership is not read here.
    "trajectory_metadata_blob": {2: _TIMESTAMP},
}


class MalformedProtobuf(ValueError):
    """The blob is not protobuf wire format the filter can walk."""


@dataclass(frozen=True)
class _Column:
    name: str
    type: str
    notnull: bool


def _q(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _open_readonly(path: Path) -> contextlib.AbstractContextManager[sqlite3.Connection]:
    return contextlib.closing(
        sqlite3.connect(f"file:{quote(str(path.resolve()))}?mode=ro", uri=True, timeout=1.0)
    )


def _table_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )
    return [row[0] for row in rows]


def _table_columns(conn: sqlite3.Connection, table: str) -> list[_Column]:
    return [
        _Column(name=str(row[1]), type=str(row[2] or ""), notnull=bool(row[3]))
        for row in conn.execute(f"PRAGMA table_info({_q(table)})")
    ]


def _placeholder(column: _Column) -> Any:
    """The value a dropped column holds in a Usage Copy: NULL when nullable, else a typed zero value."""
    if not column.notnull:
        return None
    affinity = column.type.upper()
    if any(tag in affinity for tag in ("INT", "REAL", "FLOA", "DOUB", "NUM")):
        return 0
    return ""


def _insert_sql(table: str, names: Iterable[str]) -> str:
    columns = [_q(name) for name in names]
    marks = ", ".join("?" * (len(columns) + 1))
    return f"INSERT INTO {_q(table)}(rowid, {', '.join(columns)}) VALUES ({marks})"


# --- Antigravity protobuf ---------------------------------------------------------------------------


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        if pos >= len(buf) or shift >= 70:
            raise MalformedProtobuf("truncated varint")
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if byte < 0x80:
            return result, pos
        shift += 7


def _write_varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def filter_fields(buf: bytes, spec: dict[int, Any]) -> bytes:
    """Keep the fields named in spec, recursing into nested messages; every other field is dropped."""
    out = bytearray()
    pos = 0
    end = len(buf)
    while pos < end:
        start = pos
        key, pos = _read_varint(buf, pos)
        field, wire = key >> 3, key & 7
        if field == 0:
            raise MalformedProtobuf("field number zero")
        if wire == 2:
            length, pos = _read_varint(buf, pos)
            if pos + length > end:
                raise MalformedProtobuf("truncated length-delimited field")
            payload = buf[pos : pos + length]
            pos += length
            if field not in spec:
                continue
            child = spec[field]
            if child is None:
                out += buf[start:pos]
                continue
            try:
                nested = filter_fields(payload, child)
            except MalformedProtobuf:
                continue
            out += _write_varint(key) + _write_varint(len(nested)) + nested
            continue
        if wire == 0:
            _, pos = _read_varint(buf, pos)
        elif wire in (1, 5):
            width = 8 if wire == 1 else 4
            if pos + width > end:
                raise MalformedProtobuf("truncated fixed field")
            pos += width
        else:
            raise MalformedProtobuf("unsupported wire type")
        if field in spec:
            out += buf[start:pos]
    return bytes(out)


def redact_blob(table: str, blob: Any) -> bytes:
    """The Usage Copy form of one Antigravity blob. An unreadable blob becomes empty, never raw text."""
    if blob is None:
        return b""
    try:
        return filter_fields(bytes(blob), _ANTIGRAVITY_SPECS[table])
    except MalformedProtobuf:
        return b""


def _blob_is_minimal(table: str, blob: Any) -> bool:
    raw = b"" if blob is None else bytes(blob)
    return redact_blob(table, raw) == raw


def redact_antigravity_rows(table: str, rows: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    """Redact the blob, which is the last column, of each row read from an Antigravity table."""
    return [tuple(row[:-1]) + (redact_blob(table, row[-1]),) for row in rows]


# --- OpenCode messages and sessions -----------------------------------------------------------------


def _parse_object(data: Any) -> dict[str, Any] | None:
    if isinstance(data, (bytes, bytearray, memoryview)):
        try:
            data = bytes(data).decode("utf-8")
        except UnicodeDecodeError:
            return None
    if not isinstance(data, str):
        return None
    try:
        parsed = json.loads(data)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def redact_message(data: Any) -> str:
    """Canonical JSON holding only the message keys the usage reader parses."""
    parsed = _parse_object(data)
    kept = {} if parsed is None else {k: v for k, v in parsed.items() if k in OPENCODE_MESSAGE_KEYS}
    return json.dumps(kept, sort_keys=True, separators=(",", ":"))


def _message_is_minimal(data: Any) -> bool:
    parsed = _parse_object(data)
    return parsed is not None and set(parsed) <= OPENCODE_MESSAGE_KEYS


def _copy_message_table(source: sqlite3.Connection, target: sqlite3.Connection, table: str, names: list[str]) -> int:
    data_at = names.index("data") + 1
    select = f"SELECT rowid, {', '.join(_q(n) for n in names)} FROM {_q(table)} ORDER BY rowid"
    written = 0

    def rows() -> Iterator[list[Any]]:
        nonlocal written
        for row in source.execute(select):
            values = list(row)
            values[data_at] = redact_message(values[data_at])
            written += 1
            yield values

    target.executemany(_insert_sql(table, names), rows())
    return written


def _copy_session_table(source: sqlite3.Connection, target: sqlite3.Connection, columns: list[_Column]) -> None:
    names = [column.name for column in columns]
    fill = {c.name: _placeholder(c) for c in columns if c.name not in OPENCODE_SESSION_KEYS}
    select = f"SELECT rowid, {', '.join(_q(n) for n in names)} FROM {_q(OPENCODE_SESSION_TABLE)} ORDER BY rowid"

    def rows() -> Iterator[list[Any]]:
        for row in source.execute(select):
            values = list(row)
            for offset, name in enumerate(names, start=1):
                if name in fill:
                    values[offset] = fill[name]
            yield values

    target.executemany(_insert_sql(OPENCODE_SESSION_TABLE, names), rows())


def _copy_opencode(source: sqlite3.Connection, target: sqlite3.Connection) -> int:
    tables = source.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    for _name, sql in tables:
        target.execute(sql)
    written = 0
    for name, _sql in tables:
        columns = _table_columns(source, name)
        if name in OPENCODE_MESSAGE_TABLES and any(c.name == "data" for c in columns):
            written += _copy_message_table(source, target, name, [c.name for c in columns])
        elif name == OPENCODE_SESSION_TABLE:
            _copy_session_table(source, target, columns)
        # Every other table keeps its schema and no rows.
    for (sql,) in source.execute("SELECT sql FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL").fetchall():
        target.execute(sql)
    version = source.execute("PRAGMA user_version").fetchone()[0]
    target.execute(f"PRAGMA user_version = {int(version)}")
    return written


def redact_opencode_db(src: Path, dst: Path, *, mtime_ns: int | None = None) -> int:
    """Write the Usage Copy of the OpenCode database at src to dst and return the message rows written."""
    tmp = dst.with_name(f".{dst.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        with _open_readonly(src) as source, contextlib.closing(sqlite3.connect(tmp)) as target:
            target.execute("PRAGMA journal_mode=DELETE")
            source.execute("BEGIN")
            try:
                written = _copy_opencode(source, target)
            finally:
                source.rollback()
            target.commit()
        if mtime_ns is not None:
            os.utime(tmp, ns=(time.time_ns(), mtime_ns))
        os.replace(tmp, dst)
        return written
    finally:
        for suffix in ("", "-journal"):
            Path(f"{tmp}{suffix}").unlink(missing_ok=True)


# --- Validation: a file is a Usage Copy only when redaction would change nothing ---------------------


def opencode_copy_violations(path: Path) -> list[str]:
    violations: list[str] = []
    with _open_readonly(path) as conn:
        for name in _table_names(conn):
            columns = _table_columns(conn, name)
            if name in OPENCODE_MESSAGE_TABLES and any(c.name == "data" for c in columns):
                bad = sum(
                    1 for (data,) in conn.execute(f"SELECT data FROM {_q(name)}") if not _message_is_minimal(data)
                )
                if bad:
                    violations.append(f"{name} has {bad} message rows outside the usage allowlist")
            elif name == OPENCODE_SESSION_TABLE:
                for column in columns:
                    if column.name in OPENCODE_SESSION_KEYS:
                        continue
                    bad = conn.execute(
                        f"SELECT COUNT(*) FROM {_q(name)} WHERE {_q(column.name)} IS NOT ?",
                        (_placeholder(column),),
                    ).fetchone()[0]
                    if bad:
                        violations.append(f"{name}.{column.name} holds values outside the usage allowlist")
            else:
                rows = conn.execute(f"SELECT COUNT(*) FROM {_q(name)}").fetchone()[0]
                if rows:
                    violations.append(f"{name} holds {rows} rows; a Usage Copy keeps none")
    return violations


def antigravity_copy_violations(path: Path) -> list[str]:
    violations: list[str] = []
    with _open_readonly(path) as conn:
        for name in _table_names(conn):
            if name not in ANTIGRAVITY_COLUMNS:
                violations.append(f"{name} is not a usage table")
                continue
            names = tuple(c.name for c in _table_columns(conn, name))
            if names != ANTIGRAVITY_COLUMNS[name]:
                violations.append(f"{name} has columns {list(names)}")
                continue
            blob_column = names[-1]
            bad = sum(
                1
                for (blob,) in conn.execute(f"SELECT {_q(blob_column)} FROM {_q(name)}")
                if not _blob_is_minimal(name, blob)
            )
            if bad:
                violations.append(f"{name} has {bad} rows outside the usage allowlist")
    return violations


COPY_CHECKS = {"opencode": opencode_copy_violations, "conversation": antigravity_copy_violations}


UNREADABLE = "unreadable SQLite database"


def copy_violations(kind: str, path: Path) -> list[str]:
    """Violations of a Usage Copy file; kind is 'opencode' or 'conversation'."""
    try:
        return COPY_CHECKS[kind](path)
    except sqlite3.DatabaseError as exc:
        return [f"{UNREADABLE}: {exc}"]


def require_usage_copy(kind: str, data: bytes) -> None:
    """Raise ValueError unless the uploaded database is already a Usage Copy."""
    with tempfile.TemporaryDirectory(prefix="t3-usage-check-") as tmp:
        path = Path(tmp) / "upload.db"
        path.write_bytes(data)
        violations = copy_violations(kind, path)
    if violations:
        raise ValueError("Upload is not a T3 usage copy: " + "; ".join(violations[:3]))


# --- Clean-state record: a producer that writes a Usage Copy records it, so it is not re-checked ------

CLEAN_STATE_FILE = ".usage-copy-state.json"


def clean_signature(path: Path) -> list[int]:
    st = path.stat()
    return [FORMAT_VERSION, st.st_size, st.st_mtime_ns]


def read_clean_state(userdata_dir: Path) -> dict[str, list[int]]:
    try:
        raw = json.loads((userdata_dir / CLEAN_STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def write_clean_state(userdata_dir: Path, state: dict[str, list[int]]) -> None:
    userdata_dir.mkdir(parents=True, exist_ok=True)
    target = userdata_dir / CLEAN_STATE_FILE
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
    os.replace(tmp, target)


def record_clean(userdata_dir: Path, rel: str, path: Path) -> None:
    """Record that path, stored under rel, was just written as a Usage Copy."""
    state = read_clean_state(userdata_dir)
    state[rel] = clean_signature(path)
    write_clean_state(userdata_dir, state)


def redact_opencode_bytes(data: bytes) -> bytes:
    """Usage Copy bytes of an OpenCode database payload, for archive restores and imports."""
    with tempfile.TemporaryDirectory(prefix="t3-usage-redact-") as tmp:
        src = Path(tmp) / "source.db"
        src.write_bytes(data)
        dst = Path(tmp) / "usage-copy.db"
        redact_opencode_db(src, dst)
        return dst.read_bytes()
