"""One-off migration of existing Agent Feedback report rows to GitHub issues, then drop the old tables.

Run without ``--apply`` for a dry-run count. With ``--apply`` the script reads the rows, creates or reconciles
one GitHub issue per report with a hidden source-report marker, preserves open/resolved/dismissed state and
resolution notes, verifies every row has an issue URL, and only then drops ``agent_feedback_reports`` and
``agent_feedback_receipts``.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

REPORT_TABLES = ("agent_feedback_reports", "agent_feedback_receipts")
REPORT_MARKER = "<!-- agent-feedback-report:{report_id} -->"
TRIAGE_MARKER = "<!-- agent-feedback-triage:{report_id} -->"
REPORT_MARKER_RE = re.compile(r"<!-- agent-feedback-report:(afr-[0-9a-f]{12}) -->")
API_VERSION = "2022-11-28"
TIMEOUT_SECONDS = 25


class MigrationError(RuntimeError):
    """The migration could not complete; existing tables were left untouched."""


@dataclass(frozen=True)
class SourceReport:
    """One existing row from ``agent_feedback_reports``."""

    id: str
    status: str
    created_at: str
    triaged_at: str | None
    resolution_note: str | None
    credential_id: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class MigrationResult:
    """What the migration saw or did."""

    total: int
    counts: dict[str, int]
    applied: bool
    issue_urls: dict[str, str]
    dropped_tables: tuple[str, ...]


def _text(value: Any) -> str:
    return value if isinstance(value, str) and value.strip() else "_Not provided._"


def _unknown(value: Any) -> str:
    return value if isinstance(value, str) and value.strip() else "Unknown"


def _uncommitted(value: Any) -> str:
    if value is True:
        return "Yes"
    if value is False:
        return "No"
    return "Unknown"


def _type_title(value: Any) -> str:
    return "Problem report" if value == "problem_report" else "Improvement proposal"


def compose_issue_body(report: SourceReport) -> str:
    """The Markdown issue body matching the Agent Feedback API's issue format."""
    payload = report.payload
    provenance = payload.get("provenance") if isinstance(payload.get("provenance"), dict) else {}
    lines = [
        "## Details",
        f"- **Type**: {_type_title(payload.get('type'))}",
        f"- **Category**: `{_unknown(payload.get('category'))}`",
        "",
        "## Observation",
        _text(payload.get("observation")),
        "",
        "## Expected behavior",
        _text(payload.get("expected_behavior")),
        "",
        "## Impact",
        _text(payload.get("impact")),
        "",
        "## Suspected cause",
        _text(payload.get("suspected_cause")),
        "",
        "## Evidence",
        _text(payload.get("evidence")),
        "",
        "## Recommendation",
        _text(payload.get("recommendation")),
        "",
        "## Observed at",
        _unknown(payload.get("observed_at")),
        "",
        "## Provenance",
        f"- **Implementation**: {_unknown(provenance.get('implementation_summary'))}",
        f"- **Target repository**: {_unknown(provenance.get('target_repository'))}",
        f"- **Branch**: {_unknown(provenance.get('branch'))}",
        f"- **Source revision**: {_unknown(provenance.get('source_revision'))}",
        f"- **Uncommitted changes**: {_uncommitted(provenance.get('uncommitted_changes'))}",
        f"- **Pull request**: {_unknown(provenance.get('pull_request_url'))}",
        f"- **Merge commit**: {_unknown(provenance.get('merge_commit'))}",
        f"- **Sandbox**: {_unknown(provenance.get('sandbox_id'))}",
        f"- **Submitted with credential**: {_unknown(report.credential_id)}",
    ]
    return "\n".join(lines)


def issue_body_with_marker(report: SourceReport) -> str:
    return f"{compose_issue_body(report)}\n\n{REPORT_MARKER.format(report_id=report.id)}"


def triage_comment(report: SourceReport) -> str:
    status = "Resolved" if report.status == "resolved" else "Dismissed"
    lines = [
        f"**Status**: {status}",
        f"**Triaged at**: {_unknown(report.triaged_at)}",
        "",
        _text(report.resolution_note),
        "",
        "Migrated from the Agent Feedback Inbox.",
        TRIAGE_MARKER.format(report_id=report.id),
    ]
    return "\n".join(lines)


def labels_for(report: SourceReport, available: set[str]) -> list[str]:
    base = "bug" if report.payload.get("type") == "problem_report" else "enhancement"
    wanted = [base] + (["needs-triage"] if report.status == "open" else [])
    return [label for label in wanted if label in available]


