# Signal ownership

The table for the Run report in step 7 of [run-project](SKILL.md#7-diagnose-slow-starts-and-report-ownership), which holds what may be changed in this run.

| Signal | Belongs to | Suggested update |
| --- | --- | --- |
| Missing safe local key (`NEXT_PUBLIC_APP_URL`, `SIGNUP_ALLOWLIST`, ports) | Local `.env` or repository environment record; this skill | Add a missing **project-owned** key to the project's `.env.example`; update `env/<repo>/default.env` when the value is project knowledge, otherwise keep the skill's reconciliation. |
| `DATABASE_URL` user/password/database differs from the local Compose file | Project files + this skill | Project: make `docker-compose.db.yml` use `${POSTGRES_*:-default}` and commit the change. Skill: keep the temporary override until the project change arrives. |
| Application compile/type/runtime error | Project | Fix the project code through its normal plan/PR process. |
| A starter template file is wrong or stale | App Template blueprint | Change `app-template/`, and report it; projects own their copied files. |
| Cold download, image pull, first Turbopack compile | None | Report the duration only; retry once warm before proposing a change. |
| Port conflict or Docker daemon stopped | Operator / environment | Ask before killing an unrelated listener; do not change code. |
| The same manual step was needed twice | This skill | Add a deterministic preflight to `SKILL.md`. |
