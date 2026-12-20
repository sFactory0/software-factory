"""Feature dependency resolution, exact confirmation text, and Step-4 integration prompts (ADR 0138, ADR 0158)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from sandbox.projects._detect import DetectionReport
from sandbox.projects._provision import (
    PROVISIONABLE_FEATURES,
    ProvisionError,
    bucket_name_for,
    database_name_for,
    normalize_signup_emails,
)
from sandbox.projects._registry import FeatureRegistry

OPERATOR_CHOICE_FEATURES: tuple[str, ...] = ("styling", "mobile", "agent-skills")


@dataclass(frozen=True)
class AdoptionPlan:
    repo: str
    requested_features: tuple[str, ...]
    dependencies: tuple[str, ...]
    all_features: tuple[str, ...]
    provisionable_features: tuple[str, ...]
    package_features: tuple[str, ...]
    unverified_features: tuple[str, ...]
    signup_emails: tuple[str, ...]
    database_name: str | None
    bucket_name: str | None


def _ordered_closure(
    requested: list[str],
    registry: FeatureRegistry,
    already_adopted: set[str],
) -> tuple[list[str], list[str]]:
    visited: set[str] = set()
    ordered: list[str] = []

    def visit(fid: str, *, explicit: bool) -> None:
        if fid in visited:
            return
        feature = registry.features.get(fid)
        if feature is None:
            raise ValueError(f"Unknown Factory Feature {fid!r}.")
        if not explicit and fid in already_adopted:
            return
        visited.add(fid)
        for dep in feature.requires:
            visit(dep, explicit=False)
        ordered.append(fid)

    for fid in requested:
        visit(fid, explicit=True)

    deps = [fid for fid in ordered if fid not in requested]
    return ordered, deps


def resolve_adoption_plan(
    repo: str,
    features: Iterable[str],
    registry: FeatureRegistry,
    *,
    already_adopted: Mapping[str, Any] | Iterable[str] = (),
    signup_emails: Iterable[str] = (),
) -> AdoptionPlan:
    requested = list(dict.fromkeys(f.strip() for f in features if f and f.strip()))
    if not requested:
        raise ValueError("Select at least one Factory Feature to adopt.")
    adopted_set = set(already_adopted.keys() if isinstance(already_adopted, Mapping) else already_adopted)
    ordered, deps = _ordered_closure(requested, registry, adopted_set)

    try:
        emails = normalize_signup_emails(signup_emails)
    except ProvisionError as exc:
        raise ValueError(str(exc)) from None

    if "auth" not in ordered and emails:
        raise ValueError("Sign-up allowlist emails apply only when the auth feature is selected.")

    provisionable = tuple(f for f in PROVISIONABLE_FEATURES if f in ordered)
    try:
        db_name = database_name_for(repo) if "database" in provisionable else None
        bucket = bucket_name_for(repo) if "object-storage" in provisionable else None
    except ProvisionError as exc:
        raise ValueError(str(exc)) from None

    package_features = tuple(f for f in ordered if registry.features[f].package is not None)
    unverified_features = tuple(
        f for f in ordered if registry.features[f].package is None and not registry.features[f].markers
    )
    return AdoptionPlan(
        repo=repo,
        requested_features=tuple(requested),
        dependencies=tuple(deps),
        all_features=tuple(ordered),
        provisionable_features=provisionable,
        package_features=package_features,
        unverified_features=unverified_features,
        signup_emails=tuple(emails),
        database_name=db_name,
        bucket_name=bucket,
    )


def catalog_features_list(registry: FeatureRegistry) -> list[dict[str, Any]]:
    return [
        {
            "id": feature.feature_id,
            "version": feature.version,
            "package": feature.package,
            "requires": list(feature.requires),
            "detectable": bool(feature.libraries),
            "provisionable": feature.feature_id in PROVISIONABLE_FEATURES,
            "verifiable": feature.package is not None or bool(feature.markers),
        }
        for feature in registry.features.values()
    ]


def compose_adoption_text(
    *,
    owner: str,
    plan: AdoptionPlan,
    registry: FeatureRegistry,
    detection: DetectionReport | dict[str, Any] | None = None,
    signup_open: bool | None = None,
) -> str:
    """Build deterministic operator-facing confirmation text (never includes secrets)."""
    det_branch: str | None = None
    det_commit: str | None = None
    evidence_by_feature: dict[str, tuple[list[str], list[str]]] = {}
    if isinstance(detection, DetectionReport):
        det_branch = detection.default_branch
        det_commit = detection.commit
        for svc in detection.services:
            evidence_by_feature[svc.feature] = (list(svc.libraries), list(svc.files))
    elif isinstance(detection, dict):
        det_branch = detection.get("default_branch")
        det_commit = detection.get("commit")
        for svc in detection.get("services") or ():
            if isinstance(svc, dict) and svc.get("feature"):
                evidence_by_feature[str(svc["feature"])] = (
                    [str(x) for x in (svc.get("libraries") or ())],
                    [str(x) for x in (svc.get("files") or ())],
                )

    lines = [
        "Action: Adopt Factory Features",
        f"Repository: {owner}/{plan.repo}",
    ]
    if det_branch or det_commit:
        lines.append(f"Source snapshot: {det_branch or 'default'} @ {(det_commit or '')[:12]}".rstrip())
    lines.append("")
    lines.append("Confirmed features:")
    dep_set = set(plan.dependencies)
    for fid in plan.all_features:
        meta = registry.features[fid]
        pkg_label = meta.package or "no package"
        tags = []
        if fid in dep_set:
            tags.append("required dependency")
        if fid in evidence_by_feature:
            libs, files = evidence_by_feature[fid]
            tags.append(f"evidenced by {', '.join(libs)} in {len(files)} file(s)")
        elif fid in OPERATOR_CHOICE_FEATURES:
            tags.append("operator choice")
        note = f" [{'; '.join(tags)}]" if tags else ""
        lines.append(f"  - {fid} ({meta.version}, {pkg_label}){note}")

    lines.append("")
    if plan.provisionable_features:
        lines.append(f"Resource Plane provisioning (Resource Plane Project: {plan.repo}):")
        if "database" in plan.provisionable_features and plan.database_name:
            lines.append(
                f"  - PostgreSQL database '{plan.database_name}' -> env/{plan.repo}/staging.env [DATABASE_URL]"
            )
        if "object-storage" in plan.provisionable_features and plan.bucket_name:
            lines.append(
                f"  - S3 bucket '{plan.bucket_name}' -> env/{plan.repo}/staging.env "
                "[AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_ENDPOINT_URL_S3, AWS_REGION, S3_BUCKET_NAME]"
            )
        if "auth" in plan.provisionable_features:
            closed = signup_open is False or (signup_open is None and bool(plan.signup_emails))
            if closed and not plan.signup_emails:
                raise ValueError("Closed sign-up needs at least one allowlist email.")
            emails = ", ".join(plan.signup_emails) if closed else "open to any email"
            lines.append(
                f"  - Auth sign-up ({emails}) -> env/{plan.repo}/staging.env "
                "[SIGNUP_OPEN, SIGNUP_ALLOWLIST, BETTER_AUTH_SECRET]"
            )
    else:
        lines.append("Resource Plane provisioning: none (no resource-backed features selected).")

    lines.append("")
    if "auth" in plan.all_features:
        closed = signup_open is False or (signup_open is None and bool(plan.signup_emails))
        lines.append(
            "Staging access: Sign-up is closed to SIGNUP_ALLOWLIST."
            if closed
            else "Staging access: Sign-up is open to any email (SIGNUP_OPEN=true)."
        )
    else:
        lines.append("Staging access: No auth feature selected; the Staging Environment will be publicly reachable.")
    if plan.unverified_features:
        lines.append(
            "Verification note: "
            + ", ".join(plan.unverified_features)
            + " have no package and cannot be recorded by `projects verify`."
        )
    return "\n".join(lines)


def planned_resources_summary(plan: AdoptionPlan) -> list[dict[str, str]]:
    resources: list[dict[str, str]] = []
    if "database" in plan.provisionable_features and plan.database_name:
        resources.append(
            {
                "feature": "database",
                "kind": "database",
                "name": plan.database_name,
                "env_keys": "DATABASE_URL",
            }
        )
    if "object-storage" in plan.provisionable_features and plan.bucket_name:
        resources.append(
            {
                "feature": "object-storage",
                "kind": "bucket",
                "name": plan.bucket_name,
                "env_keys": "AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_ENDPOINT_URL_S3, AWS_REGION, S3_BUCKET_NAME",
            }
        )
    if "auth" in plan.provisionable_features:
        resources.append(
            {
                "feature": "auth",
                "kind": "auth",
                "name": "sign-up open by default",
                "env_keys": "SIGNUP_OPEN, SIGNUP_ALLOWLIST, BETTER_AUTH_SECRET",
            }
        )
    return resources


def build_integration_prompt(
    *,
    owner: str,
    repo: str,
    features: Iterable[str],
    registry: FeatureRegistry,
    confirmation_sha256: str,
) -> str:
    """Build the Step-4 `$adopt-project` sandbox prompt (ADR 0138 step 4)."""
    feature_list = list(features)
    package_lines: list[str] = []
    verifiable: list[str] = []
    unverified: list[str] = []
    for fid in feature_list:
        entry = registry.features.get(fid)
        if entry is None:
            package_lines.append(f"- {fid}")
            continue
        if entry.package:
            verifiable.append(fid)
            url = registry.tarball_url(fid, entry.version) or ""
            package_lines.append(f"- {fid}: {entry.alias} -> {url} (package {entry.package} {entry.version})")
        elif entry.markers:
            verifiable.append(fid)
            package_lines.append(
                f"- {fid}: operator-chosen starter feature verified by its presence markers ({entry.version})"
            )
        else:
            unverified.append(fid)
            package_lines.append(f"- {fid}: operator-chosen non-package feature ({entry.version})")

    verify_cmd = f"modal-sandbox projects verify {repo}" + (f" {' '.join(verifiable)}" if verifiable else "")
    parts = [
        f"$adopt-project Integrate the operator-approved Factory Features into {owner}/{repo} on a new branch.",
        "",
        "Mode: integration-only.",
        f"Dashboard prerequisites complete (confirmed adoption sha256 `{confirmation_sha256}`):",
        f"- `projects connect {repo}` is already recorded in the Factory Host Project Store.",
        "- Feature selection was confirmed by the operator in the Factory Dashboard, and any required Resource Plane resources are already provisioned in `staging.env` on the Factory Host.",
        "- Do NOT re-run `connect`, do NOT re-ask for feature approval, and do NOT run `provision`, `verify`, or `pull-repo-env --name staging.env` inside this sandbox.",
        "",
        "Approved features to integrate (and no others):",
        *package_lines,
    ]
    if unverified:
        parts.extend(
            [
                "",
                f"Note: {', '.join(unverified)} have no package and cannot be passed to `projects verify`.",
            ]
        )
    parts.extend(
        [
            "",
            "Tasks:",
            "1. Run the Implementation Comparison check (`modal-sandbox projects compare areas` / `save` / `check`) if this is the project's first Project Adoption of these features and no Implementation Comparison is stored yet, without blocking integration.",
            "2. Add only the approved `@repo/*` release tarball dependencies above using `app-template/features.json`, install with pnpm 12+ or npm 11+ to commit the lockfile, and run `modal-sandbox projects sync "
            + repo
            + " --dir .`.",
            "3. Write project-owned glue matching the versioned references in `adopt-project`, replace the project's own implementation of each approved service while preserving product domain logic, and merge checks into `/api/health`.",
            "4. Run the project's typecheck, production build, and tests, review the diff for cleanliness and absence of credentials, open a pull request, and end by giving the operator the PR URL and the post-merge verification command:",
            f"   `{verify_cmd}`",
        ]
    )
    return "\n".join(parts)
