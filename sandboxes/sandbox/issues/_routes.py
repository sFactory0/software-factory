"""Authenticated issue drafting endpoints; ordinary reads never call GitHub."""

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from ._github import GitHubFailure
from ._models import DraftConflict, DraftFields, IssueDraft
from ._service import IssueService, get_issue_service

issue_router = APIRouter(prefix="/api/scratchpad/issues", tags=["issue-drafts"])


class Revision(BaseModel):
    version: int = Field(ge=1)


class SaveDraft(Revision):
    fields: DraftFields


def invoke(operation, *args):
    try:
        return operation(*args)
    except DraftConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, "Issue Draft not found") from exc
    except GitHubFailure as exc:
        raise HTTPException(502, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        from sandbox.scratchpad import ScratchpadModelUnavailable

        if isinstance(exc, ScratchpadModelUnavailable):
            raise HTTPException(502, str(exc)) from exc
        raise HTTPException(502, "The operation could not complete. Saved content is preserved; reload to check its status.") from exc


def service():
    return invoke(get_issue_service)


@issue_router.get("", response_model=list[IssueDraft])
def list_drafts(response: Response, backend: IssueService = Depends(service)):
    response.headers["Cache-Control"] = "no-store"
    return invoke(backend.list)


@issue_router.post("", response_model=IssueDraft, status_code=201)
def create_draft(fields: DraftFields, backend: IssueService = Depends(service)):
    return invoke(backend.create, fields.model_dump())


@issue_router.get("/{draft_id}", response_model=IssueDraft)
def get_draft(draft_id: str, response: Response, backend: IssueService = Depends(service)):
    response.headers["Cache-Control"] = "no-store"
    return invoke(backend.get, draft_id)


@issue_router.post("/{draft_id}/save", response_model=IssueDraft)
def save_draft(draft_id: str, payload: SaveDraft, backend: IssueService = Depends(service)):
    return invoke(backend.save, draft_id, payload.version, payload.fields.model_dump())


@issue_router.post("/{draft_id}/improve", response_model=IssueDraft)
def improve_draft(draft_id: str, payload: Revision, backend: IssueService = Depends(service)):
    return invoke(backend.improve, draft_id, payload.version)


@issue_router.post("/{draft_id}/publish", response_model=IssueDraft)
def publish_draft(draft_id: str, payload: Revision, backend: IssueService = Depends(service)):
    return invoke(backend.publish, draft_id, payload.version)


@issue_router.post("/{draft_id}/reconcile", response_model=IssueDraft)
def reconcile_draft(draft_id: str, backend: IssueService = Depends(service)):
    return invoke(backend.reconcile, draft_id)


@issue_router.post("/{draft_id}/discard", response_model=IssueDraft)
def discard_draft(draft_id: str, payload: Revision, backend: IssueService = Depends(service)):
    return invoke(backend.discard, draft_id, payload.version)
