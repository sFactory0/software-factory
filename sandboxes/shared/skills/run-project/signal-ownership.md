# Signal ownership

The table for the Run report in step 8 of [run-project](SKILL.md#8-diagnose-slow-starts-and-report-ownership), which holds what may be changed in this run.

| Signal | Belongs to | Suggested update |
| --- | --- | --- |
| Missing safe local key (`NEXT_PUBLIC_APP_URL`, `SIGNUP_ALLOWLIST`, ports) | Local `.env` or repository environment record; this skill | Add a missing **project-owned** key to the project's `.env.example`; update `env/<repo>/default.env` when the value is project knowledge, otherwise keep the skill's reconciliation. |
| `DATABASE_URL` user/password/database differs from the local Compose file | Project files + this skill | Project: make `docker-compose.db.yml` use `${POSTGRES_*:-default}` and commit the change. Skill: keep the temporary override until the project change arrives. |
| Sign-up closed even after the allowlist was set | Project auth module | Check that the app reads `SIGNUP_ALLOWLIST`; add the email to the project's documented `.env.example` if it belongs there. |
| Auth route missing when the project was created with auth | Project files or App Template starter | Confirm the route and auth module are present; fix the project or report the starter gap. |
| Application compile/type/runtime error | Project | Fix the project code through its normal plan/PR process. |
| A starter template file is wrong or stale | App Template blueprint | Change `app-template/`, and report it; projects own their copied files. |
| Cold download, image pull, first Turbopack compile | None | Report the duration only; retry once warm before proposing a change. |
| Port conflict or Docker daemon stopped | Operator / environment | Ask before killing an unrelated listener; do not change code. |
| Factory Test User not read: Factory Host unreachable, credential lacks `factory-test-user`, or the Factory Test User is off or incomplete (exit `4`) | Factory Host (Factory Settings); the sandbox launch | Enable the Factory Test User and save its email and password in Factory Settings. A launch that carries the action is a non-admin launch; an Admin Sandbox launch never carries it (ADR 0234), so relaunch without `--admin` or uncheck "Is this admin sandbox?". |
| Password mismatch (exit `3`) | Local database of the running app | Update the project's local auth module or delete and recreate the local user. Never retry with another password. |
| The same manual step was needed twice | This skill | Add a deterministic preflight to `SKILL.md`. |