def _table_names(connection: sqlite3.Connection) -> set[str]:
    return {str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def load_source_reports(db_path: Path | str) -> tuple[list[SourceReport], set[str]]:
    """Read every report row read-only and return it with the existing legacy table names."""
    path = Path(db_path)
    if not path.is_file():
        raise MigrationError(f"Database not found: {path}")
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=15)
    connection.row_factory = sqlite3.Row
    try:
        tables = _table_names(connection)
        rows: list[SourceReport] = []
        if "agent_feedback_reports" in tables:
            records = connection.execute(
                "SELECT id, status, created_at, triaged_at, resolution_note, credential_id, payload "
                "FROM agent_feedback_reports ORDER BY created_at, id"
            ).fetchall()
            for row in records:
                if row["status"] not in ("open", "resolved", "dismissed"):
                    raise MigrationError(f"Report {row['id']} has unsupported status {row['status']!r}.")
                try:
                    payload = json.loads(row["payload"])
                except ValueError as exc:
                    raise MigrationError(f"Report {row['id']} payload is not valid JSON.") from exc
                if not isinstance(payload, dict):
                    raise MigrationError(f"Report {row['id']} payload is not an object.")
                rows.append(
                    SourceReport(
                        id=str(row["id"]),
                        status=str(row["status"]),
                        created_at=str(row["created_at"]),
                        triaged_at=row["triaged_at"],
                        resolution_note=row["resolution_note"],
                        credential_id=str(row["credential_id"]),
                        payload=payload,
                    )
                )
        return rows, tables
    finally:
        connection.close()


def drop_legacy_tables(db_path: Path | str, source_ids: set[str]) -> tuple[str, ...]:
    """Drop both legacy tables only if the report rows are unchanged since they were read."""
    connection = sqlite3.connect(Path(db_path), timeout=15)
    try:
        connection.execute("BEGIN IMMEDIATE")
        tables = _table_names(connection)
        if "agent_feedback_reports" in tables:
            current = {str(row[0]) for row in connection.execute("SELECT id FROM agent_feedback_reports")}
            if current != source_ids:
                raise MigrationError(
                    "agent_feedback_reports changed while the migration ran. Nothing was dropped; run it again."
                )
        dropped: list[str] = []
        for table in REPORT_TABLES:
            if table in tables:
                connection.execute(f"DROP TABLE {table}")
                dropped.append(table)
        connection.commit()
        return tuple(dropped)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


class GitHubClient:
    """The small GitHub REST surface the migration uses."""

    def __init__(
        self,
        repository: str,
        token: str,
        *,
        request: Callable[[str, str, dict[str, Any] | None, dict[str, Any] | None], Any] | None = None,
    ) -> None:
        self.repository = repository
        self.token = token
        self._request_impl = request or self._http_request

    def _http_request(
        self, method: str, path: str, payload: dict[str, Any] | None, params: dict[str, Any] | None
    ) -> Any:
        query = f"?{urlencode(params)}" if params else ""
        url = f"https://api.github.com/repos/{self.repository}{path}{query}"
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8") if payload is not None else None,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
                "User-Agent": "software-factory-agent-feedback-migration",
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                raw = response.read().decode("utf-8")
        except HTTPError as exc:
            raise MigrationError(f"GitHub returned HTTP {exc.code} for {method} {path}.") from None
        except URLError as exc:
            raise MigrationError(f"GitHub request failed for {method} {path}: {exc.reason}.") from None
        except OSError:
            raise MigrationError(f"GitHub request failed for {method} {path}.") from None
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            raise MigrationError(f"GitHub returned unreadable JSON for {method} {path}.") from None

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None, params: dict[str, Any] | None = None):
        return self._request_impl(method, path, payload, params)

    def validate_receipt(self, issue: Any) -> dict[str, Any]:
        number = issue.get("number") if isinstance(issue, dict) else None
        link = issue.get("html_url") if isinstance(issue, dict) else None
        if (
            not isinstance(number, int)
            or number < 1
            or str(link).lower() != f"https://github.com/{self.repository}/issues/{number}".lower()
        ):
            raise MigrationError("GitHub did not return a verifiable issue receipt.")
        return {
            "number": number,
            "html_url": str(link),
            "state": str(issue.get("state") or "open"),
            "state_reason": issue.get("state_reason"),
        }

    def available_labels(self) -> set[str]:
        labels: set[str] = set()
        for page in range(1, 21):
            rows = self.request("GET", "/labels", params={"per_page": 100, "page": page})
            if not isinstance(rows, list):
                raise MigrationError("GitHub labels response was not a list.")
            labels.update(str(row.get("name")) for row in rows if isinstance(row, dict) and row.get("name"))
            if len(rows) < 100:
                break
        return labels

    def find_issues(self, report_ids: set[str]) -> dict[str, dict[str, Any]]:
        missing = set(report_ids)
        found: dict[str, dict[str, Any]] = {}
        if not missing:
            return found
        for page in range(1, 101):
            rows = self.request(
                "GET",
                "/issues",
                params={"state": "all", "sort": "created", "direction": "desc", "per_page": 100, "page": page},
            )
            if not isinstance(rows, list):
                raise MigrationError("GitHub issues response was not a list.")
            for row in rows:
                if not isinstance(row, dict) or row.get("pull_request"):
                    continue
                for report_id in REPORT_MARKER_RE.findall(str(row.get("body") or "")):
                    if report_id in missing:
                        found[report_id] = self.validate_receipt(row)
                        missing.discard(report_id)
            if not rows or len(rows) < 100 or not missing:
                break
        return found

    def create_issue(self, title: str, body: str, labels: list[str]) -> dict[str, Any]:
        result = self.request("POST", "/issues", payload={"title": title, "body": body, "labels": labels})
        return self.validate_receipt(result)

    def issue_comments(self, number: int) -> list[str]:
        comments: list[str] = []
        for page in range(1, 51):
            rows = self.request("GET", f"/issues/{number}/comments", params={"per_page": 100, "page": page})
            if not isinstance(rows, list):
                raise MigrationError(f"GitHub comments response for issue {number} was not a list.")
            comments.extend(str(row.get("body") or "") for row in rows if isinstance(row, dict))
            if len(rows) < 100:
                break
        return comments

    def comment(self, number: int, body: str) -> None:
        self.request("POST", f"/issues/{number}/comments", payload={"body": body})

    def set_state(self, number: int, state: str, state_reason: str | None) -> None:
        payload: dict[str, Any] = {"state": state}
        if state_reason:
            payload["state_reason"] = state_reason
        self.request("PATCH", f"/issues/{number}", payload=payload)


