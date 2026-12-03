# Authentication glue template — for `auth` 1.0.0 with `database` 1.1.0

Checked against `@software-factory/auth` 1.0.0 exports, `@software-factory/db` 1.1.0 and the integration consumer fixture. The `auth` package is unchanged; the glue gains one file because the database health check of `db` 1.1.0 must be told about the auth migrations.

```ts
// apps/web/lib/auth.ts
import { authSchema, createAuth } from "@repo/auth";
import { db } from "../db";

export const auth = createAuth({ db, schema: authSchema });
```

```ts
// apps/web/app/api/auth/[...all]/route.ts
import { toNextJsHandler } from "@repo/auth";
import { auth } from "../../../../lib/auth";

export const dynamic = "force-dynamic";
export const { GET, POST } = toNextJsHandler(auth);
```

In the database template's `apps/web/scripts/migrate.mjs`, import the auth migration folder and add it after `dbMigrations`:

```js
import { authMigrations } from "@repo/auth";
// Inside the existing runMigrations call:
// factoryMigrations: [dbMigrations, authMigrations],
```

Replace the database template's health route with one that confirms both migration folders. The list must stay the same as `factoryMigrations` in `scripts/migrate.mjs`; otherwise the check reports `ok` for a database whose auth tables were never created:

```ts
// apps/web/app/api/health/route.ts
import { authMigrations } from "@repo/auth";
import { databaseCheck, dbMigrations } from "@repo/db";
import { createHealthHandler } from "@repo/web";
import { db } from "../../../db";

export const dynamic = "force-dynamic";
export const GET = createHealthHandler({
  database: databaseCheck(db, { factoryMigrations: [dbMigrations, authMigrations] }),
});
```

Keep project-owned user-facing flows and domain behavior intact. The feature requires `web` and `database`; use `SIGNUP_ALLOWLIST`, `BETTER_AUTH_SECRET`, and `NEXT_PUBLIC_APP_URL` as named by the contract. An empty sign-up allowlist closes new registrations. Existing user data is not migrated by installing the package; the operator approves a separate data migration plan.
