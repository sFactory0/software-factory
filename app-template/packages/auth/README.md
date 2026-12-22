# @software-factory/auth

The `auth` Factory Feature of Software Factory: Better Auth on the Drizzle adapter with email and password sign-in, a closed sign-up allowlist, and its tables and migrations in the `factory` Postgres schema. It requires the `web` and `database` features. The package is prebuilt: compiled JavaScript, type declarations and migrations only.

```ts
import { authMigrations, authSchema, createAuth, toNextJsHandler } from "@repo/auth"; // alias for @software-factory/auth
```

## Contract (ADR 0139)

- `SIGNUP_ALLOWLIST` is a comma-separated list of emails, matched exactly and case-insensitively. An empty or missing list refuses every sign-up with HTTP 403 `Sign-up is closed`. It is read on every sign-up and restricts sign-up only: an existing account can always sign in. A refused sign-up never reveals whether the email already has an account.
- `SIGNUP_OPEN=true` is an opt-in (off by default) that lets any email address sign up and ignores `SIGNUP_ALLOWLIST` for sign-up. Anything other than `true` keeps sign-up restricted to the allowlist.
- `BETTER_AUTH_SECRET` signs sessions. In production it is required: without it the auth route answers 500 and the rest of the app is unaffected. Outside production a development secret is used, so a clone runs without configuration. `next build` never needs it.
- `NEXT_PUBLIC_APP_URL` is the public URL (default `http://localhost:3000`).
- The tables `factory.user`, `factory.session`, `factory.account` and `factory.verification` ship in `migrations/`, tracked in `drizzle.__factory_auth_migrations` and applied by the `database` feature's `runMigrations`. A project that does not pass `authMigrations` never gets them.
- `authSchema` is exported by this package and is the default `createAuth` schema. Keep the project's `db/schema.ts` limited to project tables: do not re-export the auth tables there. They stay in `factory` and are created by this package's `authMigrations`.
- The `bearer` plugin is enabled, as in the existing template, so the mobile client can send the session token as a bearer token.

## Factory Test User (ADR 0234)

A local-only capability that makes one fixed identity, the Factory Test User, exist with a known email, name and password. It writes that user without going through sign-up.

- `ensureFactoryTestUser(auth, { email, name, password }, { env })` ensures it in-process. The same capability is served over the auth route as `POST /api/auth/factory-test-user/ensure` with the same body. Pass the `env` that `createAuth` received; it defaults to `process.env`.
- The response is `{ id, email, name, status }`, where `status` is `created`, `updated` or `unchanged`. The password is never returned or logged.
- **Local only, fails closed.** It acts only when `NODE_ENV` is `development` or `test`, and the configured base URL is loopback (`localhost`, `127.0.0.1`, `[::1]`). For an HTTP call the request host must be loopback too. Anything else, including an unset `NODE_ENV`, answers 403 `FACTORY_TEST_USER_NOT_LOCAL` and touches nothing.
- **Stable ID.** The user row keeps the primary key `factory-test-user` (`FACTORY_TEST_USER_ID`). Reconciliation looks up that ID, never the email, so a changed email updates the same row. The ID is stored in `factory.user` itself: Better Auth's database adapter accepts an explicit ID with `forceAllowId`, so no project `.env` copy is needed to recover it.
- **Create** when the row is absent: the user and its credential are written with that ID.
- **Update in place** when it exists: the email, name and password of that one row change. A new email or password is a credential change: it revokes every session of the user, and it keeps the same ID and the project rows that refer to it. A new name alone revokes nothing, and an identical identity writes nothing (`unchanged`).
- **Collision guard.** If the email belongs to a different user, ensure answers 409 `FACTORY_TEST_USER_EMAIL_TAKEN` and changes neither account. It never takes over another account.
- **Input.** An email address (no spaces, exactly one `@`), a non-blank name, and a password of 8 to 128 characters with no control characters; anything else answers 400 `FACTORY_TEST_USER_INVALID`. The password is not trimmed.
- **Sign-up is unchanged.** Ensure does not consult `SIGNUP_ALLOWLIST` or `SIGNUP_OPEN`, and it does not add anyone to the allowlist. Ordinary sign-up and sign-in behave exactly as in the contract above.
- A failed run can leave the user without its credential; the next run repairs it. Two first runs at the same moment can race on the primary key, and the loser fails with a database error; a rerun then reports `unchanged`.

## Glue files (ADR 0137, decision 4)

These files are the project's. Feature Version `1.0.0` documents them as follows.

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
// scripts/migrate.mjs: factory migrations first, then the project's own
import { authMigrations } from "@repo/auth";
import { createDb, dbMigrations, runMigrations } from "@repo/db";

await runMigrations(createDb({}), {
  factoryMigrations: [dbMigrations, authMigrations],
  projectMigrationsFolder: "drizzle",
});
```

A project table that refers to a user imports the table and does **not** export it from its schema module, so `drizzle-kit generate` emits only the project's tables and a correct foreign key into `factory.user`:

```ts
import { user } from "@repo/auth";

export const todos = pgTable("todos", {
  id: serial("id").primaryKey(),
  ownerId: text("owner_id").notNull().references(() => user.id, { onDelete: "cascade" }),
});
```

Regenerate the factory migrations with `pnpm db:generate` inside `app-template/packages/auth`, and keep the first migration's `CREATE SCHEMA IF NOT EXISTS "factory"`: the `database` feature creates the schema first. See [`app-template/README.md`](../../README.md).