def _desired_state(report: SourceReport) -> tuple[str, str | None]:
    if report.status == "open":
        return "open", None
    return "closed", "completed" if report.status == "resolved" else "not_planned"


def _reconcile_issue(report: SourceReport, issue: dict[str, Any], github: GitHubClient) -> None:
    number = int(issue["number"])
    state, reason = _desired_state(report)
    if issue.get("state") != state or (state == "closed" and reason and issue.get("state_reason") != reason):
        github.set_state(number, state, reason)
    if report.status != "open":
        marker = TRIAGE_MARKER.format(report_id=report.id)
        comments = github.issue_comments(number)
        if not any(marker in body for body in comments):
            github.comment(number, triage_comment(report))


def migrate(db_path: Path | str, repository: str, github: GitHubClient | None, *, apply: bool) -> MigrationResult:
    """Count report rows in dry-run mode, or create/reconcile issues and drop the tables with ``apply``."""
    reports, tables = load_source_reports(db_path)
    counts = {status: sum(1 for report in reports if report.status == status) for status in ("open", "resolved", "dismissed")}
    if not apply:
        return MigrationResult(len(reports), counts, False, {}, ())
    issue_urls: dict[str, str] = {}
    if reports:
        if github is None:
            raise MigrationError("A GitHub client is required to apply the migration.")
        available = github.available_labels()
        existing = github.find_issues({report.id for report in reports})
        for report in reports:
            issue = existing.get(report.id)
            if issue is None:
                title = _unknown(report.payload.get("title"))
                issue = github.create_issue(
                    title, issue_body_with_marker(report), labels_for(report, available)
                )
                existing[report.id] = issue
            _reconcile_issue(report, issue, github)
            issue_urls[report.id] = str(issue["html_url"])
        missing = {report.id for report in reports} - set(issue_urls)
        if missing:
            raise MigrationError(f"No GitHub issue URL was recorded for report(s): {', '.join(sorted(missing))}.")
    dropped = drop_legacy_tables(db_path, {report.id for report in reports}) if (reports or tables & set(REPORT_TABLES)) else ()
    return MigrationResult(len(reports), counts, True, issue_urls, dropped)


def _token(args: argparse.Namespace) -> str:
    if args.token_stdin:
        token = sys.stdin.read().strip()
    else:
        token = (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if not token:
        raise MigrationError("Set GH_TOKEN, pass --token-stdin, or pipe a token on stdin.")
    return token


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migrate-agent-feedback",
        description="Move existing Agent Feedback report rows to GitHub issues and drop the old tables.",
    )
    parser.add_argument("--db-path", required=True, help="Path to the Factory State Store factory.db")
    parser.add_argument("--repo", required=True, help="Target GitHub repository owner/name")
    parser.add_argument("--apply", action="store_true", help="Create issues, verify them, and drop the old tables")
    parser.add_argument("--token-stdin", action="store_true", help="Read the GitHub token from standard input")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repo):
            raise MigrationError("--repo must be owner/name.")
        github = GitHubClient(args.repo, _token(args)) if args.apply else None
        result = migrate(args.db_path, args.repo, github, apply=args.apply)
    except (MigrationError, sqlite3.Error) as exc:
        print(f"Migration failed: {exc}", file=sys.stderr)
        return 1
    counts = f"open={result.counts['open']}, resolved={result.counts['resolved']}, dismissed={result.counts['dismissed']}"
    if not result.applied:
        print(
            f"Dry run: {result.total} issue(s) would be created ({counts}). "
            "No GitHub issues were created and no tables were dropped."
        )
        return 0
    dropped = ", ".join(result.dropped_tables) if result.dropped_tables else "none (already absent)"
    print(f"Migrated {result.total} report(s) to {args.repo} ({counts}); dropped tables: {dropped}.")
    for report_id in sorted(result.issue_urls):
        print(f"{report_id} {result.issue_urls[report_id]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
