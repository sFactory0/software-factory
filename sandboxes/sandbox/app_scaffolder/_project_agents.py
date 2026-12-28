"""Generate the Project section of a scaffolded project's AGENTS.md."""

from __future__ import annotations

from pathlib import Path

from sandbox.app_scaffolder._project_readme import local_setup_commands

START = "<!-- factory-project:start -->"
END = "<!-- factory-project:end -->"
WORKFLOW_GUIDE = (
    "https://github.com/YoungMahesh/software-factory/blob/main/docs/guides/project-workflows.md"
)
SKILL_ROOT = "https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills"


def project_section(
    *,
    database: bool,
    auth: bool,
    mobile: bool,
    skills: list[str] | None,
) -> str:
    """The project-owned starting guide a new agent reads before touching the project."""
    setup = "\n".join(local_setup_commands(database=database, auth=auth, mobile=mobile))
    secret_note = (
        " The example contains the placeholder `BETTER_AUTH_SECRET`; replace it with a local secret."
        if auth
        else ""
    )
    skill_lines = (
        "\n".join(f"- `.agents/skills/{name}/SKILL.md`" for name in skills)
        if skills
        else "- No optional agent skills were copied into this repository."
    )
    packages = ["@repo/web", "@repo/styling"]
    if database:
        packages.append("@repo/db")
    if auth:
        packages.append("@repo/auth")
    package_line = ", ".join(f"`{package}`" for package in packages)

    return f"""{START}
## Project

This repository was created by Software Factory from its App Template. Every file here is project-owned and can be edited directly: the web and mobile apps, the local workspace packages ({package_line}), the glue files, the build, test, compose, Dockerfile and deployment files, and the agent skills. There is no separate payload, manifest or upgrade step.

### Choose the workflow

| Goal | Skill |
| --- | --- |
| Change application behavior | [`modify-project`]({SKILL_ROOT}/modify-project/SKILL.md) |
| Run the application locally | [`run-app`]({SKILL_ROOT}/run-app/SKILL.md) |
| Prepare a project checkout and local environment | [`run-project`]({SKILL_ROOT}/run-project/SKILL.md) |
| Deploy to the Factory Host | [`deploy-project`]({SKILL_ROOT}/deploy-project/SKILL.md) |
| Review and open a pull request | [`create-pr`]({SKILL_ROOT}/create-pr/SKILL.md) |
| Report a failed factory step | [`report-bug`]({SKILL_ROOT}/report-bug/SKILL.md) |

The full lifecycle map is the [project workflow guide]({WORKFLOW_GUIDE}).

### Included agent skills

{skill_lines}

### Run locally

```bash
{setup}
```

A fresh checkout has no `.env`; `cp .env.example .env` creates it.{secret_note}
The web app answers at <http://localhost:3000> and its health route at <http://localhost:3000/api/health>.

### Credentials

Keep local values in untracked `.env`. Never put Factory Host credentials, Staging Credentials, `staging.env`, or the Resource Plane admin token in this repository or in a Development Sandbox.
{END}
"""


def write_project_agents(
    project_dir: Path,
    *,
    database: bool,
    auth: bool,
    mobile: bool,
    skills: list[str] | None,
) -> None:
    """Append the Project section, or replace its previous version, without touching project-owned instructions."""
    section = project_section(database=database, auth=auth, mobile=mobile, skills=skills)
    path = project_dir / "AGENTS.md"
    if path.is_file():
        existing = path.read_text(encoding="utf-8")
        if START in existing and END in existing:
            start = existing.index(START)
            end = existing.index(END, start) + len(END)
            content = existing[:start] + section.rstrip("\n") + existing[end:]
        else:
            content = existing.rstrip("\n") + "\n\n" + section
    else:
        content = section
    path.write_text(content, encoding="utf-8")
