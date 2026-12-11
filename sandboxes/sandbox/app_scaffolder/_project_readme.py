"""Generate the project's portable local development guide from selected scaffold features."""

from __future__ import annotations

from pathlib import Path


# The Local Environment commands a fresh checkout runs, in order (used by README.md and AGENTS.md).
def local_setup_commands(*, database: bool, auth: bool, mobile: bool) -> list[str]:
    """The ordinary local run commands for the features create-app materialized."""
    commands = ["cp .env.example .env", "pnpm install"]
    if database:
        commands.extend([
            "docker compose -f docker-compose.db.yml up -d --wait",
            "pnpm --filter ./apps/web db:migrate",
        ])
    commands.append("pnpm dev")
    return commands


def write_project_readme(
    project_dir: Path,
    project_name: str,
    *,
    database: bool,
    auth: bool,
    mobile: bool,
) -> None:
    """Write ordinary local run instructions for the features materialized by create-app."""
    setup_commands = "\n".join(["```bash", *local_setup_commands(database=database, auth=auth, mobile=mobile), "```"])

    services = (
        "This project uses a local PostgreSQL 16 database. Docker must be running before the database command. "
        "Set `DATABASE_URL` in `.env` when using a different database."
        if database
        else "This scaffold does not start a database."
    )
    auth_note = (
        "A fresh checkout has no `.env`: copy `.env.example` on the first run. The example contains the placeholder "
        "`BETTER_AUTH_SECRET`; replace it with a local secret before using authentication. Local sign-up is open by "
        "default (`SIGNUP_OPEN=true`). Staging sign-up is also open by default; choose a closed allowlist before "
        "using it with real users. When running the web app on another local port, set `NEXT_PUBLIC_APP_URL` in "
        "`.env` to the same localhost URL."
        if auth
        else "A fresh checkout has no `.env`: copy `.env.example` on the first run. This scaffold does not include authentication."
    )
    mobile_note = (
        "For the Expo client, open another terminal and run `pnpm mobile`. Set `EXPO_PUBLIC_API_URL` in `.env` "
        "to the web server address reachable by the device."
        if mobile
        else ""
    )
    managed = ["`Dockerfile`", "`.dockerignore`", "`docker-compose.yml`", "`pnpm-workspace.yaml`"]
    if database:
        managed.extend(["`docker-compose.db.yml`", "`apps/web/drizzle.config.ts`"])
    manage_note = (
        "The factory maintains "
        + ", ".join(managed)
        + ". Treat these as Factory-Owned files; change them through a Factory Feature upgrade and "
        "`modal-sandbox projects sync`. Keep application behavior, migrations and project-owned glue in this repository."
    )

    content = f"""# {project_name}

This repository was created from the Software Factory App Template. Its build and local run files are committed here so it can be used without access to the Factory Host.

## Run locally

Requirements: Node.js 20.9+ and pnpm 12.25.1. {services}

{setup_commands}

The web app is available at <http://localhost:3000> and its health route at <http://localhost:3000/api/health>. For a Development Sandbox preview using another port, run `PORT=<port> pnpm dev` and open that port in the T3 Code browser.

{auth_note}

{mobile_note}

## Change the application

The application code, project database migrations, and project-owned glue belong to this repository. Use its available design and implementation skills, run the checks that cover your change, and review changes in a pull request. When working in a Software Factory Development Sandbox, the [`modify-project` skill](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/modify-project/SKILL.md) coordinates this workflow; the [Factory Project workflow guide](https://github.com/YoungMahesh/software-factory/blob/main/docs/guides/project-workflows.md) lists every entry skill.

{manage_note}

## Deploy

To deploy through Software Factory, adopt this repository as a Factory Project if it is not registered, then use the shared `deploy-project` skill. It provisions only resources you approve and verifies the merged default branch before recording Factory Features. Keep staging credentials out of the repository and Development Sandboxes.
"""
    (project_dir / "README.md").write_text(content, encoding="utf-8")
