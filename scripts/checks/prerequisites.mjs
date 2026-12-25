// Probes for the prerequisites that checks declare (registry.mjs). A probe reports what it found, never a value
// from the environment, and it never changes the repository or the machine.
import {spawnSync} from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import {PREREQUISITES} from "./registry.mjs";

const major = (version) => Number(String(version).trim().replace(/^v/, "").split(".")[0]);

function commandVersion(command, cwd, timeout) {
  const result = spawnSync(command, ["--version"], {cwd, encoding: "utf8", timeout});
  if (result.error || result.status !== 0) return null;
  return `${result.stdout}`.trim().split(/\s+/).pop();
}

function versionProbe(command, {minimum, exact, name = command, missing = `${command} is not on PATH`, timeout = 20_000}) {
  return (cwd) => {
    const version = commandVersion(command, cwd, timeout);
    if (!version) return {ok: false, detail: missing};
    const ok = exact !== undefined ? major(version) === exact : major(version) >= minimum;
    return {ok, detail: `${name} ${version}`};
  };
}

/**
 * @param {string} repoRoot
 * @returns {Record<string, (cwd: string) => {ok: boolean, detail: string}>}
 */
export function defaultProbes(repoRoot) {
  const venvPython = path.join(repoRoot, ".venv", "bin", "python");
  const exists = (...parts) => fs.existsSync(path.join(repoRoot, ...parts));
  const present = (...parts) => (_cwd) => ({ok: exists(...parts), detail: path.join(...parts)});
  return {
    node: () => ({ok: major(process.versions.node) >= 20, detail: `node ${process.versions.node}`}),
    pnpm: versionProbe("pnpm", {minimum: 10}),
    "pnpm-12": versionProbe(path.join(repoRoot, "scripts", "checks", "pnpm12", "pnpm"), {
      exact: 12,
      name: "pnpm 12 (scripts/checks/pnpm12/pnpm)",
      missing: "the pnpm 12 shim did not report a version; it needs npx, and its first run downloads pnpm 12",
      timeout: 180_000,
    }),
    "npm-11": versionProbe("npm", {exact: 11}),
    docker: () => {
      const result = spawnSync("docker", ["info", "--format", "{{.ServerVersion}}"], {encoding: "utf8", timeout: 15_000});
      return result.status === 0
        ? {ok: true, detail: `Docker ${result.stdout.trim()}`}
        : {ok: false, detail: "no reachable Docker daemon"};
    },
    "python-venv": () => {
      if (!fs.existsSync(venvPython)) return {ok: false, detail: ".venv/bin/python is missing"};
      const result = spawnSync(venvPython, ["-c", "import pytest, xdist"], {encoding: "utf8", timeout: 30_000});
      return result.status === 0
        ? {ok: true, detail: ".venv with pytest and xdist"}
        : {ok: false, detail: ".venv exists but pytest or pytest-xdist does not import"};
    },
    zensical: () => {
      const ok = fs.existsSync(path.join(repoRoot, ".venv", "bin", "zensical"));
      return {ok, detail: ok ? ".venv/bin/zensical" : ".venv/bin/zensical is missing"};
    },
    "dashboard-dependencies": present("dashboard", "apps", "web", "node_modules", "next", "package.json"),
    "dashboard-deployer-dependencies": present("dashboard-deployer", "node_modules", "next", "package.json"),
    "resource-plane-dependencies": present("resource-plane", "apps", "web", "node_modules", "next", "package.json"),
    "secrets-dashboard-dependencies": present("secrets-stack", "dashboard", "node_modules", "next", "package.json"),
  };
}

/**
 * Probes each named prerequisite once and returns a memoized lookup.
 * @param {Record<string, (cwd: string) => {ok: boolean, detail: string}>} probes
 */
export function prerequisiteCache(probes = {}) {
  const results = new Map();
  return {
    check(key, cwd) {
      if (!(key in PREREQUISITES)) throw new Error(`Unknown prerequisite ${key}`);
      const cacheKey = `${key}\0${cwd}`;
      if (!results.has(cacheKey)) {
        const probe = probes[key];
        results.set(cacheKey, probe ? probe(cwd) : {ok: false, detail: "no probe"});
      }
      return results.get(cacheKey);
    },
  };
}

/**
 * Returns the unmet prerequisites of one check: [{key, description, detail}].
 * @param {{requires: string[], probeDir?: string}} check
 */
export function unmetPrerequisites(check, cache, defaultDir) {
  const dir = check.probeDir ?? defaultDir;
  return check.requires
    .map((key) => ({key, description: PREREQUISITES[key], ...cache.check(key, dir)}))
    .filter((item) => !item.ok);
}
