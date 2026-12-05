// A project depends on a package by the URL of its release tarball (ADR 0141):
//   "@repo/web": "https://github.com/<repository>/releases/download/<tag>/<asset>"
// This test packs the packages, serves them from a local HTTP server at the
// URLs that `features.json` (`distribution`) computes, installs them as URL
// dependencies under `@repo/*` with npm 11 and pnpm 12, and checks that the
// lockfile is the integrity guard: it records the URL and a sha512, a clean
// reinstall from it works with a fresh cache, and the same URL serving other
// bytes fails. The server answers with a 302 to an extension-less location on
// another host name, as GitHub release downloads do.
//
// Needs network access (npm registry), not Docker. The managers are the ones on
// PATH and must be npm 11 and pnpm 12; older ones do not record both the URL
// and the hash (ADR 0141, decision 4).
import { createHash } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { APP_TEMPLATE, PACKAGES, packPackage, removeDir, run, tryRunAsync } from "./helpers.js";
import { TarballServer } from "./tarball-server.js";

const PACKAGE_NAMES = ["web", "db"] as const;
type Name = (typeof PACKAGE_NAMES)[number];

const { distribution } = JSON.parse(fs.readFileSync(path.join(APP_TEMPLATE, "features.json"), "utf8"));
const fill = (template: string, name: string, version: string) =>
  template.replaceAll("{name}", name).replaceAll("{version}", version);

interface Manager {
  name: string;
  major: number;
  lockfile: string;
  /** The error code the manager reports when a download does not match the lockfile. */
  integrityError: string;
  /** The install that writes the lockfile. Async: the tarballs come from a server in this process. */
  install(cwd: string, cache: string): Promise<{ status: number; output: string }>;
  /** The reinstall that must follow the lockfile exactly. */
  reinstall(cwd: string, cache: string): Promise<{ status: number; output: string }>;
  /** Asserts the lockfile records the URL and the sha512 of `tarball` for `alias`. */
  assertLocked(lock: string, alias: string, url: string, sha512: string): void;
}

const managers: Manager[] = [
  {
    name: "npm",
    major: 11,
    lockfile: "package-lock.json",
    integrityError: "EINTEGRITY",
    install: (cwd, cache) => tryRunAsync("npm", ["install", "--no-audit", "--no-fund", "--cache", cache], { cwd }),
    reinstall: (cwd, cache) => tryRunAsync("npm", ["ci", "--no-audit", "--no-fund", "--fetch-retries=0", "--cache", cache], { cwd }),
    assertLocked: (lock, alias, url, sha512) => {
      const entry = JSON.parse(lock).packages[`node_modules/@repo/${alias}`];
      expect(entry.resolved).toBe(url);
      expect(entry.integrity).toBe(sha512);
    },
  },
  {
    name: "pnpm",
    major: 12,
    lockfile: "pnpm-lock.yaml",
    integrityError: "ERR_PNPM_TARBALL_INTEGRITY",
    install: (cwd, cache) => tryRunAsync("pnpm", ["install", "--store-dir", cache], { cwd }),
    // No retries (here and for npm): a changed tarball fails the same way each time, and retrying only slows the test.
    reinstall: (cwd, cache) =>
      tryRunAsync("pnpm", ["install", "--frozen-lockfile", "--store-dir", cache], { cwd, env: { PNPM_CONFIG_FETCH_RETRIES: "0" } }),
    assertLocked: (lock, _alias, url, sha512) => {
      // The resolution of a URL dependency: `resolution: {integrity: sha512-..., tarball: <url>}`.
      const line = lock.split("\n").find((entry) => entry.includes(`tarball: ${url}`));
      expect(line, `pnpm-lock.yaml has no resolution for ${url}`).toBeDefined();
      expect(line).toContain(`integrity: ${sha512}`);
    },
  },
];

function sha512Of(file: string): string {
  return `sha512-${createHash("sha512").update(fs.readFileSync(file)).digest("base64")}`;
}

function majorOf(command: string): number {
  return Number(run(command, ["--version"]).trim().split(".")[0]);
}

