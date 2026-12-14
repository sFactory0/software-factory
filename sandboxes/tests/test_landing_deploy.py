"""Regression tests for the landing-page Cloudflare Pages target (ADR 0209)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "deploy-landing.sh"


def _deploy_root(tmp_path: Path, dotenv: str) -> Path:
    root = tmp_path / "factory"
    (root / "scripts").mkdir(parents=True)
    (root / "landing").mkdir()
    (root / "landing" / "index.html").write_text("<h1>Landing</h1>\n", encoding="utf-8")
    shutil.copy2(SCRIPT, root / "scripts" / "deploy-landing.sh")
    (root / ".env").write_text(dotenv, encoding="utf-8")
    return root


def _dry_run(root: Path, **env_overrides: str) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("CLOUDFLARE_")}
    env.update(env_overrides)
    return subprocess.run(
        ["bash", str(root / "scripts" / "deploy-landing.sh"), "--dry-run"],
        cwd=root,
        env=env,
        capture_output=True,
        check=False,
        text=True,
    )


def test_docs_pages_key_never_targets_the_landing_deploy(tmp_path):
    root = _deploy_root(
        tmp_path,
        "CLOUDFLARE_PAGES_PROJECT=modal-sandboxes-docs\nCLOUDFLARE_PAGES_BRANCH=staging\n",
    )
    result = _dry_run(root)

    assert result.returncode == 0, result.stderr
    assert "--project-name=software-factory-landing" in result.stdout
    assert "--branch=main" in result.stdout
    assert "modal-sandboxes-docs" not in result.stdout
    assert "CLOUDFLARE_PAGES_PROJECT configures Factory Docs" in result.stderr


def test_landing_keys_select_the_landing_project_and_branch(tmp_path):
    root = _deploy_root(
        tmp_path,
        "CLOUDFLARE_LANDING_PAGES_PROJECT=software-factory-landing-preview\n"
        "CLOUDFLARE_LANDING_PAGES_BRANCH=preview\n",
    )
    result = _dry_run(root)

    assert result.returncode == 0, result.stderr
    assert "--project-name=software-factory-landing-preview" in result.stdout
    assert "--branch=preview" in result.stdout


def test_exported_landing_key_wins_over_dotenv(tmp_path):
    root = _deploy_root(
        tmp_path,
        "CLOUDFLARE_LANDING_PAGES_PROJECT=from-dotenv\n"
        "CLOUDFLARE_LANDING_PAGES_BRANCH=dotenv-branch\n",
    )
    result = _dry_run(
        root,
        CLOUDFLARE_LANDING_PAGES_PROJECT="from-environment",
        CLOUDFLARE_LANDING_PAGES_BRANCH="environment-branch",
    )

    assert result.returncode == 0, result.stderr
    assert "--project-name=from-environment" in result.stdout
    assert "--branch=environment-branch" in result.stdout
