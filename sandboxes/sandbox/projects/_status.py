"""One read-only report of a Factory Project's recorded, remote, local and deployed state.

Every section names its source. A fact that cannot be read is `unknown` with a value-free reason, never a guess.
The CLI adds the local checkout, installed packages and payload check; the Dashboard uses the same builder with only
the facts the Factory Host can see.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sandbox.caddy_wildcard import resolve_apps_base_domain
from sandbox.projects._github import (
    ProjectGitHubError,
    RemoteProjectRevision,
    get_default_branch_revision,
)
from sandbox.projects._health import (
    HEALTH_PATH,
    HealthOutcome,
    evaluate_health,
    fetch_health,
    required_checks,
)
from sandbox.projects._instructions import InstructionStatus, read_instruction_status
from sandbox.projects._redact import scrub
from sandbox.projects._registry import FeatureRegistry
from sandbox.projects._sync import SyncError, installed_packages, sync_project

_STATUS_ORDER = (
    "instructions", "recorded", "remote", "checkout", "installed", "payload", "deployment",
)


@dataclass(frozen=True)
class StatusSection:
    """One observed part of the project, with the source that produced it."""

    key: str
    title: str
    source: str
    state: str  # known | unknown | absent | blocked | degraded
    lines: tuple[str, ...] = ()
    error: str | None = None
    facts: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProjectStatus:
    repo: str | None
    sections: tuple[StatusSection, ...]
    next_action: str

    def section(self, key: str) -> StatusSection | None:
        return next((item for item in self.sections if item.key == key), None)


def instruction_section(status: InstructionStatus) -> StatusSection:
    state = {"compatible": "known", "incompatible": "blocked"}.get(status.state, "unknown")
    revision = f"contract {status.revision}" if status.revision is not None else "contract undeclared"
    return StatusSection(
        "instructions", "Instructions", status.source, state, (revision, status.message),
        facts={"revision": status.revision, "state": status.state, "usable": status.usable},
    )


def recorded_section(store: Any, repo: str) -> StatusSection:
    """The features and verified commit in the Factory Host Project Store."""
    try:
        stored, manifest = store.read(repo)
    except Exception as exc:  # noqa: BLE001 - the status report must keep going
        return StatusSection("recorded", "Recorded features", "Project Store", "unknown",
                             error=f"Project Store read failed ({type(exc).__name__}).")
    if stored is None or manifest is None:
        return StatusSection("recorded", "Recorded features", "Project Store", "absent",
                             ("This repository is not connected.",), facts={"connected": False})
    lines = tuple(
        f"{feature_id} {entry['version']} verified at {str(entry['verified_commit'])[:12]}"
        for feature_id, entry in manifest.features.items()
    ) or ("No features are recorded.",)
    return StatusSection(
        "recorded", "Recorded features", "Project Store", "known", lines,
        facts={
            "connected": True,
            "features": list(manifest.features),
            "versions": {key: str(value["version"]) for key, value in manifest.features.items()},
        },
    )


def remote_section(
    fetch: Callable[[], RemoteProjectRevision] | None, *, token: str = ""
) -> StatusSection:
    """The default branch head GitHub reports, or why it could not be read."""
    if fetch is None:
        return StatusSection("remote", "Default branch", "GitHub", "unknown",
                             error="GitHub access is not configured (organization or token missing).")
    try:
        revision = fetch()
    except ProjectGitHubError as exc:
        return StatusSection("remote", "Default branch", "GitHub", "unknown",
                             error=scrub(str(exc), (token,)))
    except Exception as exc:  # noqa: BLE001 - a status probe never stops the report
        return StatusSection("remote", "Default branch", "GitHub", "unknown",
                             error=f"GitHub read failed ({type(exc).__name__}).")
    if not revision.commit_sha:
        return StatusSection("remote", "Default branch", "GitHub", "absent",
                             (f"{revision.default_branch or 'default branch'} has no commits.",))
    return StatusSection(
        "remote", "Default branch", "GitHub", "known",
        (f"{revision.default_branch} at {revision.commit_sha[:12]}",),
        facts={"branch": revision.default_branch, "commit": revision.commit_sha},
    )


def _git(checkout: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(checkout), *args], capture_output=True, text=True, check=False
    )


def checkout_section(checkout: Path | None) -> StatusSection:
    """The local checkout's branch, head and working-tree state."""
    if checkout is None:
        return StatusSection("checkout", "Local checkout", "local checkout", "absent",
                             error="No checkout directory was named.")
    if not checkout.is_dir():
        return StatusSection("checkout", "Local checkout", "local checkout", "absent",
                             error=f"{checkout} is not a directory.")
    branch = _git(checkout, "rev-parse", "--abbrev-ref", "HEAD")
    commit = _git(checkout, "rev-parse", "HEAD")
    if branch.returncode != 0 or commit.returncode != 0:
        return StatusSection("checkout", "Local checkout", "local checkout (git)", "unknown",
                             error="The directory is not a readable Git checkout.")
    status = _git(checkout, "status", "--porcelain")
    dirty = bool(status.stdout.strip()) if status.returncode == 0 else None
    tree = "working tree unknown" if dirty is None else ("working tree dirty" if dirty else "working tree clean")
    return StatusSection(
        "checkout", "Local checkout", "local checkout (git)", "known",
        (f"{checkout}", f"{branch.stdout.strip()} at {commit.stdout.strip()[:12]}", tree),
        facts={"path": str(checkout), "branch": branch.stdout.strip(),
               "commit": commit.stdout.strip(), "clean": not dirty if dirty is not None else None},
    )


