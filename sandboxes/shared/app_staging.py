"""Modal image staging helpers for the App Template blueprint."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import modal
from sandbox.app_scaffolder._release import ATTESTATION_FILE, create_staging_attestation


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

    attestation = create_staging_attestation(tmpl_dir)
    if attestation:
        marker_dir = Path(tempfile.gettempdir()) / "software-factory-app-template-release"
        marker_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        marker_name = f"{attestation['tree_sha256']}.json"
        attestation_file = marker_dir / marker_name
        temp_file = attestation_file.with_suffix(f".{os.getpid()}.tmp")
        temp_file.write_text(json.dumps(attestation, sort_keys=True) + "\n", encoding="utf-8")
        temp_file.replace(attestation_file)
        image = image.add_local_file(
            attestation_file,
            f"{remote_app_template_dir}/{ATTESTATION_FILE}",
            copy=True,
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
