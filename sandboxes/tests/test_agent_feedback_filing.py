"""The Agent Feedback GitHub filing client: repository validation, typed issue creation, and receipts."""

from unittest.mock import MagicMock

import pytest

from sandbox.agent_feedback import _issue_filing
from sandbox.agent_feedback._issue_filing import GitHubFailure, IssueGitHub

pytestmark = pytest.mark.slow_sandbox


def test_issue_client_sets_the_issue_user_agent_and_timeout(monkeypatch):
    captured = {}

    def recording_client(token, **kwargs):
        captured.update(token=token, **kwargs)
        return MagicMock()

    monkeypatch.setattr(_issue_filing, "GitHubClient", recording_client)
    IssueGitHub("secret-token")
    assert captured == {"token": "secret-token", "user_agent": "software-factory-issues", "timeout": 25}


def test_creation_posts_the_issue_type_and_retries_once_without_it_on_422():
    github = IssueGitHub("token")
    receipt = {"number": 10, "html_url": "https://github.com/owner/app/issues/10"}
    github.request = MagicMock(side_effect=[GitHubFailure(422, "Validation Failed"), receipt])

    assert github.create_issue("owner/app", "Title", "Body", "Bug") == receipt

    first, second = github.request.call_args_list
    assert first.args == ("POST", "/repos/owner/app/issues")
    assert first.kwargs["json"] == {"title": "Title", "body": "Body", "type": "Bug"}
    assert second.kwargs["json"] == {"title": "Title", "body": "Body"}


def test_creation_does_not_retry_other_rejections():
    github = IssueGitHub("token")
    github.request = MagicMock(side_effect=GitHubFailure(403, "Forbidden"))

    with pytest.raises(GitHubFailure):
        github.create_issue("owner/app", "Title", "Body", "Bug")
    assert github.request.call_count == 1


def test_creation_accepts_a_201_receipt(monkeypatch):
    from github_transport_support import ScriptedTransport, json_response
    from sandbox.github import GitHubClient

    transport = ScriptedTransport(
        json_response(
            {"number": 9, "html_url": "https://github.com/owner/app/issues/9"},
            status=201,
        )
    )
    monkeypatch.setattr(
        _issue_filing,
        "GitHubClient",
        lambda *args, **kwargs: GitHubClient(*args, transport=transport, **kwargs),
    )

    assert IssueGitHub("secret-token").request("POST", "/repos/owner/app/issues", json={})["number"] == 9


def test_issue_client_shares_auth_version_and_redirect_policy(monkeypatch):
    from github_transport_support import ScriptedTransport, json_response, redirect_response
    from sandbox.github import GitHubClient

    transport = ScriptedTransport(
        json_response({"login": "owner"}),
        redirect_response("https://evil.example/steal"),
    )
    monkeypatch.setattr(
        _issue_filing,
        "GitHubClient",
        lambda *args, **kwargs: GitHubClient(*args, transport=transport, **kwargs),
    )
    github = IssueGitHub("secret-token")
    assert github.request("GET", "/user") == {"login": "owner"}
    request = transport.requests[0]
    assert request.headers["Authorization"] == "Bearer secret-token"
    assert request.headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert request.headers["User-Agent"] == "software-factory-issues"
    with pytest.raises(GitHubFailure) as failure:
        github.request("GET", "/repos/owner/app")
    assert failure.value.status == 302 and failure.value.definitive is False
    assert len(transport.requests) == 2 and "secret-token" not in str(failure.value)


def test_http_rejections_become_github_failures_with_permissions_guidance(monkeypatch):
    from github_transport_support import ScriptedTransport, json_response
    from sandbox.github import GitHubClient

    transport = ScriptedTransport(json_response({"message": "Forbidden"}, status=403))
    monkeypatch.setattr(
        _issue_filing,
        "GitHubClient",
        lambda *args, **kwargs: GitHubClient(*args, transport=transport, **kwargs),
    )

    with pytest.raises(GitHubFailure) as failure:
        IssueGitHub("secret-token").request("GET", "/repos/owner/app")
    assert failure.value.status == 403
    assert str(failure.value) == "GitHub returned HTTP 403. Check repository access and Issues permissions."


@pytest.mark.parametrize("metadata", [
    {"full_name": "owner/renamed", "has_issues": True},
    {"full_name": "owner/app", "has_issues": False},
    {"full_name": "owner/app", "has_issues": True, "archived": True},
    {"full_name": "owner/app", "has_issues": True, "disabled": True},
])
def test_disabled_archived_renamed_or_issue_less_repositories_are_rejected(metadata):
    github = IssueGitHub("token")
    github.request = MagicMock(return_value=metadata)

    with pytest.raises(ValueError):
        github.validate("owner/app")


@pytest.mark.parametrize("issue", [
    {"number": 0, "html_url": "https://github.com/owner/app/issues/0"},
    {"number": "9", "html_url": "https://github.com/owner/app/issues/9"},
    {"number": 9, "html_url": "https://github.com/owner/other/issues/9"},
    {"number": 9, "html_url": "http://github.com/owner/app/issues/9"},
    {"number": 9},
])
def test_receipt_must_have_a_positive_number_and_exact_html_url(issue):
    with pytest.raises(ValueError, match="verifiable issue receipt"):
        IssueGitHub.validate_receipt("owner/app", issue)


def test_a_valid_receipt_returns_its_number_and_url():
    issue = {"number": 9, "html_url": "https://github.com/owner/app/issues/9"}
    assert IssueGitHub.validate_receipt("owner/app", issue) == issue
