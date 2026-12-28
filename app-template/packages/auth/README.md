# @repo/auth

The authentication starter module copied into a generated project's `packages/auth`: Better Auth on the Drizzle adapter with email and password sign-in, a closed sign-up allowlist, and its tables and migrations in the `factory` Postgres schema.

```ts
import { authMigrations, authSchema, createAuth, toNextJsHandler } from "@repo/auth";
```

## Contract (ADR 0139)

- `SIGNUP_ALLOWLIST` is a comma-separated list of emails, matched exactly and case-insensitively. An empty or missing list refuses every sign-up with HTTP 403 `Sign-up is closed`. `create-app --auth` writes `SIGNUP_OPEN=true` for local development.
- `SIGNUP_OPEN=true` lets any email address sign up and ignores `SIGNUP_ALLOWLIST`.
- `BETTER_AUTH_SECRET` signs sessions. In production it is required. Outside production a development secret is used, so a clone runs without configuration.
- `NEXT_PUBLIC_APP_URL` is the public URL (default `http://localhost:3000`).
- The tables `factory.user`, `factory.session`, `factory.account` and `factory.verification` ship in `migrations/`, tracked in `drizzle.__factory_auth_migrations` and applied by the database module's `runMigrations`.
- `authSchema` is exported and is the default `createAuth` schema. Keep `apps/web/db/schema.ts` limited to project tables.
- The `bearer` plugin is enabled so the mobile client can send the session token as a bearer token.

## Factory Test User (ADR 0234)

`ensureFactoryTestUser(auth, { email, name, password }, { env })` ensures the local-only Factory Test User in-process, and the auth route also serves `POST /api/auth/factory-test-user/ensure`. It acts only for loopback development/test requests, keeps the stable ID `factory-test-user`, revokes sessions on credential changes, refuses collisions with 409, validates input with 400, and never returns the password.

## Glue files

`create-app --auth` writes these project-owned files:

```ts
// lib/auth.ts
import { authSchema, createAuth } from "@repo/auth";
import { db } from "../db";

export const auth = createAuth({ db, schema: authSchema });
```

```ts
// app/api/auth/[...all]/route.ts
import { toNextJsHandler } from "@repo/auth";
import { auth } from "../../../../lib/auth";

export const dynamic = "force-dynamic";
export const { GET, POST } = toNextJsHandler(auth);
```

```js
// scripts/migrate.mjs: shared migrations first, then the project's own
import { authMigrations } from "@repo/auth";
import { createDb, dbMigrations, runMigrations } from "@repo/db";

await runMigrations(createDb({}), {
  factoryMigrations: [dbMigrations, authMigrations],
  projectMigrationsFolder: "drizzle",
});
```

See [`app-template/README.md`](../../README.md).