def installed_section(registry: FeatureRegistry | None, checkout: Path | None) -> StatusSection:
    """The installed factory packages and how they compare with the registry's latest versions."""
    if checkout is None:
        return StatusSection("installed", "Installed packages", "node_modules", "absent",
                             error="No local checkout is available.")
    if registry is None:
        return StatusSection("installed", "Installed packages", "node_modules", "unknown",
                             error="The Feature Registry could not be read.")
    try:
        packages, notes = installed_packages(checkout, registry)
    except SyncError as exc:
        return StatusSection("installed", "Installed packages", "node_modules", "unknown", error=str(exc))
    if not packages:
        return StatusSection("installed", "Installed packages", "node_modules", "absent",
                             ("No factory packages are installed.",))
    lines = []
    behind: list[str] = []
    for package in packages:
        latest = registry.features[package.feature_id].version
        suffix = f" (registry {latest})" if package.version != latest else ""
        if package.version != latest:
            behind.append(package.feature_id)
        lines.append(f"{package.feature_id} {package.version} {package.alias}{suffix}")
    lines.extend(f"Note: {note}" for note in notes)
    return StatusSection(
        "installed", "Installed packages", "node_modules", "known", tuple(lines),
        facts={"installed": {p.feature_id: p.version for p in packages},
               "latest": {p.feature_id: registry.features[p.feature_id].version for p in packages},
               "behind": behind},
    )


def payload_section(registry: FeatureRegistry | None, checkout: Path | None,
                    *, optional: tuple[str, ...] = ()) -> StatusSection:
    """Whether the portable payload matches the installed package versions."""
    if checkout is None:
        return StatusSection("payload", "Payload files", "installed packages", "absent",
                             error="No local checkout is available.")
    if registry is None:
        return StatusSection("payload", "Payload files", "installed packages", "unknown",
                             error="The Feature Registry could not be read.")
    try:
        report = sync_project(checkout, registry, check=True, optional=optional)
    except SyncError as exc:
        return StatusSection("payload", "Payload files", "installed packages", "unknown", error=str(exc))
    if not report.changes:
        return StatusSection("payload", "Payload files", "installed packages", "absent",
                             ("No factory payload files are installed.",))
    differing = report.differing
    lines = [f"{len(report.changes) - len(differing)} of {len(report.changes)} payload files match their package versions"]
    if differing:
        lines.extend(f"{change.status}: {change.path} ({change.feature_id})" for change in differing[:10])
    return StatusSection(
        "payload", "Payload files", "installed packages", "known", tuple(lines),
        facts={"path": str(checkout), "total": len(report.changes), "differing": len(differing),
               "not_factory": len(report.not_factory)},
    )


