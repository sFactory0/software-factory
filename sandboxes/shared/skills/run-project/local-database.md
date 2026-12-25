# Local database and Compose services

The detail behind step 5 of [run-project](SKILL.md#5-install-dependencies-and-start-local-backing-services), when local Compose services apply and Docker is available. That step holds the stop condition and what may not be edited.

1. Reconcile the local database before starting it. The factory-owned `docker-compose.db.yml` may hardcode `postgres`/`postgres`/`app`, or it may read `${POSTGRES_*:-default}`. Resolve the credentials Compose will actually use (from `.env` or its defaults) and compare them with the pulled `DATABASE_URL`.
   - If they match, do not override.
   - If they differ, write a temporary override at `/tmp/run-project-<repo>-db.override.yml` (mode `0600`) that sets `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` from the URL (URL-decode them) and makes the healthcheck use the same user and database. Start Compose with the override after `docker-compose.db.yml`. This is a local workaround.
2. Start the applicable Compose files:

   ```bash
   docker compose -f docker-compose.db.yml [-f docker-compose.storage.yml] [-f /tmp/run-project-<repo>-db.override.yml] up -d --wait
   ```

3. Run the repository's migration command when defined (e.g. `pnpm --filter ./apps/web db:migrate` or `pnpm run db:migrate`).
