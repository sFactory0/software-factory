"""Basic-authenticated Settings Export and import routes; credentials are not reachable from here."""

import json
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from sandbox._route_helpers import NO_STORE as _NO_STORE
from sandbox._route_helpers import fail as _fail
from sandbox._route_helpers import no_cache as _no_cache

from ._format import MAX_DOCUMENT_BYTES
from ._plan import InvalidFile
from ._service import SettingsTransfer

router = APIRouter(prefix="/api/settings-transfer", tags=["Settings Export"], dependencies=[Depends(_no_cache)])


class PreviewBody(BaseModel):
    document: Any = None


class ApplyBody(PreviewBody):
    sections: list[str] = Field(default_factory=list, max_length=16)


def _call(action: str, *args):
    try:
        return getattr(SettingsTransfer(), action)(*args)
    except InvalidFile as exc:
        raise _fail(422, str(exc)) from None
    except Exception:
        raise _fail(503, "Settings Export is temporarily unavailable.") from None


def _checked(document: Any) -> Any:
    if len(json.dumps(document, default=str)) > MAX_DOCUMENT_BYTES:
        raise _fail(413, "The file is too large to be a Settings Export.")
    return document


@router.get("/export")
def export_settings():
    headers = {**_NO_STORE, "Content-Disposition": 'attachment; filename="software-factory-settings.json"'}
    return JSONResponse(_call("export"), headers=headers)


@router.post("/preview")
def preview_import(body: PreviewBody):
    return _call("preview", _checked(body.document))


@router.post("/apply")
def apply_import(body: ApplyBody):
    return _call("apply", _checked(body.document), body.sections)
