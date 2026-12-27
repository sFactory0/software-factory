"""Modal image staging helpers for the App Template blueprint."""

from __future__ import annotations

import json
from pathlib import Path

import modal


def stage_app_template_into_image(
    image: modal.Image,
    template_dir: Path | None = None,
    factory_root: Path | None = None,
    *,
    copy: bool = True,
    remote_app_template_dir: str = "/opt/app-template",
) -> modal.Image:
    """Bakes App Template files and allowlisted Matt Pocock skills into /opt/app-template."""
    repo_root = Path(__file__).resolve().parent.parent
    default_dir = repo_root.parent / "app-template"
    tmpl_dir = template_dir or (default_dir if default_dir.is_dir() else Path(remote_app_template_dir))
    if not (tmpl_dir / "base").is_dir():
        return image

    image = image.add_local_dir(
        tmpl_dir,
        remote_app_template_dir,
        copy=copy,
        ignore=[".git", "**/.git", "node_modules", "**/node_modules", ".next", "**/.next",
                "_skills_source", "__pycache__", "**/__pycache__"],
    )

    pre_staged = tmpl_dir / "_skills_source"
    src_root = pre_staged if (pre_staged / ".agents" / "skills").is_dir() else (factory_root or tmpl_dir.parent)
    manifest_file = tmpl_dir / "skills.json"
    skills_dir = src_root / ".agents" / "skills"
    lock_file = src_root / "skills-lock.json"
    if manifest_file.is_file() and skills_dir.is_dir() and lock_file.is_file():
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        allowlisted = [
            s
            for s in [*manifest.get("skills", []), *manifest.get("factorySkills", [])]
            if (skills_dir / s).is_dir()
        ]
        if allowlisted:
            patterns = [p for name in allowlisted for p in (name, f"{name}/**")]
            image = image.add_local_dir(
                skills_dir,
                f"{remote_app_template_dir}/_skills_source/.agents/skills",
                copy=copy,
                ignore=~modal.FilePatternMatcher(*patterns),
            )
        image = image.add_local_file(
            lock_file, f"{remote_app_template_dir}/_skills_source/skills-lock.json", copy=copy
        )
        agent_docs_dir = src_root / "docs" / "agents"
        if agent_docs_dir.is_dir():
            image = image.add_local_dir(
                agent_docs_dir,
                f"{remote_app_template_dir}/_skills_source/docs/agents",
                copy=copy,
            )
    return image