describe("factory packages as URL dependencies of a project", () => {
  let work: string;
  let server: TarballServer;
  const tarballs = {} as Record<Name, string>;
  const urls = {} as Record<Name, string>;

  beforeAll(async () => {
    work = fs.mkdtempSync(path.join(os.tmpdir(), "sf-url-install-"));
    const packDir = path.join(work, "packs");
    server = await TarballServer.start();
    for (const name of PACKAGE_NAMES) {
      const { version } = JSON.parse(fs.readFileSync(path.join(PACKAGES, name, "package.json"), "utf8"));
      tarballs[name] = packPackage(name, packDir);
      // The URL of a release asset: <repository>/releases/download/<tag>/<asset>, with a tag that has slashes.
      const route = `${fill(distribution.tagTemplate, name, version)}/${fill(distribution.assetTemplate, name, version)}`;
      server.serve(route, fs.readFileSync(tarballs[name]));
      urls[name] = server.url(route);
    }
  });

  afterAll(async () => {
    await server?.stop();
    removeDir(work);
  });

  /** A project that depends on the tarballs by URL, in its own directory. */
  function project(dir: string): string {
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(
      path.join(dir, "package.json"),
      JSON.stringify(
        {
          name: "my-app",
          version: "0.1.0",
          private: true,
          type: "module",
          dependencies: {
            "@repo/web": urls.web,
            "@repo/db": urls.db,
            "drizzle-orm": "1.0.0-rc.4",
          },
        },
        null,
        2,
      ),
    );
    return dir;
  }

  /** An empty directory holding only the manifest and the lockfile of `source`. */
  function cleanCopy(source: string, dir: string, lockfile: string): string {
    fs.mkdirSync(dir, { recursive: true });
    for (const file of ["package.json", lockfile]) fs.copyFileSync(path.join(source, file), path.join(dir, file));
    return dir;
  }

  function importsFromTarball(cwd: string): string {
    return run(
      "node",
      ["--input-type=module", "-e", 'import { createHealthHandler } from "@repo/web"; import { createDb } from "@repo/db"; console.log(typeof createHealthHandler, typeof createDb);'],
      { cwd },
    ).trim();
  }

  it("computes the URL of every packed tarball from features.json", () => {
    expect(distribution.type).toBe("github-release");
    expect(urls.web).toMatch(/\/app-template\/web\/v1\.1\.1\/web-1\.1\.1\.tgz$/);
    expect(urls.db).toMatch(/\/app-template\/db\/v1\.2\.0\/db-1\.2\.0\.tgz$/);
  });

  describe.each(managers)("$name", (manager) => {
    let first: string;
    let lock: string;

    it(`is ${manager.name} ${manager.major}`, () => {
      expect(majorOf(manager.name), `${manager.name} ${manager.major} must be on PATH`).toBe(manager.major);
    });

    it("installs the URLs under @repo/* and records the URL and a sha512 in the lockfile", async () => {
      first = project(path.join(work, `${manager.name}-first`));
      const installed = await manager.install(first, path.join(work, `${manager.name}-cache-first`));
      expect(installed.status, installed.output).toBe(0);
      expect(importsFromTarball(first)).toBe("function function");

      lock = fs.readFileSync(path.join(first, manager.lockfile), "utf8");
      for (const name of PACKAGE_NAMES) {
        manager.assertLocked(lock, name, urls[name], sha512Of(tarballs[name]));
      }
    });

    it("reinstalls from the lockfile in a clean directory with a fresh cache", async () => {
      const clean = cleanCopy(first, path.join(work, `${manager.name}-clean`), manager.lockfile);
      server.requests.length = 0;
      const result = await manager.reinstall(clean, path.join(work, `${manager.name}-cache-clean`));
      expect(result.status, result.output).toBe(0);
      expect(importsFromTarball(clean)).toBe("function function");
      // The fresh cache really downloaded both files from their URLs.
      expect(server.requests.filter((request) => request.startsWith("/download/"))).toHaveLength(PACKAGE_NAMES.length);
      // The reinstall changed nothing in the lockfile.
      expect(fs.readFileSync(path.join(clean, manager.lockfile), "utf8")).toBe(lock);
    });

    it("refuses the same URL serving different bytes", async () => {
      const route = new URL(urls.web).pathname.slice(1);
      const original = fs.readFileSync(tarballs.web);
      const changed = path.join(work, `${manager.name}-changed`);
      fs.mkdirSync(changed, { recursive: true });
      run("tar", ["-xzf", tarballs.web, "-C", changed]);
      fs.appendFileSync(path.join(changed, "package/dist/index.js"), "\n// changed after the lockfile was written\n");
      run("tar", ["-czf", path.join(changed, "changed.tgz"), "-C", changed, "package"]);
      server.serve(route, fs.readFileSync(path.join(changed, "changed.tgz")));
      try {
        const clean = cleanCopy(first, path.join(work, `${manager.name}-tampered`), manager.lockfile);
        const result = await manager.reinstall(clean, path.join(work, `${manager.name}-cache-tampered`));
        expect(result.status, result.output).not.toBe(0);
        expect(result.output).toContain(manager.integrityError);
        expect(fs.existsSync(path.join(clean, "node_modules/@repo/web"))).toBe(false);
      } finally {
        server.serve(route, original);
      }
    });
  });
});
