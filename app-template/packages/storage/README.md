# @software-factory/storage

The `object-storage` Factory Feature of Software Factory: an S3 client factory that reads the AWS SDK variables `modal-sandbox projects provision <repo> object-storage` records in `staging.env`, the `checks.storage` health probe, and the local object-storage definition (SeaweedFS). The package is prebuilt: compiled JavaScript, type declarations and the `payload/` folder only.

```ts
import { createStorage, storageCheck } from "@repo/storage"; // alias for @software-factory/storage

export const storage = createStorage(); // lib/storage.ts
// app/api/health/route.ts
export const GET = createHealthHandler({ storage: storageCheck(storage) });
```

- `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION` (default `us-east-1`) and `S3_BUCKET_NAME` configure the client. Without `AWS_ENDPOINT_URL_S3` the Local Environment object storage is used; with it, a missing variable is an error that names it. `createStorage({ prefix: "ASSETS_" })` reads the variables of `create-s3 --prefix ASSETS_`.
- The client uses path-style addressing and bounded timeouts. `createStorage()` reads the environment on first use, so a build needs none.
- `storageCheck(storage)` writes a probe object under `.factory-health/`, reads it back, deletes it and reports `ok`; any failure is `unavailable`.
- `payload/docker-compose.storage.yml` runs SeaweedFS (`chrislusf/seaweedfs`, pinned to a version tag) on `127.0.0.1:8333` with local-only credentials that match the package defaults: `docker compose -f docker-compose.storage.yml up -d --wait`. The bucket is created on first write. The container is named `<Compose project>-object-storage`, so set `COMPOSE_PROJECT_NAME` when two checkouts must not collide; `S3_LOCAL_PORT` and `STORAGE_CONTAINER_NAME` override the port and container name.

The tests start the payload with `docker compose` and need Docker; they skip with a stated reason without it, and `REQUIRE_DOCKER_INTEGRATION=1` fails instead. See [`app-template/README.md`](../../README.md) and ADR 0139.
