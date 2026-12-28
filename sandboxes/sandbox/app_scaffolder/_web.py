"""Web workspace assembly: dependency lines, glue files and environment files written once at scaffold time."""

from __future__ import annotations

import json
import re
import secrets
import shutil
from pathlib import Path

from sandbox.app_scaffolder._workspace import copy_tree

_THEME_BLOCK = re.compile(r"@theme\s*\{[^}]*\}\s*")
STYLING_IMPORT = '@import "@repo/styling/theme.css";\n'
# The Local Environment database of `docker-compose.db.yml` and the database package default.
LOCAL_DATABASE_URL = "postgres://postgres:postgres@localhost:5432/app"
# The same database as a container of docker-compose.yml reaches it when both compose files run as one project.
DOCKER_DATABASE_URL = "postgres://postgres:postgres@database:5432/app"


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _sorted(section: dict[str, str]) -> dict[str, str]:
    return dict(sorted(section.items()))


def apply_root_package_tokens(project_dir: Path, project_name: str, mobile_app: bool, skills: bool) -> None:
    """Replaces root package.json template placeholders for scripts and package name."""
    root_pkg_path = project_dir / "package.json"
    raw = root_pkg_path.read_text(encoding="utf-8").replace("{{PROJECT_NAME}}", project_name)

    extra_scripts = ""
    if mobile_app:
        extra_scripts += (
            ',\n    "mobile": "pnpm --filter @repo/mobile start"'
            ',\n    "mobile:tunnel": "pnpm --filter @repo/mobile tunnel"'
            ',\n    "mobile:android": "pnpm --filter @repo/mobile android"'
            ',\n    "mobile:build-apk": "pnpm --filter @repo/mobile build:apk"'
            ',\n    "mobile:serve": "pnpm --filter @repo/mobile serve:apk"'
        )
    if skills:
        extra_scripts += ',\n    "skills:update": "npx skills update -y"'

    root_pkg_path.write_text(raw.replace("{{EXTRA_ROOT_SCRIPTS}}", extra_scripts), encoding="utf-8")


def write_payload_files(template_dir: Path, project_dir: Path, *, db: bool) -> None:
    """Copy the starter's project-owned Dockerfile, compose and workspace files to the project root."""
    copy_tree(template_dir / "packages" / "web" / "payload", project_dir)
    if db:
        copy_tree(template_dir / "packages" / "db" / "payload", project_dir)


def apply_web_app(
    template_dir: Path,
    project_dir: Path,
    *,
    app_name: str,
    db: bool,
    auth: bool,
) -> None:
    """Writes the web app's dependency lines, the database and auth glue files, and the environment files."""
    web_dir = project_dir / "apps" / "web"
    web_pkg_path = web_dir / "package.json"
    web_pkg = json.loads(web_pkg_path.read_text(encoding="utf-8"))
    web_pkg["name"] = f"{app_name}-web"
    web_pkg["dependencies"].update({"@repo/styling": "workspace:*", "@repo/web": "workspace:*"})

    env_example_path = project_dir / ".env.example"
    env_example = env_example_path.read_text(encoding="utf-8")
    env_runtime = env_example

    css_path = web_dir / "app" / "globals.css"
    css = css_path.read_text(encoding="utf-8")
    if not _THEME_BLOCK.search(css):
        raise ValueError(f"{css_path} has no @theme block to replace with the styling import.")
    css_path.write_text(_THEME_BLOCK.sub(STYLING_IMPORT, css, count=1), encoding="utf-8")

    if db:
        copy_tree(template_dir / "apps" / "web" / "glue-db", web_dir)
        web_pkg["dependencies"]["@repo/db"] = "workspace:*"
        web_pkg["dependencies"]["drizzle-orm"] = "1.0.0-rc.4"
        web_pkg["devDependencies"]["drizzle-kit"] = "1.0.0-rc.4"
        web_pkg["scripts"]["db:generate"] = "drizzle-kit generate"
        web_pkg["scripts"]["db:migrate"] = "node scripts/migrate.mjs"

        local_db_line = (
            "\n# Database Connection (local: docker compose -f docker-compose.db.yml up -d --wait)\n"
            "# To run the app itself in Docker with that database (docker-compose.yml), use the service name\n"
            f"# `database` as the host, because `localhost` inside a container is the container: {DOCKER_DATABASE_URL}\n"
            "#   docker compose -f docker-compose.yml -f docker-compose.db.yml up -d --build --wait\n"
            "# It publishes the app on http://127.0.0.1:3000 only (WEB_PORT=<port> in this file changes the host port).\n"
            f"DATABASE_URL={LOCAL_DATABASE_URL}\n"
        )
        env_example += local_db_line
        env_runtime += local_db_line

    if auth:
        copy_tree(template_dir / "apps" / "web" / "glue-auth", web_dir)
        web_pkg["dependencies"]["@repo/auth"] = "workspace:*"
        web_pkg["dependencies"]["better-auth"] = "^1.7.3"
        auth_secret = secrets.token_urlsafe(32)
        allowlist = (
            "# Open sign-up for any email in local development. Before exposing this app publicly,\n"
            "# For closed sign-up, set SIGNUP_OPEN=false and list allowed emails in SIGNUP_ALLOWLIST (ADR 0178).\n"
            "SIGNUP_OPEN=true\n"
            "SIGNUP_ALLOWLIST=\n"
        )
        env_example += f"\n# Better Auth Secret\nBETTER_AUTH_SECRET=replace-with-32-char-random-secret\n{allowlist}"
        env_runtime += f"\n# Better Auth Secret\nBETTER_AUTH_SECRET={auth_secret}\n{allowlist}"

    web_pkg["dependencies"] = _sorted(web_pkg["dependencies"])
    web_pkg["devDependencies"] = _sorted(web_pkg["devDependencies"])
    _write_json(web_pkg_path, web_pkg)
    env_example_path.write_text(env_example, encoding="utf-8")
    env_path = project_dir / ".env"
    env_path.write_text(env_runtime, encoding="utf-8")
    try:
        env_path.chmod(0o600)
    except OSError:
        pass


def apply_mobile_packages(project_dir: Path, *, auth: bool) -> None:
    """Points the mobile client at the local workspace packages and adds auth storage in the same write."""
    mobile_pkg_path = project_dir / "apps" / "mobile" / "package.json"
    mobile_pkg = json.loads(mobile_pkg_path.read_text(encoding="utf-8"))
    mobile_pkg["dependencies"].update({"@repo/styling": "workspace:*", "@repo/web": "workspace:*"})
    if auth:
        mobile_pkg["dependencies"]["expo-secure-store"] = "~58.0.2"
    mobile_pkg["dependencies"] = _sorted(mobile_pkg["dependencies"])
    _write_json(mobile_pkg_path, mobile_pkg)
