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

The store-API deployment templates are in `store-api/deploy/`. Nothing here deploys: installing the service, the Caddy route and the Vercel project is an operator step.
