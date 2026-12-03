"""Template materialization, skill filtering, and workspace setup for App Scaffolder."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sandbox.app_scaffolder._features import (
    AdoptedFeature,
    package_dependencies,
    select_features,
    write_local_payload,
)
from sandbox.app_scaffolder._install import InstallOutcome, install_and_sync
from sandbox.app_scaffolder._release import TemplateRelease, inspect_template_release
from sandbox.app_scaffolder._web import apply_mobile_packages, apply_root_package_tokens, apply_web_app
from sandbox.app_scaffolder._workspace import copy_tree, initialize_git_repo, validate_target_dir
from sandbox.config import resolve_factory_root

DEFAULT_SANDBOX_TEMPLATE_DIR = Path("/opt/app-template")


@dataclass
class CloudWiringOptions:
    """Opt-in cloud automation options executed after local template scaffolding."""

    github: bool = False
    public_repo: bool = False
    repo_name: str | None = None
    org_name: str | None = None
    provision_db: bool = False
    provision_s3: bool = False
    launch: bool = False
    vm: bool = False
    profile: str | None = None
    mobile_app: bool = False
    deploy: bool = False
    subdomain: str | None = None
    base_domain: str | None = None
    skip_migrate: bool = False
    app_template_release: dict[str, str] | None = None
    app_template_verified: bool = False
    # Feature id -> Feature Version of every feature the scaffold adopted (ADR 0135); set by the caller from the result.
    adopted_features: dict[str, str] = field(default_factory=dict)


@dataclass
class AppScaffoldRequest:
    """Configuration options controlling App Template materialization."""

    project_name: str
    project_dir: Path
    mobile_app: bool = False
    db: bool = True
    auth: bool = True
    skills: bool = True
    install: bool = True
    git: bool = True
    force: bool = False
    template_dir: Path | None = None
    skills_source_dir: Path | None = None


@dataclass
class AppScaffoldResult:
    """Result summary emitted after materializing an application workspace."""

    project_name: str
    project_dir: Path
    mobile_app: bool
    db: bool
    auth: bool
    skills: bool
    installed_deps: bool
    git_initialized: bool
    git_committed: bool
    reused_existing_git: bool
    template_dir: Path
    template_release: TemplateRelease | None
    template_release_error: str | None
    git_commit: str | None
    git_branch: str | None
    features: tuple[AdoptedFeature, ...] = ()
    install_message: str | None = None
    install_notes: tuple[str, ...] = ()
    payload_resynced: tuple[str, ...] = ()


def sanitize_identifiers(project_name: str) -> tuple[str, str, str]:
    """Derives Expo slug, URL scheme, and reverse-DNS mobile package ID from project_name."""
    raw = project_name.strip().lower()
    slug = re.sub(r"[^a-z0-9-]+", "-", raw).strip("-") or "base-app"
    alnum = re.sub(r"[^a-z0-9]+", "", slug)
    if not alnum or alnum[0].isdigit():
        alnum = f"app{alnum}"
    return slug, alnum, f"com.app.{alnum}"


def resolve_app_template_dir(explicit_dir: Path | None = None) -> Path:
    """Locates the App Template directory from explicit arg, env, repo root, or sandbox image."""
    candidates: list[Path] = []
    if explicit_dir is not None:
        candidates.append(explicit_dir)
    env_dir = os.environ.get("APP_TEMPLATE_DIR")
    if env_dir:
        candidates.append(Path(env_dir).expanduser())
    factory_root = resolve_factory_root()
    candidates.append(factory_root / "app-template")
    candidates.append(DEFAULT_SANDBOX_TEMPLATE_DIR)

    for candidate in candidates:
        if (candidate / "base").is_dir():
            return candidate
    raise FileNotFoundError(
        "App Template directory not found. Expected 'app-template/base' under factory root, "
        "APP_TEMPLATE_DIR, or /opt/app-template."
    )


def resolve_skills_source_dir(
    template_dir: Path,
    explicit_dir: Path | None = None,
) -> Path:
    """Locates the canonical skills and agent-docs source tree for --skills scaffolding."""
    candidates: list[Path] = []
    if explicit_dir is not None:
        candidates.append(explicit_dir)
    candidates.append(template_dir / "_skills_source")
    candidates.append(resolve_factory_root())
    candidates.append(template_dir.parent)

    for candidate in candidates:
        if (candidate / ".agents" / "skills").is_dir() and (candidate / "skills-lock.json").is_file():
            return candidate
    raise FileNotFoundError(
        "Canonical skills source not found. Expected '.agents/skills' and 'skills-lock.json' "
        "in factory root or staged '_skills_source'."
    )


def load_skills_manifest(template_dir: Path) -> dict[str, Any]:
    """Loads and validates the App Template skills allowlist manifest (skills.json)."""
    manifest_path = template_dir / "skills.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Skills manifest not found: {manifest_path}")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data.get("skills"), list) or not data["skills"]:
        raise ValueError(f"Invalid skills manifest '{manifest_path}': 'skills' must be a non-empty list.")
    return data


def _apply_mobile_app(
    template_dir: Path, project_dir: Path, project_name: str, auth: bool, packages: dict[str, str],
) -> None:
    """Copies apps/mobile, parameterizes app.json identifiers, and applies optional auth overlay."""
    mobile_dir = project_dir / "apps" / "mobile"
    copy_tree(template_dir / "apps" / "mobile" / "base", mobile_dir)
    apply_mobile_packages(project_dir, packages)

    app_json_path = mobile_dir / "app.json"
    if app_json_path.is_file():
        slug, scheme, package_id = sanitize_identifiers(project_name)
        app_json = json.loads(app_json_path.read_text(encoding="utf-8"))
        expo = app_json.setdefault("expo", {})
        expo["name"] = project_name
        expo["slug"] = slug
        expo["scheme"] = scheme
        expo.setdefault("ios", {})["bundleIdentifier"] = package_id
        expo.setdefault("android", {})["package"] = package_id
        app_json_path.write_text(json.dumps(app_json, indent=2) + "\n", encoding="utf-8")

    if auth:
        copy_tree(template_dir / "apps" / "mobile" / "overlay-auth", mobile_dir)
        mobile_pkg_path = mobile_dir / "package.json"
        mobile_pkg = json.loads(mobile_pkg_path.read_text(encoding="utf-8"))
        mobile_pkg["dependencies"]["expo-secure-store"] = "~58.0.2"
        mobile_pkg_path.write_text(json.dumps(mobile_pkg, indent=2) + "\n", encoding="utf-8")


def _apply_skills_bundle(template_dir: Path, project_dir: Path, skills_source_dir: Path) -> None:
    """Copies allowlisted Matt Pocock skills, filtered skills-lock.json, and agent docs."""
    manifest = load_skills_manifest(template_dir)
    expected_source = manifest.get("source")
    allowlisted: list[str] = manifest["skills"]

    lock_data = json.loads((skills_source_dir / "skills-lock.json").read_text(encoding="utf-8"))
    all_locks = lock_data.get("skills", {})
    filtered_locks: dict[str, Any] = {}

    src_skills_root = skills_source_dir / ".agents" / "skills"
    dest_skills_root = project_dir / ".agents" / "skills"
    for skill_name in allowlisted:
        src_skill = src_skills_root / skill_name
        if not src_skill.is_dir():
            raise FileNotFoundError(f"Allowlisted skill '{skill_name}' missing from {src_skills_root}")
        lock_entry = all_locks.get(skill_name)
        if lock_entry is not None:
            if expected_source and lock_entry.get("source") != expected_source:
                raise ValueError(
                    f"Skill '{skill_name}' has source '{lock_entry.get('source')}', expected '{expected_source}'."
                )
            filtered_locks[skill_name] = lock_entry
        copy_tree(src_skill, dest_skills_root / skill_name)

    filtered_lock_payload = {"version": lock_data.get("version", 2), "skills": filtered_locks}
    (project_dir / "skills-lock.json").write_text(
        json.dumps(filtered_lock_payload, indent=2) + "\n",
        encoding="utf-8",
    )

    src_docs_dir = skills_source_dir / "docs" / "agents"
    dest_docs_dir = project_dir / "docs" / "agents"
    for doc_name in manifest.get("agentDocs", []):
        doc_path = src_docs_dir / doc_name
        if doc_path.is_file():
            copy_tree(doc_path, dest_docs_dir / doc_name)

    copy_tree(template_dir / "skills-starter", project_dir)


def scaffold_app(req: AppScaffoldRequest) -> AppScaffoldResult:
    """Materializes the App Template into req.project_dir according to selected options.

    The starter pages and glue files are written once from the template. Everything Factory-Owned arrives as
    release-tarball dependencies under `@repo/*` (ADR 0141), so there is nothing else to copy: the payload files
    come from the template's own packages until `pnpm install` makes the installed packages available to `sync`.
    """
    from sandbox.projects._registry import load_registry

    template_dir = resolve_app_template_dir(req.template_dir)
    staged_template = template_dir.resolve() == DEFAULT_SANDBOX_TEMPLATE_DIR.resolve()
    template_release, template_release_error = inspect_template_release(
        template_dir, allow_staged_attestation=staged_template,
    )
    registry = load_registry(template_dir)
    adopted = select_features(registry, db=req.db, auth=req.auth, mobile_app=req.mobile_app, skills=req.skills)
    packages = package_dependencies(registry, adopted)
    skills_source_dir = resolve_skills_source_dir(template_dir, req.skills_source_dir) if req.skills else None

    project_dir = req.project_dir.resolve()
    reused_existing_git = validate_target_dir(project_dir, force=req.force)
    project_dir.mkdir(parents=True, exist_ok=True)

    copy_tree(template_dir / "base", project_dir, merge_gitignore=reused_existing_git)
    apply_root_package_tokens(project_dir, req.project_name, req.mobile_app, req.skills)
    write_local_payload(template_dir, project_dir, registry, adopted)

    copy_tree(template_dir / "apps" / "web" / "base", project_dir / "apps" / "web")
    apply_web_app(
        template_dir, project_dir, app_name=sanitize_identifiers(req.project_name)[0],
        packages=packages, db=req.db, auth=req.auth,
    )

    if req.mobile_app:
        _apply_mobile_app(template_dir, project_dir, req.project_name, auth=req.auth, packages=packages)

    if req.skills and skills_source_dir is not None:
        _apply_skills_bundle(template_dir, project_dir, skills_source_dir)

    outcome = InstallOutcome()
    if req.install:
        outcome = install_and_sync(project_dir, registry)

    git_initialized = False
    git_committed = False
    if req.git:
        git_initialized, git_committed = initialize_git_repo(project_dir, reused_existing_git)

    head = subprocess.run(
        ["git", "-C", str(project_dir), "rev-parse", "--verify", "HEAD"],
        capture_output=True, text=True, check=False,
    )
    branch = subprocess.run(
        ["git", "-C", str(project_dir), "branch", "--show-current"],
        capture_output=True, text=True, check=False,
    )
    return AppScaffoldResult(
        project_name=req.project_name,
        project_dir=project_dir,
        mobile_app=req.mobile_app,
        db=req.db,
        auth=req.auth,
        skills=req.skills,
        installed_deps=outcome.installed,
        git_initialized=git_initialized,
        git_committed=git_committed,
        reused_existing_git=reused_existing_git,
        template_dir=template_dir,
        template_release=template_release,
        template_release_error=template_release_error,
        git_commit=head.stdout.strip() if head.returncode == 0 else None,
        git_branch=branch.stdout.strip() if branch.returncode == 0 and branch.stdout.strip() else None,
        features=tuple(adopted),
        install_message=outcome.message,
        install_notes=outcome.notes,
        payload_resynced=outcome.resynced,
    )
