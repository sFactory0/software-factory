// A project scaffolded by `create-app` is ordinary project-owned source: no feature registry,
// manifest, tarball dependency, payload sync or Project Store write. It installs, typechecks,
// tests and builds; its Docker image builds and runs the shared and project migrations through
// Compose; and its standalone server answers /api/health and the auth allowlist.
//
// Needs Docker (PostgreSQL 16), network access (npm registry), pnpm 12, and Python with the
// factory's dependencies. Where Docker or Python is missing the suite is skipped with the reason in
// its name; REQUIRE_DOCKER_INTEGRATION=1 (CI does) fails instead.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import {
  APP_TEMPLATE,
  dockerAvailable,
  freePort,
  getHealth,
  removeDir,
  run,
  startStandalone,
  tryRun,
} from "./helpers.js";

const hasDocker = dockerAvailable();
if (!hasDocker && process.env.REQUIRE_DOCKER_INTEGRATION === "1") {
  throw new Error("REQUIRE_DOCKER_INTEGRATION=1 but Docker is not available");
}

const REPO = path.resolve(APP_TEMPLATE, "..");
const PYTHON = process.env.SF_PYTHON ?? "python3";
// Pinned to this checkout: a `sandbox` package installed elsewhere must not win.
const PYTHON_ENV = { PYTHONPATH: path.join(REPO, "sandboxes"), APP_TEMPLATE_DIR: APP_TEMPLATE };
const hasPython = tryRun(PYTHON, ["-c", "import sandbox.app_scaffolder"], { env: PYTHON_ENV }).status === 0;
if (hasDocker && !hasPython && process.env.REQUIRE_DOCKER_INTEGRATION === "1") {
  throw new Error(`REQUIRE_DOCKER_INTEGRATION=1 but ${PYTHON} cannot import the factory's sandbox package`);
}
const skipReason = !hasDocker ? "skipped: Docker is not available" : !hasPython ? "skipped: Python cannot import the factory's sandbox package" : "";

const CREATE_APP = path.join(REPO, "sandboxes/scripts/create_app.py");
const SUFFIX = Math.random().toString(36).slice(2, 8);
const PASSWORD = "correct horse battery staple";

function filesUnder(directory: string): string[] {
  const found: string[] = [];
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    if (entry.name === "node_modules" || entry.name === ".git" || entry.name === ".next") continue;
    const absolute = path.join(directory, entry.name);
    if (entry.isDirectory()) found.push(...filesUnder(absolute));
    else found.push(absolute);
  }
  return found;
}

