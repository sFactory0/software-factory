# Core Secrets Stack

Repository secrets, prompts and scripts for the Factory's sandboxes, outside the Core Factory Stack ([ADR 0241](../docs/adr/0241-core-secrets-stack-and-secrets-store.md)).

| Part | Where | Runs on |
| :--- | :--- | :--- |
| Secrets Dashboard | `dashboard/` (Next.js 16) | Vercel, at `secrets.<APPS_BASE_DOMAIN>` |
| Secrets Store API | `store-api/` (Python, FastAPI) | the Factory Host, as a systemd service; no container |
| Secrets Store | one SQLite file owned by the Secrets Store API | the Factory Host |

## Environment

Secrets Dashboard (Vercel production variables):

| Variable | Purpose |
| :--- | :--- |
| `WEB_UI_USERNAME`, `WEB_UI_PASSWORD` | The Factory Dashboard's operator login. Required; the dashboard fails closed without them. |
| `SECRETS_API_ORIGIN` | The Secrets Store API origin the server routes call, for example `https://api.<APPS_BASE_DOMAIN>/secrets-api`. |
| `SECRETS_API_PUBLIC_ORIGIN` | The same origin as the browser reaches it, used to build the backup download URL. |

Secrets Store API (Factory Host):

| Variable | Purpose |
| :--- | :--- |
| `WEB_UI_USERNAME`, `WEB_UI_PASSWORD` | The same operator login, checked on every operator route. |
| `SECRETS_STORE_DB` | The Secrets Store file. Defaults to `/opt/secrets-stack/data/secrets.db`. |
| `SECRETS_KEY_FILE` | The age private key file, mode 0600. Defaults to `/opt/secrets-stack/keys/age.key`. |
| `SECRETS_STORE_TOKEN` | The bearer token the Factory Backend presents for launch bundles. It never reaches a sandbox. |
| `SECRETS_GRANT_SECRET` | Signs the five-minute backup grants. Without it the backup download refuses. |

The Secrets Store API runs from a checkout with `sandboxes/` on `PYTHONPATH`, because it reuses the Factory's SQLite connection policy (`sandbox.factory_db`). It runs as one worker, because the key ring's lock is in process.

## Develop

```bash
pnpm install                                                    # repository root
pnpm --dir secrets-stack/dashboard test
pnpm --dir secrets-stack/dashboard typecheck
pnpm --dir secrets-stack/dashboard build
.venv/bin/python -m pytest -q -p no:cacheprovider secrets-stack/store-api/tests
```

## Deploy templates

`store-api/deploy/` holds the systemd unit, the Caddy route and an environment file template. Nothing here deploys: installing each one is an operator step, with `caddy validate` before the Caddy reload.

## Cutover runbook

The cutover moves repository secrets from the repository environment record store to the Secrets Store. Each step is an operator action; none runs automatically.

1. **Install the Store API** from `store-api/deploy/`. Create its own virtualenv and install the packages it imports: `python3 -m venv /opt/secrets-stack/venv`, then `/opt/secrets-stack/venv/bin/pip install "fastapi>=0.100.0" "uvicorn>=0.30.0" "pyrage>=1.4.0"`. Install the environment file (mode 0600) at `/opt/secrets-stack/secrets-store-api.env`, the systemd unit and the Caddy route. The unit runs `/opt/secrets-stack/venv/bin/uvicorn` and binds the `dbhost-network` bridge address `172.24.0.1:8790`, not loopback, and the Caddy route reverse-proxies to that same address. Start the service and check `GET /health` on `http://172.24.0.1:8790/health` from the Factory Host.
2. **Create the Vercel project** for `secrets-stack/dashboard` with these production variables: `WEB_UI_USERNAME`, `WEB_UI_PASSWORD` (the Factory Dashboard's values), `SECRETS_API_ORIGIN` (`https://api.<APPS_BASE_DOMAIN>/secrets-api`) and `SECRETS_API_PUBLIC_ORIGIN` (the same origin).
3. **Activate the key** in the Secrets Dashboard's Age key page: generate, copy the key to a safe place, confirm, then activate. Only an empty store can take the first key.
4. **Dry-run the migration** on the Factory Host, with the legacy key files (the default age key, and the Staging Key) in temporary files that are removed afterward:

   ```bash
   PYTHONPATH=sandboxes:secrets-stack/store-api .venv/bin/python -m secrets_store_api._migrate_cli \
     --factory-db <path to factory.db> --organization <org> \
     --legacy-key-file <default key file> --legacy-key-file <Staging Key file> --dry-run
   ```

   Read the output. It names files, never values. Fix any file it cannot open before going further.
5. **Run the migration** without `--dry-run`. It is idempotent, so a rerun is safe. A conflict stops the run and names the file.
6. **Set the Factory Backend's flags**: `SECRETS_STORE_URL` (`http://172.24.0.1:8790`), `SECRETS_STORE_TOKEN` (the Store's token), and `SECRETS_STORE_ENABLED=1`. Restart the Factory Backend. From here on `/api/project-records` env paths are served by the Secrets Store.
7. **Verify** with a launch of a test sandbox for a migrated repository: its env files, prompts and scripts should arrive. Verify a push from the sandbox, then a staging write, and read the repository environment record names from the Secrets Dashboard.
8. **Retire the migrated rows** one repository per call with `POST /api/project-records/retire-env` and its repository selector (`{"repository": "<name>"}`, the directory under `env/`). Agent Sessions may call it after cutover step 2 (the test-sandbox verification) passes, while sandbox credentials are refused (403). It deletes the repository environment record store's `env/` rows for that repository only when the Store holds every one.
9. **Remove the retired keys** `age_private_key` and `staging_age_private_key` from Host Configuration in Factory Settings. They are unused once the flag is set. Removing them from the typed registry is a follow-up change.

Rollback before step 8 is to unset `SECRETS_STORE_ENABLED`; the repository environment record store rows are still there. After step 8 the Secrets Store is the only copy, so back it up before retiring the rows.
