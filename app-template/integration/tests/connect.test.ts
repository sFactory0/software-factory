// End-to-end check of the prebuilt factory packages, repeating the spike of
// ADR 0137 and closing two gaps it listed: TLS with RESOURCE_PLANE_CA_CERT, and
// a Docker image built with the packages installed from tarballs.
//
// Needs Docker and network access (npm registry, Docker Hub). Where Docker is
// missing the suite is skipped with the reason in its name; set
// REQUIRE_DOCKER_INTEGRATION=1 (CI does) to fail instead of skipping.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import {
  APP_TEMPLATE,
  dockerAvailable,
  freePort,
  getHealth,
  packPackage,
  removeDir,
  run,
  startStandalone,
  tryRun,
  waitFor,
} from "./helpers.js";
import { PostgresContainer, generateTls } from "./postgres.js";
import { STORAGE_HOST, SeaweedFsContainer } from "./seaweedfs.js";

const hasDocker = dockerAvailable();
if (!hasDocker && process.env.REQUIRE_DOCKER_INTEGRATION === "1") {
  throw new Error("REQUIRE_DOCKER_INTEGRATION=1 but Docker is not available");
}
const skipReason = "skipped: Docker is not available";

const FIXTURE = path.join(import.meta.dirname, "../fixtures/consumer");
const ASSERT_PREBUILT = path.join(APP_TEMPLATE, "scripts/assert-prebuilt.mjs");
const SUFFIX = Math.random().toString(36).slice(2, 8);
const NETWORK = `sf-it-net-${SUFFIX}`;
const IMAGE = `sf-it-consumer:${SUFFIX}`;
const TLS_ALIAS = "tls-db";
const PASSWORD = "correct horse battery staple";

/** Sends a JSON request to a running consumer's auth endpoints. */
async function authRequest(port: number, pathname: string, body: unknown, headers: Record<string, string> = {}) {
  const response = await fetch(`http://127.0.0.1:${port}/api/auth${pathname}`, {
    method: "POST",
    // A browser sends its origin; Better Auth refuses a request that names another.
    headers: { "content-type": "application/json", origin: `http://127.0.0.1:${port}`, ...headers },
    body: JSON.stringify(body),
  });
  return { status: response.status, body: await response.json().catch(() => ({})), headers: response.headers };
}
const BUCKET = "my-app-files";

