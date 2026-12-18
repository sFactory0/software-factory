# Choose a Factory Project workflow

Use the skill that matches the work you want to do. Skills guide an agent through a task; the CLI and the Project Store remain the tools that perform and record factory operations.

Start with one read-only report, especially when you have no earlier context:

```bash
modal-sandbox projects status <repo> --dir .
```

It reports the installed instruction contract, Project Store records, GitHub default branch, local checkout, installed packages, payload check, and the deployed app. A Factory Host deploy reports `/api/health`; a Vercel-hosted project reports its latest deployment's commit, state and URL, then `/api/health` once ready. Every observation names its source; a fact it cannot read is `unknown`, not a guess.

| Goal | Skill | Start with | Completion and next step |
| --- | --- | --- | --- |
| Create an application | [`create-project`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/create-project/SKILL.md) | `$create-project` and describe the application | A registered repository runs in its Local Environment and opens in preview. If GitHub creation or the first push fails after the scaffold is committed, `create-app --resume` continues it without rewriting files. Use `modify-project` for changes or `deploy-project` when hosting is requested. Choose scaffold-only when you want files without a GitHub repository. |
| Adopt an existing repository | [`adopt-project`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/adopt-project/SKILL.md) | `$adopt-project` and name the repository | Approved Factory Features are integrated through a pull request. Verify after merge; then use `modify-project` for ongoing work. |
| Run the current checkout | [`run-app`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/run-app/SKILL.md) | `$run-app` from the application's workspace | The Local Environment is ready and the preview is open on its selected port. |
| Open a registered project in a Development Sandbox | [`run-project`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/run-project/SKILL.md) | `$run-project <repo>` in a running standalone Development Sandbox | A clean checkout is prepared, local services and migrations are started when available, and the app opens in preview. Continue with `modify-project`. |
| Change a Factory Project | [`modify-project`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/modify-project/SKILL.md) | `$modify-project <repo>` and describe the outcome | The requested change is implemented and checked in a pull request. Use `deploy-project` when it should be hosted. |
| Upgrade a Factory Feature or repair payload drift | [`maintain-project`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/maintain-project/SKILL.md) | `$maintain-project <repo>` and name the target version, or ask it to recommend one | The dependency, payload, project-owned glue, migrations, and checks are updated in one reviewed pull request. Verify after merge when the change is hosted. |
| Deploy or update its Hosted App | [`deploy-project`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/deploy-project/SKILL.md) | `$deploy-project <repo>` | Approved resources are provisioned, the merged default branch is verified, and its exact checked commit is deployed and health-checked (Factory Host) or deployed on request and read back from the Dashboard (Vercel). Verified features are recorded in both cases. |
| See the deployed website as it is now | [`current-state`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/current-state/SKILL.md) | `$current-state <repo>` | Desktop and mobile screenshots of the deployed site, with its verified URL, source and capture time. It is read-only and stops when the URL cannot be verified. |

`create-project` works in the current environment and uses `create-app`; it does not launch a Development Sandbox. A database-backed Local Environment needs Docker, so use a VM Sandbox or a machine with Docker. Provisioning requests use the Project API and keep the Resource Plane admin token on the Factory Host. Deployment verification runs on the Factory Host or from a factory-repository Development Sandbox through the Factory Host; a project sandbox receives an exact command handoff.

The App Scaffolder's `--deploy` flag is a direct low-level deploy. For the guided Factory Project lifecycle, use `deploy-project`, which includes approval, `projects verify`, deployment, and health checks. `projects verify` records the commit it checked and passes that exact commit to `deploy-app`; a Vercel-hosted project records features from the gate and leaves deployment to the Factory Dashboard.

`projects sync` copies the payload files of the **installed** package version, not the registry's latest list, so an older project is not told to upgrade because a newer release added a file. An upgrade is a reviewed change: update the dependency URL, install, sync, apply the version's glue changes, run checks, and open a pull request.

```mermaid
flowchart TD
    STATUS["projects status: instructions, records, remote, checkout, payload, deployment"] --> GUIDE["Choose a task"]
    GUIDE --> CREATE["create-project"]
    GUIDE --> ADOPT["adopt-project"]
    GUIDE --> RUN["run-project / run-app"]
    GUIDE --> MODIFY["modify-project"]
    GUIDE --> MAINTAIN["maintain-project"]
    GUIDE --> DEPLOY["deploy-project"]
    CREATE --> COMMIT["Committed scaffold"]
    COMMIT -->|"GitHub creation, push, or registration failed"| RESUME["create-app --resume"]
    RESUME --> READY["Registered repository + working Local Environment"]
    COMMIT --> READY
    ADOPT --> RUN
    RUN --> READY
    READY --> MODIFY
    READY --> MAINTAIN
    MODIFY --> CHECK["Change, check, and review"]
    MAINTAIN --> CHECK
    CHECK -->|"Hosting requested"| DEPLOY
    CREATE -->|"Hosting requested"| DEPLOY
    DEPLOY --> VERIFY["projects verify: gate, record the checked commit"]
    VERIFY --> HOST["Factory Host deploy + health"]
    VERIFY --> VERCEL["Vercel deploy on request in Dashboard"]
    HOST --> EVIDENCE["Deployment evidence in projects status"]
    VERCEL --> EVIDENCE
    EVIDENCE --> STAGING["Verified Staging Environment"]
```
