"""Bounded GitHub issue filing for Agent Feedback: validate a repository and create one typed issue."""

from __future__ import annotations

from sandbox.github import GitHubClient, GitHubError


class GitHubFailure(GitHubError):
    """An HTTP rejection, distinguished from an uncertain transport outcome."""

    def __init__(self, status, message):
        super().__init__(message, status=status)


class IssueGitHub:
    """Credentials stay server-side; never follow API-provided download URLs."""

    def __init__(self, token):
        self.token = token
        self._client = GitHubClient(
            token,
            user_agent="software-factory-issues",
            timeout=25,
        )

    def request(self, method, path, **kwargs):
        try:
            response = self._client.request(
                method, path, accepted=tuple(range(200, 300)), **kwargs
            )
        except GitHubError as error:
            if error.status is None:
                raise
            raise GitHubFailure(
                error.status,
                f"GitHub returned HTTP {error.status}. Check repository access and Issues permissions.",
            ) from None
        return response.json()

    def validate(self, repo):
        metadata = self.request("GET", f"/repos/{repo}")
        if str(metadata.get("full_name", "")).lower() != repo.lower():
            raise ValueError(
                "Repository identity changed. Refresh the Repository Catalog and reselect it."
            )
        if (
            not metadata.get("has_issues")
            or metadata.get("archived")
            or metadata.get("disabled")
        ):
            raise ValueError("Issues are unavailable for this repository")

    def create_issue(self, repo, title, body, issue_type):
        """Create one issue with its Issue type. GitHub rejects a type the repository cannot carry with HTTP 422
        and creates nothing, so the same request goes once more without the type."""
        payload = {"title": title, "body": body}
        try:
            result = self.request("POST", f"/repos/{repo}/issues", json={**payload, "type": issue_type})
        except GitHubFailure as failure:
            if failure.status != 422:
                raise
            result = self.request("POST", f"/repos/{repo}/issues", json=payload)
        return self.validate_receipt(repo, result)

    @staticmethod
    def validate_receipt(repo, issue):
        number = issue.get("number")
        if (
            not isinstance(number, int)
            or number < 1
            or str(issue.get("html_url", "")).lower()
            != f"https://github.com/{repo}/issues/{number}".lower()
        ):
            raise ValueError("GitHub did not return a verifiable issue receipt")
        return {"number": number, "html_url": issue["html_url"]}