describe.skipIf(!hasDocker)(
  `factory packages in a fresh Next app against PostgreSQL 16${hasDocker ? "" : ` (${skipReason})`}`,
  () => {
    let work: string;
    let consumer: string;
    const tarballs: Record<"web" | "db" | "auth" | "storage", string> = { web: "", db: "", auth: "", storage: "" };
    let plain: PostgresContainer;
    let secure: PostgresContainer;
    let seaweed: SeaweedFsContainer;
    let storageEnv: NodeJS.ProcessEnv;
    let caPath: string;
    const containers: string[] = [];

    beforeAll(() => {
      work = fs.mkdtempSync(path.join(os.tmpdir(), "sf-integration-"));
      consumer = path.join(work, "my-app");
    });

    afterAll(() => {
      seaweed?.remove();
      for (const name of containers) tryRun("docker", ["rm", "-f", name]);
      tryRun("docker", ["network", "rm", NETWORK]);
      tryRun("docker", ["rmi", "-f", IMAGE]);
      removeDir(work);
    });

    it("packs each package with prebuilt output only", () => {
      const packDir = path.join(work, "packs");
      fs.mkdirSync(packDir);
      for (const name of ["web", "db", "auth", "storage"] as const) {
        tarballs[name] = packPackage(name, packDir);
        run("node", [ASSERT_PREBUILT, tarballs[name]]);
      }
      for (const name of ["db", "auth"] as const) {
        expect(run("tar", ["-tzf", tarballs[name]])).toMatch(/package\/migrations\/.+\/migration\.sql/);
      }
      // The storage package carries the local object-storage definition, not source.
      expect(run("tar", ["-tzf", tarballs.storage])).toContain("package/payload/docker-compose.storage.yml");
    });

    it("rejects a tarball that ships TypeScript source", () => {
      const staging = path.join(work, "bad/package/dist");
      fs.mkdirSync(staging, { recursive: true });
      fs.writeFileSync(path.join(staging, "index.js"), "");
      fs.writeFileSync(path.join(staging, "index.d.ts"), "");
      fs.writeFileSync(path.join(staging, "index.ts"), "");
      fs.writeFileSync(path.join(work, "bad/package/package.json"), "{}");
      const tarball = path.join(work, "bad.tgz");
      run("tar", ["-czf", tarball, "-C", path.join(work, "bad"), "package"]);
      const result = tryRun("node", [ASSERT_PREBUILT, tarball]);
      expect(result.status).toBe(1);
      expect(result.output).toContain("TypeScript source in package: package/dist/index.ts");
    });

    it("installs the tarballs under @repo/* aliases and builds the app", () => {
      fs.cpSync(FIXTURE, consumer, { recursive: true });
      fs.copyFileSync(tarballs.web, path.join(consumer, "vendor/web.tgz"));
      fs.copyFileSync(tarballs.db, path.join(consumer, "vendor/db.tgz"));
      fs.copyFileSync(tarballs.auth, path.join(consumer, "vendor/auth.tgz"));
      fs.copyFileSync(tarballs.storage, path.join(consumer, "vendor/storage.tgz"));
      run("pnpm", ["install"], { cwd: consumer });

      // The aliases resolve to the factory packages, with no TypeScript source.
      for (const [alias, pkg] of [["web", "@software-factory/web"], ["db", "@software-factory/db"], ["auth", "@software-factory/auth"], ["storage", "@software-factory/storage"]]) {
        const installed = path.join(consumer, "node_modules/@repo", alias);
        const manifest = JSON.parse(fs.readFileSync(path.join(installed, "package.json"), "utf8"));
        expect(manifest.name).toBe(pkg);
        expect(fs.existsSync(path.join(installed, "src"))).toBe(false);
      }

      run("pnpm", ["exec", "next", "build"], {
        cwd: consumer,
        env: { NEXT_TELEMETRY_DISABLED: "1", NODE_ENV: "production" },
      });
      expect(fs.existsSync(path.join(consumer, ".next/standalone/server.js"))).toBe(true);
      // Standalone output does not include static assets; the health route needs none.
    });

    it("applies factory migrations first, then the project's, and is idempotent", async () => {
      run("docker", ["network", "create", NETWORK]);
      containers.push(`sf-it-plain-${SUFFIX}`);
      plain = await PostgresContainer.start({ name: `sf-it-plain-${SUFFIX}`, network: NETWORK });
      expect(plain.query("show server_version_num").startsWith("16")).toBe(true);

      const env = { DATABASE_URL: plain.url() };
      // The project's own generate sees only its tables, not the factory's.
      const generated = run("pnpm", ["exec", "drizzle-kit", "generate"], { cwd: consumer });
      expect(generated).toMatch(/nothing to migrate|No schema changes/i);

      const first = run("node", ["scripts/migrate.mjs"], { cwd: consumer, env });
      expect(first).toContain("migrations applied");
      const again = run("node", ["scripts/migrate.mjs"], { cwd: consumer, env });
      expect(again).toContain("migrations applied");

      // Factory schema exists; project tables are in the project's own schema.
      expect(plain.query("select count(*) from pg_namespace where nspname = 'factory'")).toBe("1");
      expect(plain.query("select count(*) from information_schema.tables where table_schema = 'public' and table_name in ('notes', 'todos')")).toBe("2");
      // Each factory folder has its own tracking table in `drizzle`, never in `factory`.
      expect(plain.query("select count(*) from drizzle.__factory_db_migrations")).toBe("1");
      expect(plain.query("select count(*) from drizzle.__factory_auth_migrations")).toBe("1");
      expect(plain.query("select count(*) from drizzle.__drizzle_migrations")).toBe("2");
      // The only tables in `factory` are the authentication tables, which the project's table references.
      expect(plain.query("select string_agg(table_name, ',' order by table_name) from information_schema.tables where table_schema = 'factory'")).toBe("account,session,user,verification");
      expect(plain.query("select count(*) from information_schema.table_constraints where constraint_type = 'FOREIGN KEY' and table_schema = 'public' and table_name = 'todos'")).toBe("1");
    });

    it("never creates the authentication tables for a project that does not pass them", async () => {
      plain.query("create database without_auth");
      const url = plain.url().replace(/\/app$/, "/without_auth");
      const script = `
        import { createDb, dbMigrations, runMigrations } from "@repo/db";
        const db = createDb({});
        await runMigrations(db, { factoryMigrations: [dbMigrations] });
        await db.$client.end();
        console.log("done");`;
      expect(run("node", ["--input-type=module", "-e", script], { cwd: consumer, env: { DATABASE_URL: url } })).toContain("done");
      const query = (sql: string) =>
        run("docker", ["exec", plain.name, "psql", "-h", "127.0.0.1", "-U", "postgres", "-d", "without_auth", "-tAc", sql]).trim();
      expect(query("select count(*) from pg_namespace where nspname = 'factory'")).toBe("1");
      expect(query("select count(*) from information_schema.tables where table_schema = 'factory'")).toBe("0");
      expect(query("select count(*) from information_schema.tables where table_name = '__factory_auth_migrations'")).toBe("0");
    });

    it("signs up an allowlisted email, refuses another with 403, and signs in", async () => {
      const port = await freePort();
      const env = {
        DATABASE_URL: plain.url(),
        BETTER_AUTH_SECRET: "integration-secret-integration-secret-1234",
        NEXT_PUBLIC_APP_URL: `http://127.0.0.1:${port}`,
        SIGNUP_ALLOWLIST: "me@example.com, Friend@Example.com",
      };
      const server = await startStandalone(consumer, env, { port });
      try {
        const allowed = await authRequest(port, "/sign-up/email", { email: "Me@Example.com", password: PASSWORD, name: "Me" });
        expect(allowed.status).toBe(200);
        expect(allowed.body.user.email).toBe("me@example.com");
        expect(plain.query(`select count(*) from factory."user" where email = 'me@example.com'`)).toBe("1");

        const refused = await authRequest(port, "/sign-up/email", { email: "stranger@example.com", password: PASSWORD, name: "No" });
        expect(refused.status).toBe(403);
        expect(refused.body.message).toBe("Sign-up is closed");
        expect(plain.query(`select count(*) from factory."user" where email = 'stranger@example.com'`)).toBe("0");

        const signIn = await authRequest(port, "/sign-in/email", { email: "me@example.com", password: PASSWORD });
        expect(signIn.status).toBe(200);
        const cookie = (signIn.headers.get("set-cookie") ?? "").split(";")[0];
        const session = await fetch(`http://127.0.0.1:${port}/api/auth/get-session`, { headers: { cookie } });
        expect((await session.json()).user.email).toBe("me@example.com");

        // The origin (CSRF) check is live, not skipped as in a test environment:
        // a request that carries the session cookie from another origin is refused.
        const foreign = await authRequest(port, "/sign-out", {}, { cookie, origin: "https://evil.example" });
        expect(foreign.status).toBe(403);
        expect((await fetch(`http://127.0.0.1:${port}/api/auth/get-session`, { headers: { cookie } }).then((r) => r.json())).user.email).toBe("me@example.com");

        const wrong = await authRequest(port, "/sign-in/email", { email: "me@example.com", password: "not the password" });
        expect(wrong.status).toBe(401);

        // A project table can reference the factory's user.
        plain.query(`insert into todos (owner_id, title) select id, 'first' from factory."user" where email = 'me@example.com'`);
        expect(plain.query("select count(*) from todos")).toBe("1");
      } finally {
        await server.stop();
      }
    });

    it("closes sign-up when SIGNUP_ALLOWLIST is empty or missing, and still signs existing accounts in", async () => {
      for (const allowlist of ["", undefined]) {
        const port = await freePort();
        const env: NodeJS.ProcessEnv = {
          DATABASE_URL: plain.url(),
          BETTER_AUTH_SECRET: "integration-secret-integration-secret-1234",
          NEXT_PUBLIC_APP_URL: `http://127.0.0.1:${port}`,
          SIGNUP_ALLOWLIST: allowlist,
        };
        if (allowlist === undefined) delete env.SIGNUP_ALLOWLIST;
        const server = await startStandalone(consumer, env, { port });
        try {
          const closed = await authRequest(port, "/sign-up/email", { email: "me@example.com", password: PASSWORD, name: "Me" });
          expect(closed.status).toBe(403);
          expect(closed.body.message).toBe("Sign-up is closed");
          const signIn = await authRequest(port, "/sign-in/email", { email: "me@example.com", password: PASSWORD });
          expect(signIn.status).toBe(200);
        } finally {
          await server.stop();
        }
      }
    });

    it("refuses to serve auth in production without BETTER_AUTH_SECRET", async () => {
      const port = await freePort();
      const env: NodeJS.ProcessEnv = { DATABASE_URL: plain.url(), NEXT_PUBLIC_APP_URL: `http://127.0.0.1:${port}`, SIGNUP_ALLOWLIST: "me@example.com" };
      delete env.BETTER_AUTH_SECRET;
      const server = await startStandalone(consumer, env, { port });
      try {
        const response = await authRequest(port, "/sign-in/email", { email: "me@example.com", password: PASSWORD });
        expect(response.status).toBe(500);
        // The rest of the app is unaffected.
        expect((await getHealth(port)).status).toBe(200);
      } finally {
        await server.stop();
      }
    });

    it("starts the local object storage from the storage package's payload", async () => {
      containers.push(`sf-it-storage-${SUFFIX}`);
      seaweed = await SeaweedFsContainer.start({
        name: `sf-it-storage-${SUFFIX}`,
        network: NETWORK,
      });
      storageEnv = seaweed.hostEnv(BUCKET);
      expect(storageEnv.AWS_ENDPOINT_URL_S3).toMatch(/^http:\/\/127\.0\.0\.1:\d+$/);
    });

    it("answers 200 with checks ok, then 200 degraded while the database or the object storage is stopped", async () => {
      const server = await startStandalone(consumer, { DATABASE_URL: plain.url(), ...storageEnv });
      try {
        // The first write to a fresh SeaweedFS grows its first volume and can
        // outlast the handler's 5 s limit, so wait for the check to settle.
        const up = await waitFor("storage to report ok", async () => {
          const health = await getHealth(server.port);
          return health.body.checks.storage === "ok" ? health : undefined;
        });
        expect(up.status).toBe(200);
        expect(up.body.status).toBe("ok");
        expect(up.body.checks).toEqual({ database: "ok", storage: "ok" });
        expect(typeof up.body.uptime).toBe("number");
        expect(up.body.environment).toBe("production");

        plain.stop();
        const down = await getHealth(server.port);
        expect(down.status).toBe(200);
        expect(down.body.status).toBe("degraded");
        expect(down.body.checks).toEqual({ database: "unavailable", storage: "ok" });

        // A dropped connection must not crash the server, and it recovers.
        await plain.restart();
        const recovered = await waitFor("health to recover", async () => {
          const health = await getHealth(server.port);
          return health.body.checks.database === "ok" ? health : undefined;
        });
        expect(recovered.status).toBe(200);
        expect(recovered.body.status).toBe("ok");

        // The same holds for the object storage, and it recovers too.
        seaweed.stop();
        const noStorage = await getHealth(server.port);
        expect(noStorage.status).toBe(200);
        expect(noStorage.body.status).toBe("degraded");
        expect(noStorage.body.checks).toEqual({ database: "ok", storage: "unavailable" });
        seaweed.restart();
        const storageBack = await waitFor("storage health to recover", async () => {
          const health = await getHealth(server.port);
          return health.body.checks.storage === "ok" ? health : undefined;
        });
        expect(storageBack.body.status).toBe("ok");
      } finally {
        await server.stop();
      }
    });

    it("connects over TLS with RESOURCE_PLANE_CA_CERT and refuses an untrusted CA", async () => {
      const tls = generateTls(path.join(work, "tls"), ["localhost", "127.0.0.1", TLS_ALIAS]);
      caPath = tls.caPath;
      containers.push(`sf-it-tls-${SUFFIX}`);
      secure = await PostgresContainer.start({
        name: `sf-it-tls-${SUFFIX}`,
        network: NETWORK,
        networkAlias: TLS_ALIAS,
        tls,
      });
      expect(secure.query("show ssl")).toBe("on");

      const url = secure.url("?sslmode=verify-full");
      const env = { DATABASE_URL: url, RESOURCE_PLANE_CA_CERT: caPath, ...storageEnv };
      // The database answers but has no schema yet: the check must not report it `ok`.
      const unmigrated = await startStandalone(consumer, env);
      try {
        const health = await getHealth(unmigrated.port);
        expect(health.status).toBe(200);
        expect(health.body.checks).toEqual({ database: "unavailable", storage: "ok" });
      } finally {
        await unmigrated.stop();
      }

      expect(run("node", ["scripts/migrate.mjs"], { cwd: consumer, env })).toContain("migrations applied");
      expect(secure.query("select count(*) from drizzle.__factory_db_migrations")).toBe("1");

      const trusted = await startStandalone(consumer, env);
      try {
        const health = await getHealth(trusted.port);
        expect(health.status).toBe(200);
        expect(health.body.checks).toEqual({ database: "ok", storage: "ok" });
      } finally {
        await trusted.stop();
      }

      // Without the CA the self-signed server certificate must not be trusted.
      const untrusted = await startStandalone(consumer, { DATABASE_URL: url, ...storageEnv });
      try {
        const health = await getHealth(untrusted.port);
        expect(health.status).toBe(200);
        expect(health.body.status).toBe("degraded");
        expect(health.body.checks).toEqual({ database: "unavailable", storage: "ok" });
      } finally {
        await untrusted.stop();
      }

      // A missing CA file is an error, not a silent fallback.
      const missing = tryRun("node", ["scripts/migrate.mjs"], {
        cwd: consumer,
        env: { DATABASE_URL: url, RESOURCE_PLANE_CA_CERT: path.join(work, "missing.crt") },
      });
      expect(missing.status).not.toBe(0);
      expect(missing.output).toContain("RESOURCE_PLANE_CA_CERT");
    });

    it("builds the consumer in Docker from the tarballs and runs it against the TLS database", async () => {
      run("docker", ["build", "--tag", IMAGE, consumer], { env: { DOCKER_BUILDKIT: "1" } });

      const name = `sf-it-app-${SUFFIX}`;
      containers.push(name);
      const port = await freePort();
      run("docker", [
        "run", "-d", "--name", name, "--network", NETWORK,
        "-p", `127.0.0.1:${port}:3000`,
        // The same layout deploy-app uses: the CA staged at /app/.certs/ca.crt.
        "-v", `${path.dirname(caPath)}:/app/.certs:ro`,
        "-e", "RESOURCE_PLANE_CA_CERT=/app/.certs/ca.crt",
        "-e", `DATABASE_URL=postgres://postgres:postgres@${TLS_ALIAS}:5432/app?sslmode=verify-full`,
        "-e", "BETTER_AUTH_SECRET=integration-secret-integration-secret-1234",
        "-e", `NEXT_PUBLIC_APP_URL=http://127.0.0.1:${port}`,
        "-e", "SIGNUP_ALLOWLIST=docker@example.com",
        // The AWS SDK variables Provisioning records in staging.env, pointing at the local object storage.
        ...Object.entries(seaweed.envFor(`http://${STORAGE_HOST}:8333`, BUCKET)).flatMap(([key, value]) => ["-e", `${key}=${value}`]),
        IMAGE,
      ]);
      const health = await waitFor("the container to report database and storage ok", async () => {
        try {
          const result = await getHealth(port);
          return result.body.checks.database === "ok" && result.body.checks.storage === "ok" ? result : undefined;
        } catch {
          return undefined;
        }
      }, 90_000);
      expect(health.status).toBe(200);
      expect(health.body.status).toBe("ok");

      // Sign-up works in the image: the tables were migrated over TLS above.
      const signedUp = await authRequest(port, "/sign-up/email", { email: "docker@example.com", password: PASSWORD, name: "Docker" });
      expect(signedUp.status, JSON.stringify(signedUp.body)).toBe(200);
      expect((await authRequest(port, "/sign-up/email", { email: "other@example.com", password: PASSWORD, name: "No" })).status).toBe(403);

      // The container's own health check fails on HTTP errors only, so a
      // stopped database must leave it answering 200.
      secure.stop();
      seaweed.stop();
      const degraded = await getHealth(port).catch((error) => {
        // Say why the container stopped answering instead of only that it did.
        const state = tryRun("docker", ["inspect", "--format", "{{json .State}}", name]).output;
        const logs = tryRun("docker", ["logs", "--tail", "40", name]).output;
        throw new Error(`${String(error)}\ncontainer state: ${state}\ncontainer logs:\n${logs}`);
      });
      expect(degraded.status).toBe(200);
      expect(degraded.body.status).toBe("degraded");
      expect(degraded.body.checks).toEqual({ database: "unavailable", storage: "unavailable" });
    });
  },
);
