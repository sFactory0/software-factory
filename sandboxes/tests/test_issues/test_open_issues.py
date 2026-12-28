"""Open published issues for Scratchpad selection (ADR 0123): GraphQL paging and the live route."""

from unittest.mock import MagicMock

import pytest

from sandbox.issues._github import OPEN_ISSUE_PAGE_SIZE, GitHubFailure, IssueGitHub
from sandbox.issues._models import OpenIssue, OpenIssuePage

pytestmark = pytest.mark.slow_sandbox


def _graphql(nodes, has_next=False, cursor="Y3Vyc29yOjU="):
    return {"data": {"repository": {"issues": {
        "nodes": nodes, "pageInfo": {"hasNextPage": has_next, "endCursor": cursor}}}}}


def _node(number, title="Fix it", labels=("bug",), updated="2026-11-30T10:00:00Z"):
    return {"number": number, "title": title, "updatedAt": updated,
            "labels": {"nodes": [{"name": name} for name in labels]}}


def test_lists_five_open_issues_newest_first_and_builds_urls_itself():
    github = IssueGitHub("token")
    github.request = MagicMock(return_value=_graphql([_node(12), _node(9, labels=())], has_next=True))
    page = github.open_issues("owner/app")
    method, path = github.request.call_args.args
    payload = github.request.call_args.kwargs["json"]
    assert (method, path) == ("POST", "/graphql")
    assert payload["variables"] == {"owner": "owner", "name": "app", "first": OPEN_ISSUE_PAGE_SIZE, "after": None}
    assert OPEN_ISSUE_PAGE_SIZE == 5
    assert "states: OPEN" in payload["query"] and "UPDATED_AT, direction: DESC" in payload["query"]
    assert page.next_cursor == "Y3Vyc29yOjU="
    assert page.issues[0] == OpenIssue(number=12, title="Fix it", url="https://github.com/owner/app/issues/12",
                                       labels=["bug"], updated_at="2026-11-30T10:00:00Z")
    assert page.issues[1].labels == []


def test_load_more_passes_the_cursor_and_the_last_page_has_none():
    github = IssueGitHub("token")
    github.request = MagicMock(return_value=_graphql([_node(3)], has_next=False))
    page = github.open_issues("owner/app", "Y3Vyc29yOjU=")
    assert github.request.call_args.kwargs["json"]["variables"]["after"] == "Y3Vyc29yOjU="
    assert page.next_cursor is None


@pytest.mark.parametrize("response", [
    {"data": {"repository": None}, "errors": [{"type": "NOT_FOUND"}]},
    {"errors": [{"message": "Bad credentials"}]},
    [],
])
def test_graphql_errors_and_missing_repositories_fail_clearly(response):
    github = IssueGitHub("token")
    github.request = MagicMock(return_value=response)
    with pytest.raises(GitHubFailure, match="could not list"):
        github.open_issues("owner/app")


def test_route_returns_a_live_page_for_a_catalog_repository(setup):
    _store, _backend, github, _refine, client = setup
    github.open_issues.return_value = OpenIssuePage(repo="owner/app", next_cursor="next", issues=[
        OpenIssue(number=7, title="Crash", url="https://github.com/owner/app/issues/7", updated_at="2026-11-30")])
    response = client.get("/api/scratchpad/issues/open", params={"repo": "OWNER/APP", "cursor": "abc"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["issues"][0]["number"] == 7 and response.json()["next_cursor"] == "next"
    github.open_issues.assert_called_once_with("owner/app", "abc")


def test_route_rejects_repositories_outside_the_catalog_or_organization(setup):
    _store, _backend, github, _refine, client = setup
    assert client.get("/api/scratchpad/issues/open", params={"repo": "owner/missing"}).status_code == 400
    assert client.get("/api/scratchpad/issues/open", params={"repo": "stranger/app"}).status_code == 400
    assert client.get("/api/scratchpad/issues/open").status_code == 422
    github.open_issues.assert_not_called()


def test_route_reports_github_failures_without_touching_drafts(setup):
    store, _backend, github, _refine, client = setup
    github.open_issues.side_effect = GitHubFailure(502, "GitHub could not list this repository's open issues.")
    response = client.get("/api/scratchpad/issues/open", params={"repo": "owner/app"})
    assert response.status_code == 502 and "could not list" in response.json()["detail"]
    assert store.list_issue_drafts() == []


def test_cached_route_does_not_call_github_and_refresh_saves_one_page(setup):
    _store, _backend, github, _refine, client = setup
    github.open_issues.return_value = OpenIssuePage(repo="owner/app", next_cursor=None, issues=[
        OpenIssue(number=7, title="Crash", url="https://github.com/owner/app/issues/7", updated_at="2026-11-30")])

    empty = client.get("/api/scratchpad/issues/open/cached", params={"repo": "owner/app"})
    assert empty.status_code == 200
    assert empty.json()["available"] is False and empty.json()["issues"] == []
    github.open_issues.assert_not_called()

    refreshed = client.post("/api/scratchpad/issues/open/refresh", params={"repo": "owner/app"})
    assert refreshed.status_code == 200
    assert refreshed.json()["available"] is True
    assert refreshed.json()["issues"][0]["number"] == 7
    assert refreshed.json()["refreshed_at"]
    github.open_issues.assert_called_once_with("owner/app", None)

    cached = client.get("/api/scratchpad/issues/open/cached", params={"repo": "owner/app"})
    assert cached.status_code == 200
    assert cached.json()["available"] is True
    assert cached.json()["issues"][0]["number"] == 7
    github.open_issues.assert_called_once_with("owner/app", None)


def test_refresh_failure_keeps_the_saved_page_and_reports_the_error(setup):
    _store, _backend, github, _refine, client = setup
    github.open_issues.return_value = OpenIssuePage(repo="owner/app", next_cursor=None, issues=[
        OpenIssue(number=7, title="Crash", url="https://github.com/owner/app/issues/7", updated_at="2026-11-30")])
    first = client.post("/api/scratchpad/issues/open/refresh", params={"repo": "owner/app"})
    assert first.status_code == 200

    github.open_issues.side_effect = GitHubFailure(502, "GitHub could not list this repository's open issues.")
    failed = client.post("/api/scratchpad/issues/open/refresh", params={"repo": "owner/app"})
    assert failed.status_code == 200
    assert failed.json()["available"] is True
    assert failed.json()["issues"][0]["number"] == 7
    assert "could not list" in failed.json()["error"]
    cached = client.get("/api/scratchpad/issues/open/cached", params={"repo": "owner/app"})
    assert cached.json()["issues"][0]["number"] == 7
