// The Factory Test User ensure capability (ADR 0234). The local-only gate and input checks run
// without Docker; the reconciliation runs against a real PostgreSQL 16 container, one database per
// test. Like auth.test.ts, the PostgreSQL group is skipped without Docker, unless
// REQUIRE_DOCKER_INTEGRATION=1 (CI sets it), which fails instead.
import { randomUUID } from "node:crypto";
import { defineRelations } from "drizzle-orm";
import { drizzle } from "drizzle-orm/node-postgres";
import { migrate } from "drizzle-orm/node-postgres/migrator";
import { Pool } from "pg";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import {
  type Auth,
  FACTORY_TEST_USER_ID,
  authMigrations,
  authSchema,
  createAuth,
  ensureFactoryTestUser,
} from "../src/index.js";
import { PostgresContainer, dockerAvailable } from "./postgres.js";

const hasDocker = dockerAvailable();
if (!hasDocker && process.env.REQUIRE_DOCKER_INTEGRATION === "1") {
  throw new Error("REQUIRE_DOCKER_INTEGRATION=1 but Docker is not available");
}

const ORIGIN = "http://localhost:3000";
const PASSWORD = "factory test password";
const NEW_PASSWORD = "a brand new password";
// The identity is given with mixed case and padding: ensure stores it trimmed and lowercased.
const IDENTITY = { email: "  Factory.Test@Example.test ", name: "Factory Test User", password: PASSWORD };
const STORED_EMAIL = "factory.test@example.test";
const LOCAL_ENV: NodeJS.ProcessEnv = {
  NODE_ENV: "test",
  BETTER_AUTH_SECRET: "test-secret-test-secret-test-secret-123",
  NEXT_PUBLIC_APP_URL: ORIGIN,
  SIGNUP_ALLOWLIST: "me@example.com",
};

function post(pathname: string, body: unknown, headers: Record<string, string> = {}) {
  return new Request(`${ORIGIN}/api/auth${pathname}`, {
    method: "POST",
    headers: { "content-type": "application/json", origin: ORIGIN, ...headers },
    body: JSON.stringify(body),
  });
}

// An Auth whose database would fail the test if it were touched: the gate and the input checks
// must refuse before any read or write.
function untouchableAuth(baseURL: string) {
  const adapter = { findOne: vi.fn(), create: vi.fn(), update: vi.fn(), deleteMany: vi.fn() };
  const auth = { $context: Promise.resolve({ baseURL, adapter }) };
  return { auth: auth as unknown as Auth, adapter };
}

describe("ensureFactoryTestUser refuses before it touches the database", () => {
  it.each([
    ["NODE_ENV is production", { ...LOCAL_ENV, NODE_ENV: "production" }],
    ["NODE_ENV is unset", { ...LOCAL_ENV, NODE_ENV: undefined }],
    ["NODE_ENV names a staging stage", { ...LOCAL_ENV, NODE_ENV: "staging" }],
  ])("when %s", async (_, env) => {
    const { auth, adapter } = untouchableAuth(ORIGIN);
    await expect(ensureFactoryTestUser(auth, IDENTITY, { env })).rejects.toMatchObject({
      statusCode: 403,
      body: { code: "FACTORY_TEST_USER_NOT_LOCAL" },
    });
    expect(adapter.findOne).not.toHaveBeenCalled();
    expect(adapter.create).not.toHaveBeenCalled();
  });

  it("when the configured base URL is not loopback, even under NODE_ENV=development", async () => {
    const { auth, adapter } = untouchableAuth("https://staging.example.com");
    const env = { ...LOCAL_ENV, NODE_ENV: "development" };
    await expect(ensureFactoryTestUser(auth, IDENTITY, { env })).rejects.toMatchObject({ statusCode: 403 });
    expect(adapter.findOne).not.toHaveBeenCalled();
  });

  it.each([
    ["an email without an @", { ...IDENTITY, email: "not-an-email" }],
    ["a blank name", { ...IDENTITY, name: "   " }],
    ["a password of 7 characters", { ...IDENTITY, password: "1234567" }],
    ["a password of 129 characters", { ...IDENTITY, password: "x".repeat(129) }],
    ["a password with a control character", { ...IDENTITY, password: "control\u0007character" }],
  ])("rejects %s with 400 before any write", async (_, identity) => {
    const { auth, adapter } = untouchableAuth(ORIGIN);
    await expect(ensureFactoryTestUser(auth, identity, { env: LOCAL_ENV })).rejects.toMatchObject({
      statusCode: 400,
      body: { code: "FACTORY_TEST_USER_INVALID" },
    });
    expect(adapter.findOne).not.toHaveBeenCalled();
    expect(adapter.create).not.toHaveBeenCalled();
  });
});

