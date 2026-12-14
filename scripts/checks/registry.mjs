// Declared developer checks: the one list that focused and complete runs read (ADR 0187).
// Each check names its subsystem, the prerequisites it needs, and the commands it runs. The commands are the existing
// tools (pytest, node --test, pnpm scripts, zensical, the App Template package scripts); this file only declares them.
// `coveredBy` marks a check whose tests another check already executes, so a complete run does not repeat them.
import fs from "node:fs";
import path from "node:path";

export const SUBSYSTEMS = Object.freeze({
  sandboxes: "Sandbox Python suite, Modal sandbox engine and Factory Backend",
  scripts: "Node tests of the Local Factory dev runner and this check runner",
  docs: "Documentation site (Zensical, strict build)",
  dashboard: "Factory Dashboard (Next.js) tests, types and production build",
  "dashboard-deployer": "Deployment Dashboard tests, types and production build",
  "resource-plane": "Resource Plane console tests",
  "app-template": "App Template packages and integration suite (Docker and pnpm 12 required)",
});

/** What a check needs before it can run. Each key is probed once per run by prerequisites.mjs. */
export const PREREQUISITES = Object.freeze({
  node: "Node.js 20 or newer",
  pnpm: "pnpm 10 or newer on PATH (the repository's packageManager is pnpm 10.31.0)",
  "pnpm-12": "pnpm 12.25.1 through scripts/checks/pnpm12/pnpm, which needs npx (the first run downloads pnpm 12 from the npm registry)",
  "npm-11": "npm 11 on PATH (the App Template URL-install test)",
  docker: "a reachable Docker daemon (`docker info` succeeds)",
  "python-venv": "the repository `.venv` with pytest and pytest-xdist (see readme.md, Verification and documentation)",
  zensical: "the documentation builder in `.venv` (`pip install -e '.[docs]'` in `.venv`)",
  "dashboard-dependencies": "Factory Dashboard dependencies (`pnpm install` at the repository root)",
  "dashboard-deployer-dependencies": "Deployment Dashboard dependencies (`pnpm install` at the repository root)",
  "resource-plane-dependencies": "Resource Plane dependencies (`pnpm install` at the repository root)",
});

/**
 * Test files that the frozen Clean-Room Run (ADR 0144 amendment) keeps out of the sandbox suite. Each file stays in the
 * repository, and the check output names it. It is not skipped, because a skip makes the check incomplete (ADR 0187 decision 3).
 */
export const FROZEN_TESTS = Object.freeze([
  {path: "sandboxes/tests/test_projects/test_clean_room_docker.py", reason: "frozen by the ADR 0144 amendment; not run while the Clean-Room Run is frozen"},
]);

/** Expands `dir/*suffix` patterns (one `*` in the final segment) to sorted repository-relative paths. */
export function expandPattern(repoRoot, pattern) {
  const directory = path.dirname(pattern);
  const star = path.basename(pattern).indexOf("*");
  if (star < 0) return [pattern];
  const prefix = path.basename(pattern).slice(0, star);
  const suffix = path.basename(pattern).slice(star + 1);
  const absolute = path.join(repoRoot, directory);
  if (!fs.existsSync(absolute)) return [];
  return fs
    .readdirSync(absolute)
    .filter((name) => name.startsWith(prefix) && name.endsWith(suffix) && name.length >= prefix.length + suffix.length)
    .sort()
    .map((name) => path.posix.join(directory, name));
}

/** The subdirectories of scripts/ (repository-relative, sorted). */
export function scriptDirectories(repoRoot) {
  const root = path.join(repoRoot, "scripts");
  if (!fs.existsSync(root)) return [];
  return fs
    .readdirSync(root, {withFileTypes: true})
    .filter((entry) => entry.isDirectory())
    .map((entry) => path.posix.join("scripts", entry.name))
    .sort();
}

/**
 * The developer checks of this repository. Paths are absolute so each step runs from a stated directory.
 * @param {string} repoRoot
 */
