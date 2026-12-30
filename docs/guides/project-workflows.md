# Choose a project workflow

Use the skill that matches the work you want to do. Skills guide an agent through a task; the CLI and the Factory Host remain the tools that perform and record factory operations. Every file in a dashboard-scaffolded project is project-owned and can be edited directly.

| Goal | Skill | Start with | Completion and next step |
| --- | --- | --- | --- |
| Create an application | [`create-project`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/create-project/SKILL.md) | `$create-project` and describe the application | A project is scaffolded from the App Template, optionally pushed to GitHub, runs in its Local Environment and opens in preview. If GitHub creation or the first push fails after the commit, `create-app --resume --github` continues the push without rewriting files. Use `modify-project` for changes or `deploy-project` when hosting is requested. Choose scaffold-only when you want files without a GitHub repository. |
| Run the current checkout | [`run-app`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/run-app/SKILL.md) | `$run-app` from the application's workspace | The Local Environment is ready and the preview is open on its selected port. |
| Open a repository in a Development Sandbox | [`run-project`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/run-project/SKILL.md) | `$run-project <repo>` in a running standalone Development Sandbox | A clean checkout is prepared, local services and migrations are started when available, and the app opens in preview. Continue with `modify-project`. |
| Change a project | [`modify-project`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/modify-project/SKILL.md) | `$modify-project <repo>` and describe the outcome | The requested change is implemented and checked in a pull request. Use `deploy-project` when it should be hosted. |
| Deploy or update its Hosted App | [`deploy-project`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/deploy-project/SKILL.md) | `$deploy-project <repo>` | The checked commit is pushed, deployed with `deploy-app`, and reported with the Hosted App URL and `/api/health`. |
| Open or update a pull request | [`create-pr`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/create-pr/SKILL.md) | `$create-pr` after a change | A GitHub pull request explains the change with Mermaid diagrams. |
| Report a failed factory step | [`report-bug`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/report-bug/SKILL.md) | Name the failing step and error | A short report with the error, cause and owner; the operator decides what to do. |

`create-project` works in the current environment and uses `create-app`; it does not launch a Development Sandbox. A database-backed Local Environment needs Docker, so use a VM Sandbox or a machine with Docker. Repository environment records live on the Factory Host: `push-repo-env` and `pull-repo-env` manage them, and a Development Sandbox receives only its own launch bundle. Deployment runs on the Factory Host or from a factory-repository Development Sandbox through the Factory Host; a project sandbox receives the exact command handoff.

The workflow skills' runtime files live in `skills/` in the GitHub `config` repository. Edit them from the Factory Dashboard **Skills** page (`/skills`); the linked `sandboxes/shared/skills/` files are the public Built-in Default and one-time seed blueprint ([ADR 0253](../adr/0253-shared-agent-skills-live-in-the-config-repository.md)). A fresh launch injects the committed skills; a running sandbox or Filesystem Snapshot keeps its captured copy.

```mermaid
flowchart TD
    GUIDE["Choose a task"] --> CREATE["create-project"]
    GUIDE --> RUN["run-project / run-app"]
    GUIDE --> MODIFY["modify-project"]
    GUIDE --> DEPLOY["deploy-project"]
    CREATE --> COMMIT["Committed project-owned scaffold"]
    COMMIT -->|"GitHub creation or push failed"| RESUME["create-app --resume --github"]
    RESUME --> READY["Project repository + working Local Environment"]
    COMMIT --> READY
    RUN --> READY
    READY --> MODIFY
    MODIFY --> CHECK["Change, check, and review"]
    CHECK -->|"Hosting requested"| DEPLOY
    CREATE -->|"Hosting requested"| DEPLOY
    DEPLOY --> HOST["deploy-app exact commit + /api/health"]
    HOST --> LIVE["Hosted App on Factory Host"]
```