def deployment_section(
    repo: str,
    features: Iterable[str],
    *,
    base_domain: str | None = None,
    fetch: Callable[[str], dict] = fetch_health,
) -> StatusSection:
    """The Hosted App's `/api/health` result for its expected subdomain."""
    try:
        domain = resolve_apps_base_domain(base_domain)
    except ValueError as exc:
        return StatusSection("deployment", "Deployed app", "Hosted App /api/health", "unknown",
                             error=str(exc))
    url = f"https://{repo}.{domain}"
    try:
        body = fetch(url.rstrip("/") + HEALTH_PATH)
    except Exception as exc:  # noqa: BLE001 - health errors are safe, value-free diagnoses
        return StatusSection("deployment", "Deployed app", "Hosted App /api/health", "unknown",
                             (url,), error=str(exc))
    required = required_checks(features)
    outcome: HealthOutcome = evaluate_health(body, required)
    checks = ", ".join(f"{key}={value}" for key, value in sorted(outcome.checks.items())) or "none"
    state = "known" if outcome.passed else "degraded"
    return StatusSection(
        "deployment", "Deployed app", "Hosted App /api/health", state,
        (url, f"status {outcome.status or 'unknown'}", f"checks: {checks}"),
        error=None if outcome.passed else (" ".join(outcome.failures.values()) or None),
        facts={"url": url, "status": outcome.status, "checks": outcome.checks,
               "passed": outcome.passed},
    )


def _records(store: Any) -> Any:
    """The raw Project Record Store, whether the caller passed one or a manifest store around it."""
    return getattr(store, "store", store)


def optional_payload(store: Any, repo: str) -> tuple[str, ...]:
    """Files a hosting target makes unnecessary: the Factory Host image workflow on a Vercel-hosted project."""
    try:
        from sandbox.vercel import VercelHostingStore
        from sandbox.vercel._github import FACTORY_IMAGE_WORKFLOW

        return (FACTORY_IMAGE_WORKFLOW,) if VercelHostingStore(_records(store)).read(repo) is not None else ()
    except Exception:  # noqa: BLE001 - an unreadable link leaves the normal payload contract in place
        return ()


def _next_action(repo: str | None, sections: tuple[StatusSection, ...]) -> str:
    by_key = {section.key: section for section in sections}
    instructions = by_key.get("instructions")
    if instructions is not None and instructions.state == "blocked":
        return instructions.lines[-1] if instructions.lines else "Refresh the installed instructions."
    if repo is None:
        return "Pass a repository name to include project state: `modal-sandbox projects status <repo>`."
    recorded = by_key.get("recorded")
    if recorded is not None and recorded.state == "unknown":
        return "Run the status command on the Factory Host or from a factory-repository Development Sandbox through the Factory Host."
    if recorded is not None and recorded.state == "absent":
        return f"Connect it first: `modal-sandbox projects connect {repo}`."
    checkout = by_key.get("checkout")
    if checkout is not None and checkout.state == "absent":
        return f"Open the project in a workspace with `run-project {repo}`, or clone it and pass `--dir`."
    payload = by_key.get("payload")
    if payload is not None and payload.facts.get("differing"):
        path = payload.facts.get("path") or (checkout.facts.get("path") if checkout else None) or "."
        return f"Restore the Factory-Owned files: `modal-sandbox projects sync {repo} --dir {path}`."
    installed = by_key.get("installed")
    if installed is not None and installed.facts.get("behind"):
        behind = ", ".join(installed.facts["behind"])
        return f"Upgrade {behind} with the `maintain-project` workflow; do not hand-edit Factory-Owned files."
    deployment = by_key.get("deployment")
    if deployment is not None:
        vercel = deployment.facts.get("provider") == "vercel" or "Vercel" in deployment.source
        if vercel and deployment.state == "absent":
            return "Deploy a commit on request from the Factory Dashboard; Vercel hosting is linked."
        if vercel and deployment.state == "pending":
            return "Wait for the Vercel deployment to finish, then check status again."
        if vercel and deployment.state == "unknown":
            return "Open the Factory Dashboard on the Factory Host to read the latest Vercel deployment."
        if vercel and deployment.state == "degraded":
            return ("Read the Vercel deployment or health reason above, fix it, then deploy the commit again "
                    "from the Factory Dashboard.")
        if deployment.state != "known":
            return "Deployment is not confirmed. Use `deploy-project` when hosting is requested, and read the reason above."
    return "No local action is required."


