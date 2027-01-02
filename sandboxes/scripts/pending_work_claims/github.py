"""GitHub access through the gh CLI, plus the validation of named items against it."""

from __future__ import annotations

from datetime import datetime
import json
import subprocess
from typing import Any

from .model import CLAIM_LABEL, GhError, Item, UsageError


def _instant(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _label_names(raw: list[dict[str, Any]]) -> frozenset[str]:
    return frozenset(label["name"] for label in raw)


def _rest_item(
    row: dict[str, Any],
    *,
    kind: str,
    base: str = "",
    is_draft: bool = False,
) -> Item:
    return Item(
        number=row["number"],
        kind=kind,
        title=row.get("title") or "",
        body=row.get("body") or "",
        labels=_label_names(row.get("labels", [])),
        created_at=_instant(row["created_at"]),
        url=row["html_url"],
        state=str(row.get("state", "open")).lower(),
        base=base,
        is_draft=is_draft,
    )


class GhClient:
    """GitHub access through the gh CLI. Tests substitute an in-memory fake with the same methods."""

    def __init__(self, repo: str) -> None:
        self.repo = repo

    def _api(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        missing_ok: bool = False,
        paginate: bool = False,
    ) -> Any:
        command = ["gh", "api", "-X", method]
        if paginate:
            command += ["--paginate", "--slurp"]
        if body is not None:
            command += ["--input", "-", "-H", "Content-Type: application/json"]
        command.append(path)
        proc = subprocess.run(
            command,
            input=None if body is None else json.dumps(body),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            if missing_ok and "HTTP 404" in proc.stderr:
                return None
            raise GhError(f"{method} {path} failed: {proc.stderr.strip() or proc.returncode}")
        data = json.loads(proc.stdout) if proc.stdout.strip() else None
        if paginate:
            return [row for page in data or [] for row in page]
        return data

    def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run one GitHub GraphQL query via ``gh api graphql`` and return its ``data`` mapping."""
        payload = {"query": query, "variables": variables or {}}
        proc = subprocess.run(
            ["gh", "api", "graphql", "--input", "-", "-H", "Content-Type: application/json"],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise GhError(f"graphql query failed: {proc.stderr.strip() or proc.returncode}")
        try:
            envelope = json.loads(proc.stdout) if proc.stdout.strip() else {}
        except ValueError as error:
            raise GhError(f"graphql returned invalid JSON: {error}") from error
        if not isinstance(envelope, dict):
            raise GhError("graphql returned non-object payload")
        errors = envelope.get("errors")
        if errors:
            raise GhError(f"graphql query returned errors: {errors}")
        data = envelope.get("data")
        if not isinstance(data, dict):
            raise GhError("graphql response missing data object")
        return data

    def open_items(self) -> list[Item]:
        issue_rows = self._api("GET", f"repos/{self.repo}/issues?state=open&per_page=100", paginate=True) or []
        issues = [_rest_item(row, kind="issue") for row in issue_rows if "pull_request" not in row]
        pr_rows = self._api("GET", f"repos/{self.repo}/pulls?state=open&per_page=100", paginate=True) or []
        prs = [
            _rest_item(
                row,
                kind="pr",
                base=(row.get("base") or {}).get("ref") or "",
                is_draft=bool(row.get("draft", False)),
            )
            for row in pr_rows
        ]
        return issues + prs

    def items_with_claim(self) -> list[Item]:
        rows = self._api(
            "GET",
            f"repos/{self.repo}/issues?state=all&labels={CLAIM_LABEL}&per_page=100",
            paginate=True,
        ) or []
        return [
            _rest_item(row, kind="pr" if "pull_request" in row else "issue")
            for row in rows
        ]

    def get_item(self, number: int) -> Item | None:
        data = self._api("GET", f"repos/{self.repo}/issues/{number}", missing_ok=True)
        if data is None:
            return None
        is_pr = "pull_request" in data
        base = ""
        is_draft = False
        if is_pr:
            pr_data = self._api("GET", f"repos/{self.repo}/pulls/{number}", missing_ok=True)
            if pr_data is None:
                return None
            base = (pr_data.get("base") or {}).get("ref") or ""
            is_draft = bool(pr_data.get("draft", False))
        return _rest_item(data, kind="pr" if is_pr else "issue", base=base, is_draft=is_draft)

    def comments(self, number: int) -> list[tuple[int, str]]:
        rows = self._api("GET", f"repos/{self.repo}/issues/{number}/comments", paginate=True) or []
        return [(row["id"], row.get("body") or "") for row in rows]

    def add_label(self, number: int, label: str) -> None:
        self._api("POST", f"repos/{self.repo}/issues/{number}/labels", {"labels": [label]})

    def remove_label(self, number: int, label: str) -> None:
        self._api("DELETE", f"repos/{self.repo}/issues/{number}/labels/{label}", missing_ok=True)

    def post_comment(self, number: int, body: str) -> int:
        return self._api("POST", f"repos/{self.repo}/issues/{number}/comments", {"body": body})["id"]

    def delete_comment(self, comment_id: int) -> None:
        self._api("DELETE", f"repos/{self.repo}/issues/comments/{comment_id}", missing_ok=True)


def check_named(gh: GhClient, issues: tuple[int, ...], prs: tuple[int, ...]) -> None:
    """Refuse the whole request, with nothing changed, when an ID is missing or of the wrong type."""
    names = {"issue": "an issue", "pr": "a pull request"}
    problems = []
    for number, kind in [(n, "issue") for n in issues] + [(n, "pr") for n in prs]:
        item = gh.get_item(number)
        if item is None:
            problems.append(f"#{number} not found")
        elif item.kind != kind:
            problems.append(f"#{number} is {names[item.kind]}, not {names[kind]}")
    if problems:
        raise UsageError("refused, nothing changed: " + "; ".join(problems))
