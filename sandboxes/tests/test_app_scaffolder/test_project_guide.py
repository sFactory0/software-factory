"""A scaffold starts from a fresh clone and an agent can see what it owns without prior context."""

from __future__ import annotations

from pathlib import Path

import pytest

from sandbox.app_scaffolder import AppScaffoldRequest, scaffold_app

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def scaffold(tmp_path: Path, app_template: Path):
    def create(name: str, **options):
        options = {"install": False, "git": False, "db": True, "auth": True, "skills": True, **options}
        return scaffold_app(AppScaffoldRequest(
            project_name=name,
            project_dir=tmp_path / name,
            template_dir=app_template,
            skills_source_dir=ROOT,
            **options,
        ))

    return create


def test_the_readme_starts_a_fresh_clone_without_an_existing_env(scaffold):
    project = scaffold("fresh-clone").project_dir
    readme = (project / "README.md").read_text(encoding="utf-8")

    for command in (
        "cp .env.example .env",
        "pnpm install",
        "docker compose -f docker-compose.db.yml up -d --wait",
        "pnpm --filter ./apps/web db:migrate",
        "pnpm dev",
    ):
        assert command in readme, f"README lost the fresh-clone command: {command}"
    assert "/api/health" in readme
    assert "BETTER_AUTH_SECRET" in readme
    assert (project / ".env.example").is_file()
    assert (project / ".env").is_file()


@pytest.mark.parametrize("skills", [True, False], ids=["with-skills", "without-skills"])
def test_agents_names_the_starting_report_workflows_and_ownership(scaffold, skills):
    project = scaffold(f"agent-guide-{skills}", skills=skills).project_dir
    agents = (project / "AGENTS.md").read_text(encoding="utf-8")

    assert "<!-- factory-project:start -->" in agents
    assert "<!-- factory-project:end -->" in agents
    assert "modal-sandbox projects status <repo> --dir ." in agents
    for skill in ("modify-project", "maintain-project", "deploy-project", "report-bug"):
        assert f"{skill}/SKILL.md" in agents
    assert "cp .env.example .env" in agents
    assert "`Dockerfile` (web 1.3.0)" in agents
    assert "`apps/web/drizzle.config.ts` (database 1.2.0)" in agents
    assert "`apps/web/db/index.ts`" in agents
    assert "Never put Factory Host credentials" in agents
    assert "Factory-Owned" in agents
    if skills:
        assert "Use `pnpm` instead of `npm`." in agents, "the starter AGENTS.md instructions were replaced"


def test_a_web_only_scaffold_has_no_false_factory_ownership_entries(scaffold):
    project = scaffold(
        "web-only", db=False, auth=False, skills=True
    ).project_dir
    agents = (project / "AGENTS.md").read_text(encoding="utf-8")

    assert "`@repo/web` (web 1.3.0)" in agents
    assert "`apps/web/db/index.ts`" not in agents
    assert "`apps/web/lib/auth.ts`" not in agents
    assert "`apps/web/drizzle.config.ts`" not in agents
    assert "`.github/workflows/factory-image.yml` (web 1.3.0)" in agents