def build_status(repo: str | None, sections: Iterable[StatusSection]) -> ProjectStatus:
    ordered = tuple(sorted(sections, key=lambda item: _STATUS_ORDER.index(item.key)
                           if item.key in _STATUS_ORDER else len(_STATUS_ORDER)))
    return ProjectStatus(repo, ordered, _next_action(repo, ordered))


def render_status(status: ProjectStatus) -> str:
    lines = [f"Factory Project status: {status.repo or '(instructions only)'}"]
    for section in status.sections:
        lines.append("")
        lines.append(f"{section.title} [{section.source}]: {section.state}")
        lines.extend(f"  {line}" for line in section.lines)
        if section.error:
            lines.append(f"  unknown: {section.error}")
    lines.append("")
    lines.append(f"Next action: {status.next_action}")
    return "\n".join(lines)


def status_as_dict(status: ProjectStatus) -> dict[str, Any]:
    return {
        "repo": status.repo,
        "sections": [
            {
                "key": section.key,
                "title": section.title,
                "source": section.source,
                "state": section.state,
                "lines": list(section.lines),
                "error": section.error,
                "facts": section.facts,
            }
            for section in status.sections
        ],
        "next_action": status.next_action,
    }


def host_status(
    repo: str,
    store: Any,
    *,
    owner: str = "",
    token: str = "",
    base_domain: str | None = None,
    fetch: Callable[[str], dict] = fetch_health,
    vercel_view: dict[str, Any] | None = None,
) -> ProjectStatus:
    """The status the Factory Host can observe: Project Store, GitHub, Hosted App, instructions."""
    instruction = instruction_section(read_instruction_status())
    recorded = recorded_section(store, repo)
    feature_ids = recorded.facts.get("features") or ()
    remote = None
    if owner and token:
        remote = lambda: get_default_branch_revision(owner, repo, token)  # noqa: E731
    sections = [instruction, recorded, remote_section(remote, token=token)]
    deployment = vercel_deployment_section(store, repo, view=vercel_view, features=feature_ids)
    sections.append(deployment or deployment_section(repo, feature_ids, base_domain=base_domain, fetch=fetch))
    return build_status(repo, sections)


_VERCEL_BUILD_STATES = frozenset({"QUEUED", "BUILDING", "INITIALIZING"})
_VERCEL_READY_STATES = frozenset({"READY"})
_VERCEL_FAILED_STATES = frozenset({"ERROR", "CANCELED"})


def _vercel_phase(deployment: dict[str, Any]) -> str:
    state = str(deployment.get("state") or "").upper()
    if state in _VERCEL_READY_STATES:
        return "ready"
    if state in _VERCEL_BUILD_STATES:
        return "building"
    if state in _VERCEL_FAILED_STATES:
        return "failed"
    return "unknown"


