# Versioned glue references

Read the reference for every selected feature before editing glue. Each folder under `templates/` names the package version its references cover.

## Current versions

| Glue | Package version | Reference |
| --- | --- | --- |
| Web health and the portable compose file | `web` 1.1.1 | [web](templates/1.1.1/web.md) |
| Database and migrations | `db` 1.2.0 | [database](templates/1.2.0/database.md) |
| Authentication | `auth` 1.0.0 | [authentication](templates/1.0.0/auth.md) |
| Styling | `styling` 1.0.0 | [styling](templates/1.0.0/styling.md) |
| Object storage | `storage` 1.1.0 | [object storage](templates/1.1.0/object-storage.md) |

- `web` 1.1.1: the payload `docker-compose.yml` is portable and leaves the Factory Host's network, certificate mount and container name to the Host Overlay of `deploy-app` (ADR 0144). Its health handler gives each check 3 s, so a slow dependency never makes the container unhealthy.
- `db` 1.2.0: its `databaseCheck` (introduced in 1.1.0) also confirms the factory migrations were applied.

## A project that stays on an older version

| Stays on | Reference |
| --- | --- |
| `web` 1.0.0 | [web 1.0.0](templates/1.0.0/web.md) |
| `web` 1.1.0 | [web 1.1.0](templates/1.1.0/web.md) |
| `db` 1.0.0 | [database 1.0.0](templates/1.0.0/database.md) |
| `db` 1.1.0 | [database 1.1.0](templates/1.1.0/database.md) |
| `storage` 1.0.0 | [object storage 1.0.0](templates/1.0.0/object-storage.md) |

- `web` 1.0.0 and 1.1.0 give a check 5 s, which the container health check's 5 s timeout can cut off, so move to 1.1.1.
- Another version requires its own contract review.