describe.skipIf(!hasDocker)(
  `Factory Test User against PostgreSQL 16${hasDocker ? "" : " (skipped: Docker is not available)"}`,
  () => {
    let postgres: PostgresContainer;
    let admin: Pool;
    const pools: Pool[] = [];

    beforeAll(async () => {
      postgres = await PostgresContainer.start();
      admin = new Pool({ connectionString: postgres.url() });
    });

    afterAll(async () => {
      for (const pool of pools) await pool.end();
      await admin?.end();
      postgres?.remove();
    });

    // A fresh database per test: no test depends on another test's rows or sessions.
    async function setup(env: NodeJS.ProcessEnv = LOCAL_ENV) {
      const name = `ft_${randomUUID().replaceAll("-", "")}`;
      await admin.query(`create database ${name}`);
      const pool = new Pool({ connectionString: postgres.url().replace(/\/app$/, `/${name}`) });
      pools.push(pool);
      const db = drizzle({ client: pool, relations: defineRelations(authSchema) });
      await migrate(db, {
        migrationsFolder: authMigrations.folder,
        migrationsSchema: "drizzle",
        migrationsTable: "__factory_auth_migrations",
      });
      return { pool, env, auth: createAuth({ db, env }) };
    }

    async function count(pool: Pool, sql: string): Promise<number> {
      return Number((await pool.query(sql)).rows[0].n);
    }

    async function signIn(auth: Auth, email: string, password: string): Promise<Response> {
      return auth.handler(post("/sign-in/email", { email, password }));
    }

    async function sessionCookie(auth: Auth, email: string, password: string): Promise<string> {
      const response = await signIn(auth, email, password);
      expect(response.status).toBe(200);
      return (response.headers.get("set-cookie") ?? "").split(";")[0];
    }

    async function sessionUser(auth: Auth, cookie: string): Promise<{ id: string; name: string; email: string } | null> {
      const response = await auth.handler(new Request(`${ORIGIN}/api/auth/get-session`, { headers: { cookie } }));
      const body = await response.json();
      return body?.user ?? null;
    }

    async function signUp(auth: Auth, email: string, password: string): Promise<Response> {
      return auth.handler(post("/sign-up/email", { email, password, name: "Someone" }));
    }

    it("creates the fixed-ID user with a hashed credential, and the identity signs in", async () => {
      const { auth, pool, env } = await setup();
      const result = await ensureFactoryTestUser(auth, IDENTITY, { env });

      expect(result).toEqual({
        id: "factory-test-user",
        email: STORED_EMAIL,
        name: "Factory Test User",
        status: "created",
      });
      const users = await pool.query(`select id, email from factory."user"`);
      expect(users.rows).toEqual([{ id: "factory-test-user", email: STORED_EMAIL }]);
      const stored = await pool.query(`select password from factory.account where user_id = 'factory-test-user'`);
      expect(stored.rows).toHaveLength(1);
      expect(stored.rows[0].password).not.toContain(PASSWORD);

      const response = await signIn(auth, STORED_EMAIL, PASSWORD);
      expect(response.status).toBe(200);
      expect((await response.json()).user.id).toBe(FACTORY_TEST_USER_ID);
    });

    it("answers the same record over HTTP and never returns the password", async () => {
      const { auth } = await setup();
      const response = await auth.handler(post("/factory-test-user/ensure", IDENTITY));
      expect(response.status).toBe(200);
      const body = await response.json();
      expect(body).toEqual({ id: "factory-test-user", email: STORED_EMAIL, name: "Factory Test User", status: "created" });
      expect(JSON.stringify(body)).not.toContain(PASSWORD);
    });

    it("reports unchanged for the same identity, writes nothing and keeps the session valid", async () => {
      const { auth, pool, env } = await setup();
      await ensureFactoryTestUser(auth, IDENTITY, { env });
      const cookie = await sessionCookie(auth, STORED_EMAIL, PASSWORD);
      const before = await pool.query(`select updated_at from factory."user" where id = 'factory-test-user'`);

      const again = await ensureFactoryTestUser(auth, IDENTITY, { env });

      expect(again.status).toBe("unchanged");
      const after = await pool.query(`select updated_at from factory."user" where id = 'factory-test-user'`);
      expect(after.rows).toEqual(before.rows);
      expect((await sessionUser(auth, cookie))?.id).toBe(FACTORY_TEST_USER_ID);
    });

    it("changes the email, name and password of the same row and keeps the project rows that refer to it", async () => {
      const { auth, pool, env } = await setup();
      await ensureFactoryTestUser(auth, IDENTITY, { env });
      await pool.query(
        `create table public.todos (id serial primary key, owner_id text not null references factory."user"(id) on delete cascade)`,
      );
      await pool.query(`insert into public.todos (owner_id) values ('factory-test-user')`);

      const updated = await ensureFactoryTestUser(
        auth,
        { email: "renamed.tester@example.test", name: "Renamed Tester", password: NEW_PASSWORD },
        { env },
      );

      expect(updated).toEqual({
        id: "factory-test-user",
        email: "renamed.tester@example.test",
        name: "Renamed Tester",
        status: "updated",
      });
      const users = await pool.query(`select id, email, name from factory."user"`);
      expect(users.rows).toEqual([{ id: "factory-test-user", email: "renamed.tester@example.test", name: "Renamed Tester" }]);
      expect(await count(pool, `select count(*)::int as n from factory.account where user_id = 'factory-test-user'`)).toBe(1);
      expect(await count(pool, `select count(*)::int as n from public.todos`)).toBe(1);

      expect((await signIn(auth, STORED_EMAIL, PASSWORD)).status).toBe(401);
      expect((await signIn(auth, "renamed.tester@example.test", NEW_PASSWORD)).status).toBe(200);
    });

    it("revokes the old sessions when the password changes", async () => {
      const { auth, env } = await setup();
      await ensureFactoryTestUser(auth, IDENTITY, { env });
      const cookie = await sessionCookie(auth, STORED_EMAIL, PASSWORD);
      expect((await sessionUser(auth, cookie))?.id).toBe(FACTORY_TEST_USER_ID);

      const result = await ensureFactoryTestUser(auth, { ...IDENTITY, password: NEW_PASSWORD }, { env });

      expect(result.status).toBe("updated");
      expect(await sessionUser(auth, cookie)).toBeNull();
      expect((await signIn(auth, STORED_EMAIL, PASSWORD)).status).toBe(401);
      expect((await signIn(auth, STORED_EMAIL, NEW_PASSWORD)).status).toBe(200);
    });

    it("revokes the old sessions when the email changes, but not for a name change alone", async () => {
      const { auth, env } = await setup();
      await ensureFactoryTestUser(auth, IDENTITY, { env });
      const cookie = await sessionCookie(auth, STORED_EMAIL, PASSWORD);

      const renamed = await ensureFactoryTestUser(auth, { ...IDENTITY, name: "Name Only" }, { env });
      expect(renamed).toMatchObject({ status: "updated", name: "Name Only" });
      expect((await sessionUser(auth, cookie))?.name).toBe("Name Only");

      await ensureFactoryTestUser(auth, { ...IDENTITY, email: "moved@example.test" }, { env });
      expect(await sessionUser(auth, cookie)).toBeNull();
    });

    it("refuses to take over an account that already has the email, and creates nothing", async () => {
      const { auth, pool, env } = await setup({ ...LOCAL_ENV, SIGNUP_ALLOWLIST: "someone@example.test" });
      expect((await signUp(auth, "someone@example.test", "someone else password")).status).toBe(200);
      const owner = await pool.query(`select id from factory."user" where email = 'someone@example.test'`);

      await expect(
        ensureFactoryTestUser(auth, { email: "someone@example.test", name: "Factory Test User", password: PASSWORD }, { env }),
      ).rejects.toMatchObject({ statusCode: 409, body: { code: "FACTORY_TEST_USER_EMAIL_TAKEN" } });

      expect(await count(pool, `select count(*)::int as n from factory."user" where id = 'factory-test-user'`)).toBe(0);
      const after = await pool.query(`select id from factory."user" where email = 'someone@example.test'`);
      expect(after.rows).toEqual(owner.rows);
      expect((await signIn(auth, "someone@example.test", "someone else password")).status).toBe(200);
    });

    it("refuses to move the existing test user onto another account's email, and leaves both as they were", async () => {
      const { auth, pool, env } = await setup({ ...LOCAL_ENV, SIGNUP_ALLOWLIST: "someone@example.test" });
      await ensureFactoryTestUser(auth, IDENTITY, { env });
      expect((await signUp(auth, "someone@example.test", "someone else password")).status).toBe(200);

      await expect(
        ensureFactoryTestUser(auth, { email: "someone@example.test", name: "Factory Test User", password: NEW_PASSWORD }, { env }),
      ).rejects.toMatchObject({ statusCode: 409, body: { code: "FACTORY_TEST_USER_EMAIL_TAKEN" } });

      const users = await pool.query(`select id, email from factory."user" order by id`);
      expect(users.rows).toContainEqual({ id: "factory-test-user", email: STORED_EMAIL });
      expect((await signIn(auth, STORED_EMAIL, PASSWORD)).status).toBe(200);
    });

    it.each([
      ["NODE_ENV is production", { ...LOCAL_ENV, NODE_ENV: "production" }],
      ["NODE_ENV is unset", { ...LOCAL_ENV, NODE_ENV: undefined }],
      ["the base URL is a staging host", { ...LOCAL_ENV, NEXT_PUBLIC_APP_URL: "https://staging.example.com" }],
    ])("refuses outside local development when %s, and writes no row", async (_, env) => {
      const { auth, pool } = await setup(env);
      await expect(ensureFactoryTestUser(auth, IDENTITY, { env })).rejects.toMatchObject({
        statusCode: 403,
        body: { code: "FACTORY_TEST_USER_NOT_LOCAL" },
      });
      expect(await count(pool, `select count(*)::int as n from factory."user"`)).toBe(0);
    });

    it("refuses the HTTP endpoint on a staging request host, even with a local base URL", async () => {
      const { auth, pool } = await setup();
      const response = await auth.handler(
        new Request("https://staging.example.com/api/auth/factory-test-user/ensure", {
          method: "POST",
          headers: { "content-type": "application/json", origin: ORIGIN },
          body: JSON.stringify(IDENTITY),
        }),
      );
      expect(response.status).toBe(403);
      expect((await response.json()).code).toBe("FACTORY_TEST_USER_NOT_LOCAL");
      expect(await count(pool, `select count(*)::int as n from factory."user"`)).toBe(0);
    });

    it("refuses the HTTP endpoint in production", async () => {
      const env = { ...LOCAL_ENV, NODE_ENV: "production" };
      const { auth, pool } = await setup(env);
      const response = await auth.handler(post("/factory-test-user/ensure", IDENTITY));
      expect(response.status).toBe(403);
      expect((await response.json()).code).toBe("FACTORY_TEST_USER_NOT_LOCAL");
      expect(await count(pool, `select count(*)::int as n from factory."user"`)).toBe(0);
    });

    it("leaves ordinary sign-up closed to other emails, before and after ensure", async () => {
      const { auth, env } = await setup();
      expect((await signUp(auth, "stranger@example.com", PASSWORD)).status).toBe(403);

      // The identity's email is not on SIGNUP_ALLOWLIST, yet ensure creates it: ensure is not a sign-up.
      expect((await ensureFactoryTestUser(auth, IDENTITY, { env })).status).toBe("created");

      expect((await signUp(auth, "stranger@example.com", PASSWORD)).status).toBe(403);
      expect((await signUp(auth, "me@example.com", PASSWORD)).status).toBe(200);
      expect((await signIn(auth, STORED_EMAIL, PASSWORD)).status).toBe(200);
    });

    it("keeps SIGNUP_OPEN letting any email sign up, before and after ensure", async () => {
      const env = { ...LOCAL_ENV, SIGNUP_ALLOWLIST: "", SIGNUP_OPEN: "true" };
      const { auth } = await setup(env);
      expect((await signUp(auth, "first@example.com", PASSWORD)).status).toBe(200);

      await ensureFactoryTestUser(auth, IDENTITY, { env });

      expect((await signUp(auth, "second@example.com", PASSWORD)).status).toBe(200);
      expect((await signIn(auth, STORED_EMAIL, PASSWORD)).status).toBe(200);
    });
  },
);