def vercel_deployment_section(
    store: Any,
    repo: str,
    *,
    view: dict[str, Any] | None = None,
    features: Iterable[str] = (),
    fetch: Callable[[str], dict] = fetch_health,
) -> StatusSection | None:
    """A Vercel-hosted project's linked state and latest deployment, with `/api/health` once it is ready.

    `view` is the Factory Host's `VercelService.hosting_view`; without it (a Development Sandbox) the link is known
    but the latest deployment is not, and the report says where to read it instead of guessing.
    """
    try:
        from sandbox.vercel import VercelHostingStore

        record = VercelHostingStore(_records(store)).read(repo)
    except Exception:  # noqa: BLE001 - an unreadable link leaves the normal Hosted App report in place
        return None
    if record is None:
        return None
    project = record["project_name"]
    branch = record.get("branch") or "main"
    feature_set = set(features)
    lines = [f"Vercel project: {project}", f"Production branch: {branch}",
             "Runtime configuration: Vercel project settings."]
    if {"database", "auth"} & feature_set:
        lines.append("Migrations: Vercel does not run the Factory Host migrate service; apply them separately.")
    facts: dict[str, Any] = {"provider": "vercel", "project": project, "branch": branch}
    if view is None:
        lines.append("Deployment history is visible in the Factory Dashboard on the Factory Host.")
        return StatusSection(
            "deployment", "Deployed app", "Vercel Hosting link", "unknown", tuple(lines),
            error="The latest Vercel deployment is recorded on the Factory Host.",
            facts=facts,
        )
    if view.get("warning"):
        lines.append(str(view["warning"]))
    latest = view.get("latest") if isinstance(view.get("latest"), dict) else None
    if latest is None:
        lines.append("No deployment has been requested yet.")
        return StatusSection("deployment", "Deployed app", "Vercel deployment", "absent", tuple(lines), facts=facts)
    phase = _vercel_phase(latest)
    commit = str(latest.get("commit") or "")
    url = str(latest.get("url") or "")
    if commit:
        lines.append(f"Deployment commit: {commit[:12]}")
    if url:
        lines.append(f"Deployment URL: {url}")
    facts["deployment"] = {
        "id": latest.get("id"), "state": latest.get("state"), "commit": commit or None,
        "url": url or None, "created_at": latest.get("created_at"), "updated_at": latest.get("updated_at"),
    }
    if phase == "building":
        lines.append(f"Deployment state: {latest.get('state') or 'queued'}")
        return StatusSection("deployment", "Deployed app", "Vercel deployment", "pending", tuple(lines), facts=facts)
    if phase == "failed":
        error = str(latest.get("error") or "The Vercel deployment did not finish.")
        lines.append(f"Deployment state: {latest.get('state') or 'failed'}")
        return StatusSection("deployment", "Deployed app", "Vercel deployment", "degraded", tuple(lines),
                             error=error, facts=facts)
    if phase != "ready":
        lines.append(f"Deployment state: {latest.get('state') or 'unknown'}")
        return StatusSection("deployment", "Deployed app", "Vercel deployment", "unknown", tuple(lines), facts=facts)
    lines.append("Deployment state: ready")
    if not url:
        lines.append("Vercel reported no deployment URL.")
        return StatusSection("deployment", "Deployed app", "Vercel deployment", "unknown", tuple(lines), facts=facts)
    try:
        body = fetch(url.rstrip("/") + HEALTH_PATH)
    except Exception as exc:  # noqa: BLE001 - a health error is a safe, value-free diagnosis
        lines.append(f"Health: {HEALTH_PATH} could not be read.")
        return StatusSection("deployment", "Deployed app", "Vercel deployment + /api/health", "degraded",
                             tuple(lines), error=str(exc), facts=facts)
    outcome: HealthOutcome = evaluate_health(body, required_checks(features))
    checks = ", ".join(f"{key}={value}" for key, value in sorted(outcome.checks.items())) or "none"
    lines.extend((f"status {outcome.status or 'unknown'}", f"checks: {checks}"))
    facts["health"] = {"status": outcome.status, "checks": outcome.checks, "passed": outcome.passed}
    return StatusSection(
        "deployment", "Deployed app", "Vercel deployment + /api/health",
        "known" if outcome.passed else "degraded", tuple(lines),
        error=None if outcome.passed else (" ".join(outcome.failures.values()) or None), facts=facts,
    )


__all__ = [
    "ProjectStatus", "StatusSection", "build_status", "checkout_section", "deployment_section",
    "host_status", "installed_section", "instruction_section", "optional_payload", "payload_section",
    "recorded_section", "remote_section", "render_status", "status_as_dict", "vercel_deployment_section",
]
