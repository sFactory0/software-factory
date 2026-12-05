// A project scaffolded by `create-app` (ADR 0135, ADR 0137, ADR 0141): it depends on the released
// packages by URL, builds, migrates, answers /api/health with the database `ok`, and is clean for
// `projects sync --check` and `projects detect`.
//
// The real `create-app` runs, so the dependency lines are the ones `features.json` computes
// (https://github.com/<repository>/releases/download/...). The test cannot download from GitHub in CI,
// so it packs the packages in this repository, serves them from a local HTTP server at the same paths
// (a 302 to an extension-less location, as GitHub does), and points the host of each dependency line
// at that server before `pnpm install`. Everything after the host is as released.
//
// Needs Docker (PostgreSQL 16), network access (npm registry), pnpm 12, and Python with the
// factory's dependencies. Where Docker or Python is missing the suite is skipped with the reason in
// its name; REQUIRE_DOCKER_INTEGRATION=1 (CI does) fails instead.
import { createHash } from "node:crypto";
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
  tryRunAsync,
} from "./helpers.js";
import { PostgresContainer } from "./postgres.js";
import { TarballServer } from "./tarball-server.js";

const hasDocker = dockerAvailable();
if (!hasDocker && process.env.REQUIRE_DOCKER_INTEGRATION === "1") {
  throw new Error("REQUIRE_DOCKER_INTEGRATION=1 but Docker is not available");
}

const REPO = path.resolve(APP_TEMPLATE, "..");
const PYTHON = process.env.SF_PYTHON ?? "python3";
// Pinned to this checkout: a `sandbox` package installed elsewhere must not win.
const PYTHON_ENV = { PYTHONPATH: path.join(REPO, "sandboxes"), APP_TEMPLATE_DIR: APP_TEMPLATE };
const hasPython = tryRun(PYTHON, ["-c", "import sandbox.projects._cli"], { env: PYTHON_ENV }).status === 0;
if (hasDocker && !hasPython && process.env.REQUIRE_DOCKER_INTEGRATION === "1") {
  throw new Error(`REQUIRE_DOCKER_INTEGRATION=1 but ${PYTHON} cannot import the factory's sandbox package`);
}
const skipReason = !hasDocker ? "skipped: Docker is not available" : !hasPython ? "skipped: Python cannot import the factory's sandbox package" : "";

const CREATE_APP = path.join(REPO, "sandboxes/scripts/create_app.py");
const DETECT = path.join(import.meta.dirname, "detect-scaffold.py");
const SUFFIX = Math.random().toString(36).slice(2, 8);
const PACKAGES = { web: "@repo/web", db: "@repo/db", auth: "@repo/auth", styling: "@repo/styling" } as const;
// The features a default `create-app` adopts, with their registry versions, in registry order.
const ADOPTED = { web: "1.1.1", styling: "1.0.0", auth: "1.0.0", database: "1.2.0" };
const PASSWORD = "correct horse battery staple";

const { distribution, features } = JSON.parse(fs.readFileSync(path.join(APP_TEMPLATE, "features.json"), "utf8"));
const fill = (template: string, name: string, version: string) =>
  template.replaceAll("{name}", name).replaceAll("{version}", version);
const releasePath = (name: string, version: string) =>
  `${fill(distribution.tagTemplate, name, version)}/${fill(distribution.assetTemplate, name, version)}`;
const GITHUB = `https://github.com/${distribution.repository}/releases/download/`;

function sha512Of(file: string): string {
  return `sha512-${createHash("sha512").update(fs.readFileSync(file)).digest("base64")}`;
}

