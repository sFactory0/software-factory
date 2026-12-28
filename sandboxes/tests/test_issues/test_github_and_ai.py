"""Real GitHub payload construction and template normalization (Writing Model tests: test_writing_model)."""

import base64
from unittest.mock import MagicMock

import pytest

from sandbox.issues._github import GitHubFailure, IssueGitHub

pytestmark = pytest.mark.slow_sandbox


def test_markdown_and_issue_form_templates_and_fallbacks():
    github = IssueGitHub("token")
    files = {
        "bug_report.md": "---\nname: Bug report\nlabels: bug\n---\n## Actual result\nDescribe the error.",
        "feature.yml": "name: Feature\ndescription: Request\nbody:\n  - type: textarea\n    attributes:\n      label: Proposed outcome\n      description: What do you need?\n  - type: dropdown\n    attributes:\n      label: Platform\n      options: [Web, Mobile]",
    }

    def request(_method, path, **_kwargs):
        if path.endswith("ISSUE_TEMPLATE"):
            return [{"name": name, "type": "file"} for name in files]
        return {"content": base64.b64encode(files[path.rsplit("/", 1)[1]].encode()).decode()}

    github.request = MagicMock(side_effect=request)
    templates = github.templates("owner/app")
    assert templates["bug"][1] == "## Actual result\nDescribe the error."
    assert "## Proposed outcome" in templates["feature"][1]
    assert "Available choices (do not assume an answer)" in templates["feature"][1]
    github.request.side_effect = GitHubFailure(404, "Missing")
    assert "Reproduction Steps" in github.templates("owner/app")["bug"][1]


def test_creation_sets_the_kind_as_the_issue_type_and_sends_the_reviewed_payload(improved):
    github = IssueGitHub("token")
    assert github.issue_type("bug") == "Bug"
    assert github.issue_type("feature") == "Feature"
    github.request = MagicMock(return_value={"number": 9, "html_url": "https://github.com/owner/app/issues/9"})
    assert github.create(improved, "Bug")["number"] == 9
    payload = github.request.call_args.kwargs["json"]
    assert payload["title"] == improved.title
    assert payload["body"].startswith(improved.body)
    assert "Unknown / not confirmed" in payload["body"]
    assert payload["type"] == "Bug"
    assert "labels" not in payload
    assert f"software-factory-issue-draft:{improved.id}" in payload["body"]


def test_creation_retries_once_without_a_type_when_github_rejects_it(improved):
    github = IssueGitHub("token")
    receipt = {"number": 10, "html_url": "https://github.com/owner/app/issues/10"}
    github.request = MagicMock(side_effect=[GitHubFailure(422, "Validation Failed"), receipt])
    assert github.create(improved, "Bug")["number"] == 10
    first, second = github.request.call_args_list
    assert first.kwargs["json"]["type"] == "Bug"
    assert "type" not in second.kwargs["json"]


def test_creation_does_not_retry_other_rejections(improved):
    github = IssueGitHub("token")
    github.request = MagicMock(side_effect=GitHubFailure(403, "Forbidden"))
    with pytest.raises(GitHubFailure):
        github.create(improved, "Bug")
    assert github.request.call_count == 1


def test_reconcile_reads_paginated_bodies_without_search_index(improved):
    github = IssueGitHub("token")
    first = [{"number": n, "body": "unrelated"} for n in range(1, 101)]
    target = {"number": 102, "body": f"<!-- software-factory-issue-draft:{improved.id} -->",
              "html_url": "https://github.com/owner/app/issues/102"}
    github.request = MagicMock(side_effect=[first, [target]])
    assert github.reconcile(improved)["number"] == 102
    assert github.request.call_args.kwargs["params"]["page"] == 2
    github.request.side_effect = [[target, {**target, "number": 103}]]
    assert github.reconcile(improved) is None


def test_disabled_archived_or_renamed_repositories_are_rejected():
    github = IssueGitHub("token")
    for metadata in ({"full_name": "owner/app", "has_issues": False},
                     {"full_name": "owner/app", "has_issues": True, "archived": True},
                     {"full_name": "owner/renamed", "has_issues": True}):
        github.request = MagicMock(return_value=metadata)
        with pytest.raises(ValueError):
            github.validate("owner/app")


def test_issue_client_shares_auth_version_and_redirect_policy(monkeypatch):
    from github_transport_support import ScriptedTransport, json_response, redirect_response
    from sandbox.github import GitHubClient
    from sandbox.issues import _github as issue_github

    transport = ScriptedTransport(
        json_response({"login": "owner"}),
        redirect_response("https://evil.example/steal"),
    )
    monkeypatch.setattr(
        issue_github,
        "GitHubClient",
        lambda *args, **kwargs: GitHubClient(*args, transport=transport, **kwargs),
    )
    github = IssueGitHub("secret-token")
    assert github.request("GET", "/user") == {"login": "owner"}
    request = transport.requests[0]
    assert request.headers["Authorization"] == "Bearer secret-token"
    assert request.headers["X-GitHub-Api-Version"] == "2022-11-28"
    with pytest.raises(GitHubFailure) as failure:
        github.request("GET", "/repos/owner/app")
    assert failure.value.status == 302 and failure.value.definitive is False
    assert len(transport.requests) == 2 and "secret-token" not in str(failure.value)


def test_issue_creation_accepts_a_201_receipt(monkeypatch):
    from github_transport_support import ScriptedTransport, json_response
    from sandbox.github import GitHubClient
    from sandbox.issues import _github as issue_github

    transport = ScriptedTransport(
        json_response(
            {"number": 9, "html_url": "https://github.com/owner/app/issues/9"},
            status=201,
        )
    )
    monkeypatch.setattr(
        issue_github,
        "GitHubClient",
        lambda *args, **kwargs: GitHubClient(*args, transport=transport, **kwargs),
    )
    assert IssueGitHub("secret-token").request("POST", "/repos/owner/app/issues", json={})["number"] == 9
