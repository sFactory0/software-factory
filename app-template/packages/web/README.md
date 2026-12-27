# @repo/web

The web starter module copied into a generated project's `packages/web`. It exports the health handler and shared types.

```ts
import { createHealthHandler } from "@repo/web";

export const GET = createHealthHandler({ database: async () => "ok" });
```

`GET /api/health` always answers HTTP 200. `status` is `degraded` when any check is `unavailable`. Each check gets `timeoutMs` (default 3000) and the checks run in parallel, so the worst case is the slowest check, never more than the timeout.

## Starter files

`payload/` holds the project-root files copied by `create-app`: `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `pnpm-workspace.yaml` and `.github/workflows/factory-image.yml`. All copied files are ordinary project-owned files and can be edited in place.

The Host Overlay used by `modal-sandbox deploy-app` on the Factory Host is written by the factory beside the project files at deploy time and never belongs to a project. See [`app-template/README.md`](../../README.md) and ADR 0139.
