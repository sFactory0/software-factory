"""The Factory Dashboard's Database routes: read-only, Dashboard login only, and bounded (ADR 0229).

The parent router already requires the Dashboard login, and sandbox credentials and host grants are refused on these
paths (``sandbox/_auth.py``), so a Development Sandbox cannot read factory.db through them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response

from sandbox._route_helpers import no_cache

from . import _browse
from ._browse import ROW_LIMIT, UnknownColumn, UnknownRow, UnknownTable

router = APIRouter(prefix="/api/factory-database", tags=["factory-database"])


def _database():
    from sandbox.apps._store import get_default_store

    return get_default_store().database


def _answer(response: Response, call: Callable[[Any], dict[str, Any]]) -> dict[str, Any]:
    no_cache(response)
    try:
        return call(_database())
    except UnknownTable:
        raise HTTPException(404, "No such table in factory.db.") from None
    except UnknownColumn:
        raise HTTPException(404, "No such column in this table.") from None
    except UnknownRow:
        raise HTTPException(404, "No such row in this table.") from None


@router.get("")
def factory_database_overview(response: Response) -> dict[str, Any]:
    return _answer(response, _browse.overview)


@router.get("/tables/{table}")
def factory_database_table(
    table: str,
    response: Response,
    offset: int = Query(0, ge=0),
    limit: int = Query(ROW_LIMIT, ge=1, le=ROW_LIMIT),
) -> dict[str, Any]:
    return _answer(response, lambda database: _browse.table_page(database, table, offset=offset, limit=limit))


@router.get("/tables/{table}/rows/{rowid}/cells/{column}")
def factory_database_cell(
    table: str,
    rowid: int,
    column: str,
    response: Response,
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    return _answer(
        response,
        lambda database: _browse.cell_detail(database, table, rowid, column, offset=offset),
    )