export function developerChecks(repoRoot) {
  const venvBin = path.join(repoRoot, ".venv", "bin");
  const python = path.join(venvBin, "python");
  const zensical = path.join(venvBin, "zensical");
  const at = (...parts) => path.join(repoRoot, ...parts);
  // Docker steps pull through an empty Docker configuration, so the operator's Docker Hub login cannot change a result
  // (ADR 0187 decision 5). The runner creates that configuration with no credentials.
  const anonymousDocker = {DOCKER_CONFIG: at(".cache", "checks", "docker-anonymous")};
  // Every scripts/<directory>/*.test.mjs, the same set the sandbox pytest run covers (sandboxes/tests/test_dev_runner.py).
  const nodeTestFiles = scriptDirectories(repoRoot).flatMap((directory) => expandPattern(repoRoot, `${directory}/*.test.mjs`));
  const appTemplatePackages = ["web", "db", "auth", "styling", "storage"];
  // App Template steps need the factory CLI (`modal-sandbox`) that the .venv provides, and fail rather than skip without Docker.
  // Their `pnpm` is the pnpm 12 shim (scripts/checks/pnpm12), first on PATH for these steps only: the sandbox suite's
  // lockfile test runs whichever pnpm is on the operator's PATH, and pnpm 12 would fail it.
  const pnpm12Bin = at("scripts", "checks", "pnpm12");
  const appTemplateEnv = {
    PATH: [pnpm12Bin, venvBin, process.env.PATH ?? ""].join(path.delimiter),
    REQUIRE_DOCKER_INTEGRATION: "1",
    ...anonymousDocker,
  };

  return [
    {
      id: "sandboxes:pytest",
      subsystem: "sandboxes",
      label: "Sandbox Python suite (also runs the dev runner's Node tests and the documentation contracts)",
      requires: ["python-venv"],
      // The suite pins the factory's default timezone, so an operator's TZ or DEFAULT_TIMEZONE is removed for this step.
      // The frozen Clean-Room test file is left out by name and named in the output; a skip would make the check incomplete.
      steps: [{
        cwd: repoRoot,
        argv: [python, "-m", "pytest", "-q", "-rs", ...FROZEN_TESTS.map((item) => `--ignore=${item.path}`)],
        env: {TZ: null, DEFAULT_TIMEZONE: null, ...anonymousDocker},
      }],
      excluded: FROZEN_TESTS,
      reportsSkips: true,
    },
    {
      id: "scripts:node-tests",
      subsystem: "scripts",
      label: "Node tests of the dev runner and this check runner",
      requires: ["node"],
      steps: [{cwd: repoRoot, argv: ["node", "--test", ...nodeTestFiles]}],
      coveredBy: "sandboxes:pytest",
    },
    {
      id: "docs:build",
      subsystem: "docs",
      label: "Documentation build in strict mode",
      requires: ["zensical"],
      steps: [{cwd: repoRoot, argv: [zensical, "build", "--strict"]}],
    },
    {
      id: "dashboard:test",
      subsystem: "dashboard",
      label: "Factory Dashboard tests",
      requires: ["pnpm", "dashboard-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard", "test"]}],
    },
    {
      id: "dashboard:typecheck",
      subsystem: "dashboard",
      label: "Factory Dashboard typecheck",
      requires: ["pnpm", "dashboard-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard", "typecheck"]}],
    },
    {
      id: "dashboard:build",
      subsystem: "dashboard",
      label: "Factory Dashboard production build",
      requires: ["pnpm", "dashboard-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard", "build"]}],
    },
    {
      id: "dashboard-deployer:test",
      subsystem: "dashboard-deployer",
      label: "Deployment Dashboard tests",
      requires: ["pnpm", "dashboard-deployer-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard-deployer", "test"]}],
    },
    {
      id: "dashboard-deployer:typecheck",
      subsystem: "dashboard-deployer",
      label: "Deployment Dashboard typecheck",
      requires: ["pnpm", "dashboard-deployer-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard-deployer", "typecheck"]}],
    },
    {
      id: "dashboard-deployer:build",
      subsystem: "dashboard-deployer",
      label: "Deployment Dashboard production build",
      requires: ["pnpm", "dashboard-deployer-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard-deployer", "build"]}],
    },
    {
      id: "resource-plane:test",
      subsystem: "resource-plane",
      label: "Resource Plane tests",
      requires: ["pnpm", "resource-plane-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "resource-plane", "test"]}],
    },
    {
      id: "app-template:packages",
      subsystem: "app-template",
      label: `App Template packages (${appTemplatePackages.join(", ")}): install, typecheck, test`,
      requires: ["pnpm-12", "docker"],
      steps: appTemplatePackages.flatMap((name) => {
        const cwd = at("app-template", "packages", name);
        return [
          {cwd, argv: ["pnpm", "install", "--frozen-lockfile"], env: appTemplateEnv},
          {cwd, argv: ["pnpm", "run", "typecheck"], env: appTemplateEnv},
          {cwd, argv: ["pnpm", "test"], env: appTemplateEnv},
        ];
      }),
      probeDir: at("app-template", "packages", "web"),
    },
    {
      id: "app-template:integration",
      subsystem: "app-template",
      label: "App Template integration suite (packs, installs, builds, migrates and health-checks an app)",
      requires: ["pnpm-12", "npm-11", "docker", "python-venv"],
      steps: [
        {cwd: at("app-template", "integration"), argv: ["pnpm", "install", "--frozen-lockfile"], env: appTemplateEnv},
        {cwd: at("app-template", "integration"), argv: ["pnpm", "run", "typecheck"], env: appTemplateEnv},
        {cwd: at("app-template", "integration"), argv: ["pnpm", "test"], env: appTemplateEnv},
      ],
      probeDir: at("app-template", "integration"),
    },
  ];
}

/** Checks in a subsystem, in declaration order. */
export function checksFor(checks, subsystem) {
  return checks.filter((check) => check.subsystem === subsystem);
}
