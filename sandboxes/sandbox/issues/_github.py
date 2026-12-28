"""Bounded GitHub integration for templates, labels, recoverable publication, and open issues."""

import base64
from urllib.parse import quote

from sandbox.github import GitHubClient, GitHubError

from ._models import IssueDraft, OpenIssue, OpenIssuePage, publication_body
from ._templates import FALLBACKS, render_template

OPEN_ISSUE_PAGE_SIZE = 5
# The GitHub Issue type each draft kind carries; a repository without issue types gets an untyped issue.
ISSUE_TYPES = {"bug": "Bug", "feature": "Feature"}
# GraphQL lists issues without pull requests and pages by cursor, so every page is a full five.
_OPEN_ISSUES_QUERY = """query($owner: String!, $name: String!, $first: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    issues(first: $first, after: $after, states: OPEN, orderBy: {field: UPDATED_AT, direction: DESC}) {
      nodes { number title updatedAt labels(first: 20) { nodes { name } } }
      pageInfo { hasNextPage endCursor }
    }
  }
}"""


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

    def templates(self, repo):
        root = f"/repos/{repo}/contents/.github/ISSUE_TEMPLATE"
        try:
            entries = self.request("GET", root)
        except GitHubFailure as exc:
            if exc.status == 404:
                return {
                    kind: ("Generic " + kind + " template", text)
                    for kind, text in FALLBACKS.items()
                }
            raise
        candidates = []
        if not isinstance(entries, list):
            entries = []
        for entry in sorted(entries, key=lambda e: e.get("name", ""))[:50]:
            name = str(entry.get("name", ""))
            if (
                entry.get("type") != "file"
                or not name.endswith((".md", ".yml", ".yaml"))
                or name in {"config.yml", "config.yaml"}
            ):
                continue
            if entry.get("size", 0) > 64000:
                continue
            file = self.request("GET", root + "/" + quote(name, safe=""))
            try:
                text = base64.b64decode(file["content"]).decode("utf-8")
                metadata, body = render_template(name, text)
            except (ValueError, KeyError, UnicodeError, TypeError):
                continue
            candidates.append(
                (metadata.lower(), f".github/ISSUE_TEMPLATE/{name}", body)
            )
        result = {}
        for kind, keywords in (
            ("bug", ("bug", "defect")),
            ("feature", ("feature", "enhancement")),
        ):
            found = next(
                (
                    (path, body)
                    for metadata, path, body in candidates
                    if any(word in metadata for word in keywords) and body
                ),
                None,
            )
            result[kind] = found or ("Generic " + kind + " template", FALLBACKS[kind])
        return result

    @staticmethod
    def issue_type(kind):
        return ISSUE_TYPES[kind]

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

    def create(self, draft: IssueDraft, issue_type):
        return self.create_issue(draft.repo, draft.title, publication_body(draft), issue_type)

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

    def open_issues(self, repo, cursor=None):
        """One page of open issues, most recently updated first. URLs are built, never trusted."""
        owner, name = repo.split("/", 1)
        data = self.request(
            "POST",
            "/graphql",
            json={
                "query": _OPEN_ISSUES_QUERY,
                "variables": {
                    "owner": owner,
                    "name": name,
                    "first": OPEN_ISSUE_PAGE_SIZE,
                    "after": cursor or None,
                },
            },
        )
        data = data if isinstance(data, dict) else {}
        repository = (data.get("data") or {}).get("repository")
        if data.get("errors") or not repository:
            raise GitHubFailure(
                502,
                "GitHub could not list this repository's open issues. Check repository access and Issues permissions.",
            )
        connection = repository["issues"]
        issues = [
            OpenIssue(
                number=node["number"],
                title=node["title"],
                updated_at=node["updatedAt"],
                url=f"https://github.com/{repo}/issues/{node['number']}",
                labels=[
                    label["name"]
                    for label in (node.get("labels") or {}).get("nodes") or []
                    if label
                ],
            )
            for node in connection.get("nodes") or []
            if node
        ]
        info = connection.get("pageInfo") or {}
        return OpenIssuePage(
            repo=repo,
            issues=issues,
            next_cursor=info.get("endCursor") if info.get("hasNextPage") else None,
        )

    def reconcile(self, draft):
        marker = f"<!-- software-factory-issue-draft:{draft.id} -->"
        matches = []
        # List actual bodies rather than relying on delayed search indexing.
        # A bounded, incomplete scan never authorizes another creation request.
        for page in range(1, 21):
            rows = self.request(
                "GET",
                f"/repos/{draft.repo}/issues",
                params={
                    "state": "all",
                    "sort": "created",
                    "direction": "desc",
                    "per_page": 100,
                    "page": page,
                },
            )
            matches.extend(
                row
                for row in rows
                if not row.get("pull_request") and marker in (row.get("body") or "")
            )
            if len(rows) < 100:
                break
        if len(matches) == 1:
            return self.validate_receipt(draft.repo, matches[0])
        return None
