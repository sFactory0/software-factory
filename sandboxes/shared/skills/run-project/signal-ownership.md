# Signal ownership

The table for the Run report in step 8 of [run-project](SKILL.md#8-diagnose-slow-starts-and-report-ownership), which holds what may be changed in this run.

| Signal | Belongs to | Suggested update |
| --- | --- | --- |
| Missing safe local key (`NEXT_PUBLIC_APP_URL`, `SIGNUP_ALLOWLIST`, ports) | Project Store / local `.env`; this skill | Update `env/<repo>/default.env` if the value is project knowledge; otherwise keep the skill's reconciliation. Add a missing **project-owned** key to the project's `.env.example`. |
| `DATABASE_URL` user/password/database differs from the local Compose file | Factory payload + this skill | Factory: make `docker-compose.db.yml` use `${POSTGRES_*:-default}` and release/sync the database feature. If another factory change is already editing that payload (for example a container-name or port fix), fold this into that change instead of opening a parallel edit. Skill: keep the temporary override until the synced payload arrives. |
| Sign-up closed even after the allowlist was set | Connected project / factory auth feature | Check that the app reads `SIGNUP_ALLOWLIST`; add the email to the project's documented `.env.example` if it belongs there. |
| Auth route missing or the project has no auth feature | Connected project or factory auth package | Confirm the `auth` feature is recorded and the route is present. This is not a skill-only fix. |
| Application compile/type/runtime error | Connected project | Fix the project code through its normal plan/PR process. |
| A factory-owned file is wrong or stale | Factory | Change `software-factory`, release the package/feature, then `modal-sandbox projects sync` or upgrade. |
| Cold download, image pull, first Turbopack compile | None | Report the duration only; retry once warm before proposing a change. |
| Port conflict or Docker daemon stopped | Operator / environment | Ask before killing an unrelated listener; do not change code. |
| Factory Test User not read: Factory Host unreachable, credential lacks `factory-test-user`, or the Factory Test User is off or incomplete (exit `4`) | Factory Host (Factory Settings); the sandbox launch | Enable the Factory Test User and save its email and password in Factory Settings. A launch that carries the action is a project or standalone launch; a factory-repository launch never carries it (ADR 0234), so relaunch from the right kind. |
| `ensure: unavailable`: the auth feature predates the ensure capability | Factory auth feature | Release the auth feature version with the ensure capability (ADR 0234 decision 9) and upgrade the project. Until then the sign-up fallback runs. |
| Password mismatch (exit `3`) | Local database of the running app | Upgrade the auth feature so ensure resets the password, or delete and recreate the local user. Never retry with another password. |
| The same manual step was needed twice | This skill | Add a deterministic preflight to `SKILL.md`. |
