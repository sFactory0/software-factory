"""Generate the Factory Project section of a scaffolded project's AGENTS.md."""

from __future__ import annotations

from pathlib import Path

from sandbox.app_scaffolder._features import AdoptedFeature
from sandbox.app_scaffolder._project_readme import local_setup_commands
from sandbox.projects._registry import FeatureRegistry

START = "<!-- factory-project:start -->"
END = "<!-- factory-project:end -->"
WORKFLOW_GUIDE = (
    "https://github.com/YoungMahesh/software-factory/blob/main/docs/guides/project-workflows.md"
)
SKILL_ROOT = "https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills"


def _glue_files(*, database: bool, auth: bool) -> list[str]:
    """The files create-app writes once from its glue folders; the project owns them afterwards."""
    files = ["apps/web/app/page.tsx", "apps/web/app/layout.tsx"]
    if database:
        files.extend([
            "apps/web/db/index.ts",
            "apps/web/db/schema.ts",
            "apps/web/scripts/migrate.mjs",
            "apps/web/app/api/health/route.ts",
        ])
    if auth:
        files.extend([
            "apps/web/lib/auth.ts",
            "apps/web/lib/auth-client.ts",
            "apps/web/app/api/auth/[...all]/route.ts",
        ])
    return files


def _ownership_lines(registry: FeatureRegistry, adopted: list[AdoptedFeature]) -> list[str]:
    lines: list[str] = []
    for item in adopted:
        feature = registry.features[item.feature_id]
        for path in feature.payload_for(item.version):
            lines.append(f"- `{path}` ({item.feature_id} {item.version})")
    return lines


def factory_project_section(
    registry: FeatureRegistry,
    adopted: list[AdoptedFeature],
    *,
    database: bool,
    auth: bool,
    mobile: bool,
) -> str:
    """The feature-aware starting guide a new agent reads before touching the project."""
    setup = "\n".join(local_setup_commands(database=database, auth=auth, mobile=mobile))
    payload = _ownership_lines(registry, adopted)
    owned = "\n".join(payload) if payload else "- This scaffold has no synced payload files."
    glue = "\n".join(f"- `{path}`" for path in _glue_files(database=database, auth=auth))
    secret_note = (
        " The example contains the placeholder `BETTER_AUTH_SECRET`; replace it with a local secret."
        if auth
        else ""
    )
    packages = []
    for item in adopted:
        feature = registry.features[item.feature_id]
        if feature.alias is not None:
            packages.append(f"`{feature.alias}` ({item.feature_id} {item.version})")
    package_line = (
        "Factory packages are installed as " + ", ".join(packages) + ".\n"
        if packages
        else "This scaffold has no Factory packages installed.\n"
    )

    return f"""{START}
## Factory Project

This repository was created by Software Factory. Its recorded features, verified commit, environments, and
deployment state live in the Factory Host's Project Store, not in this repository. Start every task with:

```bash
modal-sandbox projects status <repo> --dir .
```

Here `<repo>` is the GitHub repository name. The report names the source of every observation and prints
`unknown` when a fact cannot be read. If it reports the installed instructions as incompatible, stop and use the
refresh action it prints before following them.

### Choose the workflow

| Goal | Skill |
| --- | --- |
| Change application behavior | [`modify-project`]({SKILL_ROOT}/modify-project/SKILL.md) |
| Upgrade a Factory Feature or repair payload drift | [`maintain-project`]({SKILL_ROOT}/maintain-project/SKILL.md) |
| Run the Local Environment | [`run-app`]({SKILL_ROOT}/run-app/SKILL.md) |
| Deploy or verify hosting | [`deploy-project`]({SKILL_ROOT}/deploy-project/SKILL.md) |
| Report a failed factory step | [`report-bug`]({SKILL_ROOT}/report-bug/SKILL.md) |

The full lifecycle map is the [Factory Project workflow guide]({WORKFLOW_GUIDE}).

### Run locally

```bash
{setup}
```

A fresh checkout has no `.env`; `cp .env.example .env` creates it.{secret_note}
The web app answers at <http://localhost:3000> and its health route at <http://localhost:3000/api/health>.

### What is Factory-Owned

These files are synced from the installed Factory packages by `modal-sandbox projects sync <repo> --dir .`.
They start with a `Factory-owned` header. Do not hand-edit them: change the Factory Feature, then upgrade with
`maintain-project`.

{owned}

{package_line}
### What is project-owned

Application pages, components, tests, project migrations, and the glue files below belong to this repository.
The glue files were written once by `create-app` and are project-owned from then on:

{glue}

Keep product logic here. Change Factory-Owned code in the factory, not in this checkout.

### Credentials

Keep local values in untracked `.env`. Never put Factory Host credentials, Staging Credentials, `staging.env`,
or the Resource Plane admin token in this repository or in a project sandbox. `modal-sandbox projects status`
never prints a secret value.
{END}
"""


def write_project_agents(
    project_dir: Path,
    registry: FeatureRegistry,
    adopted: list[AdoptedFeature],
    *,
    database: bool,
    auth: bool,
    mobile: bool,
) -> None:
    """Append the Factory section, or replace its previous version, without touching project-owned instructions."""
    section = factory_project_section(
        registry, adopted, database=database, auth=auth, mobile=mobile
    )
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
