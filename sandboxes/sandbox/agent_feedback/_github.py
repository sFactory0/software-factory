"""File Agent Feedback submissions as GitHub issues on the factory repository."""

from __future__ import annotations

from typing import Any

from sandbox.issues._github import IssueGitHub
from sandbox.secret_screen import SecretScreenError, assert_no_secrets

from ._models import AgentFeedbackValidationError, FeedbackIssue, FeedbackProvenance, FeedbackReport

KIND_LABELS = {"problem_report": "bug", "improvement_proposal": "feature"}
TYPE_TITLES = {"problem_report": "Problem report", "improvement_proposal": "Improvement proposal"}


class AgentFeedbackFilingError(Exception):
    """GitHub did not create an issue; ``created`` holds issues filed before the failure."""

    def __init__(self, message: str, created: list[FeedbackIssue] | None = None) -> None:
        super().__init__(message)
        self.created = list(created or [])


def _free_text(payload: dict[str, Any]) -> list[tuple[str, str]]:
    """Every string in a validated report, provenance included, named for a refusal message."""
    found: list[tuple[str, str]] = []
    for name, value in payload.items():
        if isinstance(value, str):
            found.append((name, value))
        elif isinstance(value, dict):
            found.extend((f"{name}.{key}", item) for key, item in value.items() if isinstance(item, str))
    return found


def screen_text(fields: list[tuple[str, str]], *, label: str, known_secrets: tuple[str, ...] = ()) -> None:
    """Refuse free text that holds a credential or secret value."""
    for name, text in fields:
        try:
            assert_no_secrets(text, where=name, known_secrets=known_secrets)
        except SecretScreenError:
            raise AgentFeedbackValidationError(
                f"{label} field '{name}' cannot contain a credential or secret value."
            ) from None


def _text(value: str | None) -> str:
    return value if value and value.strip() else "_Not provided._"


def _unknown(value: str | None) -> str:
    return value if value and value.strip() else "Unknown"


def _uncommitted(value: bool | None) -> str:
    if value is True:
        return "Yes"
    if value is False:
        return "No"
    return "Unknown"


def _provenance_lines(provenance: FeedbackProvenance, credential_id: str) -> list[str]:
    return [
        f"- **Implementation**: {_unknown(provenance.implementation_summary)}",
        f"- **Target repository**: {_unknown(provenance.target_repository)}",
        f"- **Branch**: {_unknown(provenance.branch)}",
        f"- **Source revision**: {_unknown(provenance.source_revision)}",
        f"- **Uncommitted changes**: {_uncommitted(provenance.uncommitted_changes)}",
        f"- **Pull request**: {_unknown(provenance.pull_request_url)}",
        f"- **Merge commit**: {_unknown(provenance.merge_commit)}",
        f"- **Sandbox**: {_unknown(provenance.sandbox_id)}",
        f"- **Submitted with credential**: {credential_id or 'Unknown'}",
    ]


def compose_issue_body(report: FeedbackReport, *, credential_id: str) -> str:
    """The public Markdown issue body for one report, carrying every field and its provenance."""
    observed = report.observed_at.isoformat() if report.observed_at is not None else "Unknown"
    lines = [
        "## Details",
        f"- **Type**: {TYPE_TITLES[report.type]}",
        f"- **Category**: `{report.category}`",
        "",
        "## Observation",
        report.observation,
        "",
        "## Expected behavior",
        _text(report.expected_behavior),
        "",
        "## Impact",
        report.impact,
        "",
        "## Suspected cause",
        _text(report.suspected_cause),
        "",
        "## Evidence",
        _text(report.evidence),
        "",
        "## Recommendation",
        _text(report.recommendation),
        "",
        "## Observed at",
        observed,
        "",
        "## Provenance",
        *_provenance_lines(report.provenance, credential_id),
    ]
    return "\n".join(lines)


class AgentFeedbackFiler:
    """Create one GitHub issue per validated report through the Factory GitHub connection."""

    def __init__(self, repository: str, github: IssueGitHub) -> None:
        self.repository = repository
        self.github = github

    def submit_batch(
        self,
        reports: list[FeedbackReport],
        *,
        credential_id: str,
        known_secrets: tuple[str, ...] = (),
    ) -> list[FeedbackIssue]:
        """Validate and screen the whole batch, then create issues sequentially."""
        if not reports:
            return []
        for index, report in enumerate(reports):
            screen_text(
                _free_text(report.model_dump(mode="json")),
                label=f"Report {index + 1}",
                known_secrets=known_secrets,
            )
        prepared = [
            (KIND_LABELS[report.type], report.title, compose_issue_body(report, credential_id=credential_id))
            for report in reports
        ]
        created: list[FeedbackIssue] = []
        try:
            self.github.validate(self.repository)
            labels_by_kind: dict[str, list[str]] = {}
            for kind, title, body in prepared:
                if kind not in labels_by_kind:
                    labels_by_kind[kind] = self.github.labels(self.repository, kind)
                receipt = self.github.create_issue(self.repository, title, body, labels_by_kind[kind])
                created.append(
                    FeedbackIssue(
                        title=title,
                        issue_number=int(receipt["number"]),
                        issue_url=str(receipt["html_url"]),
                    )
                )
        except Exception as exc:
            raise AgentFeedbackFilingError(str(exc) or "GitHub did not create the issue.", created) from exc
        return created


def get_agent_feedback_filer() -> AgentFeedbackFiler:
    """Resolve the factory repository and runtime GitHub token lazily."""
    from sandbox.provenance import factory_repository_identity
    from sandbox.scratchpad import resolve_github_context

    owner, token = resolve_github_context()
    repository = factory_repository_identity(owner)
    if repository is None:
        raise ValueError("The factory repository identity could not be resolved from the GitHub organization.")
    return AgentFeedbackFiler(repository, IssueGitHub(token))
