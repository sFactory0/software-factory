"""Authenticated issue endpoints. Draft reads never call GitHub; the open-issue list is live."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from ._github import GitHubFailure
from ._models import DraftConflict, DraftFields, IssueDraft, OpenIssuePage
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
        from sandbox.writing_model import WritingModelUnavailable

        if isinstance(exc, WritingModelUnavailable):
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


# Registered before "/{draft_id}" so the literal path wins.
@issue_router.get("/open", response_model=OpenIssuePage)
def list_open_issues(
    response: Response,
    repo: str = Query(min_length=3, max_length=150),
    cursor: str | None = Query(default=None, max_length=200),
    backend: IssueService = Depends(service),
):
    """One page of a repository's published open issues, for the Scratchpad (ADR 0123)."""
    response.headers["Cache-Control"] = "no-store"
    return invoke(backend.open_issues, repo, cursor)


@issue_router.get("/open/cached", response_model=OpenIssuePage)
def list_saved_open_issues(
    response: Response,
    repo: str = Query(min_length=3, max_length=150),
    cursor: str | None = Query(default=None, max_length=200),
    backend: IssueService = Depends(service),
):
    """The last saved page. A cache miss makes no GitHub request (ADR 0199)."""
    response.headers["Cache-Control"] = "no-store"
    return invoke(backend.saved_open_issues, repo, cursor)


@issue_router.post("/open/refresh", response_model=OpenIssuePage)
def refresh_open_issues(
    repo: str = Query(min_length=3, max_length=150),
    cursor: str | None = Query(default=None, max_length=200),
    backend: IssueService = Depends(service),
):
    """Explicit operator refresh of one page, retaining the previous page on failure."""
    return invoke(backend.refresh_open_issues, repo, cursor)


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