describe.skipIf(!hasDocker || !hasPython)(
  `a project scaffolded by create-app is project-owned, builds, migrates and passes health${skipReason ? ` (${skipReason})` : ""}`,
  () => {
    let work: string;
    let project: string;
    let web: string;
    let dbPort: number;
    let dbContainer: string;
    const composeEnv: NodeJS.ProcessEnv = {};
    let databaseStarted = false;

    const pnpm = (...args: string[]) => run("pnpm", args, { cwd: project, env: { NEXT_TELEMETRY_DISABLED: "1" } });
    const compose = (...args: string[]) =>
      run("docker", ["compose", "-p", `sf-it-scaffold-${SUFFIX}`, "-f", "docker-compose.db.yml", ...args], {
        cwd: project,
        env: composeEnv,
      });
    const fullCompose = (...args: string[]) =>
      run(
        "docker",
        ["compose", "-p", `sf-it-scaffold-${SUFFIX}`, "-f", "docker-compose.yml", "-f", "docker-compose.db.yml", ...args],
        { cwd: project, env: composeEnv },
      );
    const databaseUrl = () => `postgres://postgres:postgres@localhost:${dbPort}/app`;
    const query = (statement: string) =>
      run("docker", ["exec", dbContainer, "psql", "-U", "postgres", "-d", "app", "-tAc", statement]).trim();

    beforeAll(async () => {
      work = fs.mkdtempSync(path.join(os.tmpdir(), "sf-create-app-"));
      project = path.join(work, "my-app");
      web = path.join(project, "apps/web");
      dbPort = await freePort();
      dbContainer = `sf-it-scaffold-db-${SUFFIX}`;
      Object.assign(composeEnv, {
        DATABASE_LOCAL_PORT: String(dbPort),
        DATABASE_CONTAINER_NAME: dbContainer,
      });
    });

    afterAll(() => {
      if (databaseStarted) tryRun("docker", ["compose", "-p", `sf-it-scaffold-${SUFFIX}`, "-f", "docker-compose.db.yml", "down", "-v", "--remove-orphans"], { cwd: project, env: composeEnv });
      tryRun("docker", ["rm", "-f", dbContainer]);
      removeDir(work);
    });

    it("scaffolds project-owned source files with no feature registry, tarball dependency or manifest", () => {
      const result = tryRun(PYTHON, [CREATE_APP, project, "-y", "--no-install", "--no-git", "--no-skills"], { env: PYTHON_ENV });
      expect(result.status, result.output).toBe(0);

      const manifest = JSON.parse(fs.readFileSync(path.join(web, "package.json"), "utf8"));
      expect(manifest.name).toBe("my-app-web");
      for (const alias of ["@repo/web", "@repo/styling", "@repo/db", "@repo/auth"]) {
        expect(manifest.dependencies[alias], alias).toBe("workspace:*");
      }
      for (const forbidden of ["features.json", "VERSION", ".npmrc", "scripts/assert-prebuilt.mjs"]) {
        expect(fs.existsSync(path.join(project, forbidden)), forbidden).toBe(false);
      }
      for (const name of ["web", "styling", "db", "auth"]) {
        expect(fs.existsSync(path.join(project, "packages", name, "src", "index.ts")), name).toBe(true);
      }
      expect(fs.existsSync(path.join(project, "packages", "web", "payload"))).toBe(false);
      for (const file of [
        "Dockerfile",
        ".dockerignore",
        "docker-compose.yml",
        "pnpm-workspace.yaml",
        ".github/workflows/factory-image.yml",
        "docker-compose.db.yml",
        "apps/web/drizzle.config.ts",
        "apps/web/lib/auth.ts",
      ]) {
        expect(fs.existsSync(path.join(project, file)), file).toBe(true);
      }
      const text = filesUnder(project)
        .map((file) => fs.readFileSync(file, "utf8"))
        .join("\n");
      for (const removed of ["Factory-Owned", "Factory-owned", "projects status", "Feature Version", "Project Store", "adopt-project", "maintain-project"]) {
        expect(text, removed).not.toContain(removed);
      }
      expect(text).not.toMatch(/@repo\/\w+":\s*"https:\/\/github\.com\//);
      expect(fs.readFileSync(path.join(project, "AGENTS.md"), "utf8")).toContain("project-owned");
      expect(fs.readFileSync(path.join(project, "README.md"), "utf8")).toContain("project-owned");
    });

    it("installs, typechecks, passes its own tests and builds for production", () => {
      pnpm("install");
      pnpm("typecheck");
      pnpm("test");
      pnpm("build");
      expect(fs.existsSync(path.join(web, ".next/standalone/apps/web/server.js"))).toBe(true);
    });

    it("starts the local PostgreSQL compose service, generates the project migration and applies shared then project migrations", () => {
      compose("up", "-d", "--wait", "--wait-timeout", "120");
      databaseStarted = true;

      const generated = pnpm("--filter", "./apps/web", "db:generate");
      expect(generated).toMatch(/drizzle|migration/i);
      const [folder, ...others] = fs.readdirSync(path.join(web, "drizzle"));
      expect(others).toEqual([]);
      const sql = fs.readFileSync(path.join(web, "drizzle", folder!, "migration.sql"), "utf8");
      expect(sql).toMatch(/CREATE TABLE "items"/);
      expect(sql).not.toMatch(/factory/);

      const migrated = run("pnpm", ["--filter", "./apps/web", "db:migrate"], {
        cwd: project,
        env: { DATABASE_URL: databaseUrl() },
      });
      expect(migrated).toContain("migrations applied");
      expect(run("pnpm", ["--filter", "./apps/web", "db:migrate"], {
        cwd: project,
        env: { DATABASE_URL: databaseUrl() },
      })).toContain("migrations applied");

      expect(query("select count(*) from drizzle.__factory_db_migrations")).toBe("1");
      expect(query("select count(*) from drizzle.__factory_auth_migrations")).toBe("1");
      expect(query("select count(*) from information_schema.tables where table_schema = 'public' and table_name = 'items'")).toBe("1");
      expect(query("select string_agg(table_name, ',' order by table_name) from information_schema.tables where table_schema = 'factory'")).toBe("account,session,user,verification");
    });

    it("builds the generated Docker image and applies the shared and project migrations through Compose", () => {
      for (const statement of [
        "DROP SCHEMA IF EXISTS drizzle CASCADE",
        "DROP SCHEMA IF EXISTS factory CASCADE",
        "DROP TABLE IF EXISTS items CASCADE",
      ]) {
        query(statement);
      }
      expect(query("select count(*) from information_schema.tables where table_schema in ('drizzle', 'factory')")).toBe("0");

      fullCompose("--profile", "migrate", "build", "web", "migrate");
      const migrated = fullCompose(
        "--profile", "migrate", "run", "--rm",
        "-e", "DATABASE_URL=postgres://postgres:postgres@database:5432/app",
        "migrate",
      );
      expect(migrated).toContain("migrations applied");
      expect(query("select count(*) from drizzle.__factory_db_migrations")).toBe("1");
      expect(query("select count(*) from drizzle.__factory_auth_migrations")).toBe("1");
      expect(query("select count(*) from information_schema.tables where table_schema = 'public' and table_name = 'items'")).toBe("1");
      expect(query("select string_agg(table_name, ',' order by table_name) from information_schema.tables where table_schema = 'factory'")).toBe("account,session,user,verification");
    });

    it("serves /api/health with the database ok and degraded when it stops, and enforces the sign-up allowlist", async () => {
      const port = await freePort();
      const env = {
        DATABASE_URL: databaseUrl(),
        BETTER_AUTH_SECRET: "integration-secret-integration-secret-1234",
        NEXT_PUBLIC_APP_URL: `http://127.0.0.1:${port}`,
        SIGNUP_ALLOWLIST: "me@example.com",
      };
      const running = await startStandalone(path.join(web, ".next/standalone"), env, { port, entry: "apps/web/server.js" });
      try {
        const health = await getHealth(port);
        expect(health.status).toBe(200);
        expect(health.body.status).toBe("ok");
        expect(health.body.checks).toEqual({ database: "ok" });

        const post = (pathname: string, body: unknown) =>
          fetch(`http://127.0.0.1:${port}/api/auth${pathname}`, {
            method: "POST",
            headers: { "content-type": "application/json", origin: `http://127.0.0.1:${port}` },
            body: JSON.stringify(body),
          });
        expect((await post("/sign-up/email", { email: "me@example.com", password: PASSWORD, name: "Me" })).status).toBe(200);
        expect((await post("/sign-up/email", { email: "stranger@example.com", password: PASSWORD, name: "No" })).status).toBe(403);

        compose("stop", "database");
        const degraded = await getHealth(port);
        expect(degraded.status).toBe(200);
        expect(degraded.body).toMatchObject({ status: "degraded", checks: { database: "unavailable" } });
      } finally {
        await running.stop();
      }
    });
  },
);
