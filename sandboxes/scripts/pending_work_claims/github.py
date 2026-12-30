"""GitHub access through the gh CLI, plus the validation of named items against it."""

from __future__ import annotations

from datetime import datetime
import json
import subprocess
from typing import Any

from .model import CLAIM_LABEL, GhError, Item, UsageError

ISSUE_FIELDS = "number,title,body,labels,createdAt,url,state"
PR_FIELDS = ISSUE_FIELDS + ",isDraft,baseRefName"


def _instant(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _label_names(raw: list[dict[str, Any]]) -> frozenset[str]:
    return frozenset(label["name"] for label in raw)


def _list_item(row: dict[str, Any], kind: str) -> Item:
    return Item(
        number=row["number"],
        kind=kind,
        title=row.get("title") or "",
        body=row.get("body") or "",
        labels=_label_names(row.get("labels", [])),
        created_at=_instant(row["createdAt"]),
        url=row["url"],
        state=str(row.get("state", "OPEN")).lower(),
        base=row.get("baseRefName", ""),
        is_draft=bool(row.get("isDraft", False)),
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

    def _list(self, kind: str, fields: str, *flags: str) -> list[dict[str, Any]]:
        command = ["gh", kind, "list", "--repo", self.repo, "--limit", "1000", "--json", fields, *flags]
        proc = subprocess.run(command, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise GhError(f"gh {kind} list failed: {proc.stderr.strip()}")
        return json.loads(proc.stdout)

    def open_items(self) -> list[Item]:
        issues = [_list_item(row, "issue") for row in self._list("issue", ISSUE_FIELDS, "--state", "open")]
        prs = [_list_item(row, "pr") for row in self._list("pr", PR_FIELDS, "--state", "open")]
        return issues + prs

    def items_with_claim(self) -> list[Item]:
        issues = self._list("issue", ISSUE_FIELDS, "--label", CLAIM_LABEL, "--state", "all")
        prs = self._list("pr", PR_FIELDS, "--label", CLAIM_LABEL, "--state", "all")
        return [_list_item(row, "issue") for row in issues] + [_list_item(row, "pr") for row in prs]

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
        return Item(
            number=number,
            kind="pr" if is_pr else "issue",
            title=data.get("title") or "",
            body=data.get("body") or "",
            labels=_label_names(data.get("labels", [])),
            created_at=_instant(data["created_at"]),
            url=data["html_url"],
            state=data["state"],
            base=base,
            is_draft=is_draft,
        )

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
