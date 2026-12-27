"""Template materialization, skill filtering, and workspace setup for App Scaffolder."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from sandbox.app_scaffolder._contracts import AppScaffoldRequest, AppScaffoldResult
from sandbox.app_scaffolder._install import InstallOutcome, install_dependencies
from sandbox.app_scaffolder._project_agents import write_project_agents
from sandbox.app_scaffolder._project_readme import write_project_readme
from sandbox.app_scaffolder._web import (
    apply_mobile_packages,
    apply_root_package_tokens,
    apply_web_app,
    write_payload_files,
)
from sandbox.app_scaffolder._workspace import (
    copy_tree,
    initialize_git_repo,
    validate_target_dir,
)
from sandbox.config import resolve_factory_root

DEFAULT_SANDBOX_TEMPLATE_DIR = Path("/opt/app-template")
_STARTER_PACKAGES = ("web", "styling", "db", "auth")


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
    factory_skills = data.get("factorySkills", [])
    if not isinstance(factory_skills, list) or not all(
        isinstance(name, str) and name for name in factory_skills
    ):
        raise ValueError(
            f"Invalid skills manifest '{manifest_path}': 'factorySkills' must be a list of skill names."
        )
    overlap = sorted(set(data["skills"]) & set(factory_skills))
    if overlap:
        raise ValueError(
            f"Invalid skills manifest '{manifest_path}': skills listed twice: {', '.join(overlap)}."
        )
    return data


def _copy_starter_package(template_dir: Path, project_dir: Path, name: str) -> None:
    """Copy one blueprint source package into the project as an editable local workspace module."""
    source = template_dir / "packages" / name
    destination = project_dir / "packages" / name
    copy_tree(source / "src", destination / "src")
    if (source / "migrations").is_dir():
        copy_tree(source / "migrations", destination / "migrations")
    for file_name in ("tsconfig.json", "tsconfig.build.json"):
        if (source / file_name).is_file():
            destination.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / file_name, destination / file_name)
    if (source / "README.md").is_file():
        destination.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / "README.md", destination / "README.md")
    manifest = json.loads((source / "package.json").read_text(encoding="utf-8"))
    manifest["name"] = f"@repo/{name}"
    manifest["version"] = "0.1.0"
    manifest["private"] = True
    manifest.pop("files", None)
    manifest.pop("repository", None)
    manifest["scripts"] = {
        key: value for key, value in manifest.get("scripts", {}).items()
        if key in ("build", "typecheck")
    }
    dev = manifest.get("devDependencies")
    if isinstance(dev, dict):
        dev.pop("vitest", None)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "package.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def _copy_starter_packages(template_dir: Path, project_dir: Path, *, db: bool, auth: bool) -> None:
    selected = [name for name in _STARTER_PACKAGES if name not in ("db", "auth") or (db if name == "db" else auth)]
    for name in selected:
        _copy_starter_package(template_dir, project_dir, name)


def _apply_mobile_app(
    template_dir: Path,
    project_dir: Path,
    project_name: str,
    auth: bool,
) -> None:
    """Copies apps/mobile, parameterizes app.json identifiers, and applies optional auth overlay."""
    mobile_dir = project_dir / "apps" / "mobile"
    copy_tree(template_dir / "apps" / "mobile" / "base", mobile_dir)
    apply_mobile_packages(project_dir, auth=auth)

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


def _skill_names(template_dir: Path) -> list[str]:
    manifest = load_skills_manifest(template_dir)
    return [*manifest["skills"], *manifest.get("factorySkills", [])]


def _apply_skills_bundle(template_dir: Path, project_dir: Path, skills_source_dir: Path) -> None:
    """Copies allowlisted Matt Pocock and factory-owned skills, filtered skills-lock.json, and agent docs."""
    manifest = load_skills_manifest(template_dir)
    expected_source = manifest.get("source")
    upstream_skills: list[str] = manifest["skills"]
    factory_skills: list[str] = manifest.get("factorySkills", [])

    lock_data = json.loads((skills_source_dir / "skills-lock.json").read_text(encoding="utf-8"))
    all_locks = lock_data.get("skills", {})
    filtered_locks: dict[str, Any] = {}

    src_skills_root = skills_source_dir / ".agents" / "skills"
    dest_skills_root = project_dir / ".agents" / "skills"
    for skill_name in upstream_skills:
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

    for skill_name in factory_skills:
        src_skill = src_skills_root / skill_name
        if not src_skill.is_dir():
            raise FileNotFoundError(f"Factory skill '{skill_name}' missing from {src_skills_root}")
        copy_tree(src_skill, dest_skills_root / skill_name)

    filtered_lock_payload = {
        "version": lock_data.get("version", 2),
        "skills": filtered_locks,
    }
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
    """Materializes the App Template into req.project_dir as ordinary project-owned files."""
    if req.auth and not req.db:
        raise ValueError("--auth requires --db: authentication persists to the database (ADR 0139).")
    template_dir = resolve_app_template_dir(req.template_dir)
    skills_source_dir = resolve_skills_source_dir(template_dir, req.skills_source_dir) if req.skills else None

    project_dir = req.project_dir.resolve()
    reused_existing_git = validate_target_dir(project_dir, force=req.force)
    project_dir.mkdir(parents=True, exist_ok=True)

    copy_tree(template_dir / "base", project_dir, merge_gitignore=reused_existing_git)
    apply_root_package_tokens(project_dir, req.project_name, req.mobile_app, req.skills)

    copy_tree(template_dir / "apps" / "web" / "base", project_dir / "apps" / "web")
    write_payload_files(template_dir, project_dir, db=req.db)
    _copy_starter_packages(template_dir, project_dir, db=req.db, auth=req.auth)
    apply_web_app(
        template_dir,
        project_dir,
        app_name=sanitize_identifiers(req.project_name)[0],
        db=req.db,
        auth=req.auth,
    )

    if req.mobile_app:
        _apply_mobile_app(template_dir, project_dir, req.project_name, auth=req.auth)

    write_project_readme(
        project_dir,
        req.project_name,
        database=req.db,
        auth=req.auth,
        mobile=req.mobile_app,
    )

    if req.skills and skills_source_dir is not None:
        _apply_skills_bundle(template_dir, project_dir, skills_source_dir)

    write_project_agents(
        project_dir,
        database=req.db,
        auth=req.auth,
        mobile=req.mobile_app,
        skills=_skill_names(template_dir) if req.skills else None,
    )

    outcome = InstallOutcome()
    if req.install:
        outcome = install_dependencies(project_dir)

    git_initialized = False
    git_committed = False
    if req.git:
        git_initialized, git_committed = initialize_git_repo(project_dir, reused_existing_git)

    head = subprocess.run(
        ["git", "-C", str(project_dir), "rev-parse", "--verify", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    branch = subprocess.run(
        ["git", "-C", str(project_dir), "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=False,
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
        git_commit=head.stdout.strip() if head.returncode == 0 else None,
        git_branch=branch.stdout.strip() if branch.returncode == 0 and branch.stdout.strip() else None,
        install_message=outcome.message,
    )