describe.skipIf(!hasDocker || !hasPython)(
  `a project scaffolded by create-app builds, migrates and passes health${skipReason ? ` (${skipReason})` : ""}`,
  () => {
    let work: string;
    let project: string;
    let web: string;
    let server: TarballServer;
    let database: PostgresContainer | undefined;
    const tarballs = {} as Record<keyof typeof PACKAGES, string>;
    const containers: string[] = [];

    const projects = (...args: string[]) =>
      tryRun(PYTHON, ["-m", "sandbox.main", "projects", ...args, "my-app", "--dir", project], { env: PYTHON_ENV });
    const pnpm = (...args: string[]) => run("pnpm", args, { cwd: project, env: { NEXT_TELEMETRY_DISABLED: "1" } });

    beforeAll(() => {
      work = fs.mkdtempSync(path.join(os.tmpdir(), "sf-create-app-"));
      project = path.join(work, "my-app");
      web = path.join(project, "apps/web");
    });

    afterAll(async () => {
      for (const name of containers) tryRun("docker", ["rm", "-f", name]);
      await server?.stop();
      removeDir(work);
    });

    it("packs the packages and serves them at the paths features.json computes", async () => {
      server = await TarballServer.start();
      for (const name of Object.keys(PACKAGES) as (keyof typeof PACKAGES)[]) {
        tarballs[name] = packPackage(name, path.join(work, "packs"));
        const { version } = JSON.parse(fs.readFileSync(path.join(APP_TEMPLATE, "packages", name, "package.json"), "utf8"));
        server.serve(releasePath(name, version), fs.readFileSync(tarballs[name]));
      }
    });

    it("scaffolds with URL dependencies computed from features.json, never hard-coded", () => {
      const result = tryRun(PYTHON, [CREATE_APP, project, "-y", "--no-install", "--no-git", "--no-skills"], { env: PYTHON_ENV });
      expect(result.status, result.output).toBe(0);
      expect(result.output).toContain("Adopted features: web 1.1.1, styling 1.0.0, auth 1.0.0, database 1.2.0");

      const manifest = JSON.parse(fs.readFileSync(path.join(web, "package.json"), "utf8"));
      for (const [name, alias] of Object.entries(PACKAGES)) {
        const feature = Object.values<{ source: string | null; version: string }>(features).find((entry) => entry.source === `packages/${name}`)!;
        expect(manifest.dependencies[alias]).toBe(`${GITHUB}${releasePath(name, feature.version)}`);
      }
      // The two names that differ from the package directory: the app is not called `@repo/web`.
      expect(manifest.name).toBe("my-app-web");
      for (const forbidden of [".npmrc", "packages", "apps/web/overlay-db"]) expect(fs.existsSync(path.join(project, forbidden)), forbidden).toBe(false);
      // The payload files are there before any download, from the template's own packages.
      for (const file of ["Dockerfile", ".dockerignore", "docker-compose.yml", "pnpm-workspace.yaml", "docker-compose.db.yml", "apps/web/drizzle.config.ts"]) {
        expect(fs.existsSync(path.join(project, file)), file).toBe(true);
      }
    });

    it("installs the URL dependencies, and the lockfile records each URL and a sha512", async () => {
      // Point the host of each dependency line at the local server; the rest of the URL is the release path.
      const manifestPath = path.join(web, "package.json");
      const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
      const local: Record<string, string> = {};
      for (const alias of Object.values(PACKAGES)) {
        local[alias] = server.url(manifest.dependencies[alias].slice(GITHUB.length));
        manifest.dependencies[alias] = local[alias];
      }
      fs.writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + "\n");

      const installed = await tryRunAsync("pnpm", ["install"], { cwd: project });
      expect(installed.status, installed.output).toBe(0);
      const lock = fs.readFileSync(path.join(project, "pnpm-lock.yaml"), "utf8");
      for (const [name, alias] of Object.entries(PACKAGES)) {
        const line = lock.split("\n").find((entry) => entry.includes(`tarball: ${local[alias]}`));
        expect(line, `pnpm-lock.yaml has no resolution for ${alias}`).toBeDefined();
        expect(line).toContain(`integrity: ${sha512Of(tarballs[name as keyof typeof PACKAGES])}`);
        expect(JSON.parse(fs.readFileSync(path.join(web, "node_modules", alias, "package.json"), "utf8")).name).toBe(`@software-factory/${name}`);
      }
    });

    it("is clean for `projects sync --check`, and sync changes nothing", () => {
      const check = projects("sync", "--check");
      expect(check.status, check.output).toBe(0);
      expect(check.output).toContain("All 6 payload files match their package versions.");
      const sync = projects("sync");
      expect(sync.status, sync.output).toBe(0);
      expect(sync.output).toContain("nothing changed");
    });

    it("is clean for `projects detect` against the manifest create-app records", () => {
      const detected = tryRun(PYTHON, [DETECT, project, JSON.stringify(ADOPTED)], { env: PYTHON_ENV });
      expect(detected.status, detected.output).toBe(0);
      const report = JSON.parse(detected.output);
      expect(report.connected).toBe(true);
      expect(report.adopted.map((entry: { feature: string }) => entry.feature).sort()).toEqual(Object.keys(ADOPTED).sort());
      expect(report.services.map((service: { feature: string; adopted: boolean }) => [service.feature, service.adopted]).sort()).toEqual([["auth", true], ["database", true]]);
      for (const key of ["stale", "behind", "unrecognized_libraries", "legacy_entries", "unknown_entries"]) expect(report[key], key).toEqual([]);
    });

    it("typechecks, passes its own tests and builds for production", () => {
      pnpm("typecheck");
      pnpm("test");
      pnpm("build");
      expect(fs.existsSync(path.join(web, ".next/standalone/apps/web/server.js"))).toBe(true);
    });

    it("generates the project's migration and applies the factory's migrations first, then the project's", async () => {
      containers.push(`sf-it-scaffold-${SUFFIX}`);
      database = await PostgresContainer.start({ name: `sf-it-scaffold-${SUFFIX}` });
      expect(database.query("show server_version_num").startsWith("16")).toBe(true);

      // The starter's own table, `items`, is the project's: generate writes it into apps/web/drizzle.
      pnpm("--filter", "./apps/web", "db:generate");
      const [folder, ...others] = fs.readdirSync(path.join(web, "drizzle"));
      expect(others).toEqual([]);
      const sql = fs.readFileSync(path.join(web, "drizzle", folder!, "migration.sql"), "utf8");
      expect(sql).toMatch(/CREATE TABLE "items"/);
      expect(sql).not.toMatch(/factory/);

      // The same command the compose `migrate` service runs, against the Local Environment database.
      const migrated = run("pnpm", ["--filter", "./apps/web", "db:migrate"], { cwd: project, env: { DATABASE_URL: database.url() } });
      expect(migrated).toContain("migrations applied");
      expect(run("pnpm", ["--filter", "./apps/web", "db:migrate"], { cwd: project, env: { DATABASE_URL: database.url() } })).toContain("migrations applied");

      expect(database.query("select count(*) from drizzle.__factory_db_migrations")).toBe("1");
      expect(database.query("select count(*) from drizzle.__factory_auth_migrations")).toBe("1");
      expect(database.query("select count(*) from information_schema.tables where table_schema = 'public' and table_name = 'items'")).toBe("1");
      expect(database.query("select string_agg(table_name, ',' order by table_name) from information_schema.tables where table_schema = 'factory'")).toBe("account,session,user,verification");
    });

    it("serves /api/health with the database ok and degraded without it, and closes sign-up until emails are set", async () => {
      const port = await freePort();
      const env = {
        DATABASE_URL: database!.url(),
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

        database!.stop();
        const degraded = await getHealth(port);
        expect(degraded.status).toBe(200);
        expect(degraded.body).toMatchObject({ status: "degraded", checks: { database: "unavailable" } });
      } finally {
        await running.stop();
      }
    });
  },
);
