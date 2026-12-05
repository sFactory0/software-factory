# Object storage glue template — Feature Version 1.1.0

Checked against `@software-factory/storage` 1.1.0 and `@software-factory/web` exports and the integration consumer fixture. Version 1.1.0 changes no package API: the local Compose payload now names its container `<Compose project>-object-storage` instead of `app-object-storage` (override with `STORAGE_CONTAINER_NAME`). The glue files are the 1.0.0 ones.

```ts
// apps/web/lib/storage.ts
import { createStorage } from "@repo/storage";

export const storage = createStorage();
```

```ts
// apps/web/app/api/health/route.ts
import { storageCheck } from "@repo/storage";
import { createHealthHandler } from "@repo/web";
import { storage } from "../../../lib/storage";

export const dynamic = "force-dynamic";
export const GET = createHealthHandler({ storage: storageCheck(storage) });
```

Merge this check with any database check in the same `createHealthHandler` options. Keep the existing product's S3 object keys, upload flows, and domain logic. The package reads `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION`, and `S3_BUCKET_NAME`.
