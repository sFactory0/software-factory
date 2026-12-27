// Declared developer checks: the one list that every run reads (ADR 0187, amended for tiers and sections).
// Each check names its subsystem, its tier, the prerequisites it needs and the commands it runs. The commands are the
// existing tools (pytest, `node --test`, pnpm scripts, zensical, the App Template package scripts); this file only declares them.
//   tier `regular`   inexpensive logic, contract checks and typechecks
//   tier `ondemand`  Docker services, builds, fresh installs and native journeys
// A check with `unitTests` can be narrowed to the test files the change reaches; any other check declares `paths` and
// runs whole when one of them changes (selection.mjs). `coveredBy` marks a check whose tests another check executes;
// `coverageTests` names the test files that make that coverage real. `group` names a shared resource: checks in one group
// never run at the same time.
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
  "secrets-stack": "Core Secrets Stack: Secrets Store API tests, and the Secrets Dashboard tests, types and production build",
});

/**
 * Root policy documents rendered by the docs site (through docs/reference/ symlinks). Each belongs to the `docs`
 * subsystem: editing one selects `docs:build` in full plus any tests that read it, instead of widening every check
 * (ADR 0187 amendment 2026-12-19).
 */
export const SHARED_ROOT_DOCS = Object.freeze(["testing.md", "CONTRIBUTING.md", "GLOSSARY.md", "SECURITY.md"]);

/** The directories each subsystem owns. A changed file under one of them, which no narrower check claims, selects that subsystem's on-demand checks. */
export const SUBSYSTEM_ROOTS = Object.freeze({
  sandboxes: ["sandboxes/"],
  scripts: ["scripts/"],
  docs: ["docs/", ".agents/", "system-map/", ...SHARED_ROOT_DOCS],
  dashboard: ["dashboard/"],
  "dashboard-deployer": ["dashboard-deployer/"],
  "resource-plane": ["resource-plane/"],
  "app-template": ["app-template/"],
  "secrets-stack": ["secrets-stack/"],
});

/** Changes that can alter every check. A change to one of them selects every on-demand check (the complete check is the wider net). */
export const SHARED_PATHS = Object.freeze([
  "package.json",
  "pnpm-lock.yaml",
  "pnpm-workspace.yaml",
  "pyproject.toml",
  "scripts/check.mjs",
  "scripts/checks/",
]);

/** Pytest markers of the on-demand Python sections. pyproject.toml declares them; the regular run leaves them out. */
export const ONDEMAND_MARKERS = Object.freeze(["native_t3", "slow_sandbox"]);

/**
 * Repository reads that no path literal shows (DECLARED_READS, ADR 0187 amendment "Affected checks"). Patterns are exact
 * paths, directory prefixes ending in `/`, `.` for the whole repository, or `*` / `**` globs. Selection uses them to
 * reach the listed test from any matching changed file.
 */
export const DECLARED_READS = Object.freeze([
  {test: "sandboxes/tests/test_standards.py", reads: ["**/*.py", "**/AGENTS.md"]},
  {test: "sandboxes/tests/test_system_map.py", reads: ["."]},
  {
    test: "sandboxes/tests/test_compose_files.py",
    reads: ["**/docker-compose*.yml", "**/docker-compose*.yaml", "**/compose.yml", "**/compose.yaml"],
  },
  {
    test: "sandboxes/tests/test_pnpm_lockfiles.py",
    reads: ["**/package.json", "**/pnpm-lock.yaml", "pnpm-workspace.yaml", ".github/workflows/*.yml"],
  },
  {
    test: "sandboxes/tests/test_github_workflows.py",
    reads: [".github/workflows/*.yml", ".github/workflows/*.yaml"],
  },
]);

/**
 * Exact repository files that the environment image and sandbox startup use. They are explicit dependencies below
 * because no import or literal shows the tests reading them (ADR 0187 amendment 2026-12-19).
 */
const ENVIRONMENT_IMAGE_PATHS = Object.freeze([
  "sandboxes/scripts/setup.sh",
  "sandboxes/shared/startup.sh",
  "sandboxes/shared/startup.d/credentials/10-sops.sh",
  "sandboxes/shared/startup.d/daemons/10-cloudflare-tunnel.sh",
  "sandboxes/shared/startup.d/daemons/20-docker.sh",
  "sandboxes/shared/startup.d/services/10-xfce-desktop.sh",
  "sandboxes/shared/startup.d/services/20-t3-server.sh",
  "sandboxes/shared/startup.d/tooling/10-t3-profile.sh",
  "sandboxes/shared/startup.d/tooling/20-react-native.sh",
  "sandboxes/shared/startup.d/tooling/30-modal.sh",
  "sandboxes/shared/startup.d/tooling/40-browser.sh",
  "sandboxes/shared/startup.d/tooling/50-t3-inspector.sh",
  "sandboxes/shared/startup.d/tooling/60-cloudflare-inspector.sh",
  "sandboxes/shared/startup.d/tooling/70-xfce-inspector.sh",
  "sandboxes/shared/image/manifest.yaml",
  "sandboxes/shared/openshell-startup.sh",
  "sandboxes/shared/openshell-policy.yaml",
]);

/** Genuine environment-image and sandbox-startup tests. Unrelated shared.image consumers are not declared. */
const ENVIRONMENT_IMAGE_TESTS = Object.freeze([
  "sandboxes/tests/test_antigravity/test_client_constants.py",
  "sandboxes/tests/test_antigravity_version_agreement.py",
  "sandboxes/tests/test_default_timezone_pins.py",
  "sandboxes/tests/test_docker/test_registry.py",
  "sandboxes/tests/test_downloads.py",
  "sandboxes/tests/test_ghcr_images.py",
  "sandboxes/tests/test_openshell/test_image.py",
  "sandboxes/tests/test_openshell/test_launch_script.py",
  "sandboxes/tests/test_openshell/test_policy.py",
  "sandboxes/tests/test_sandbox/test_claude_runtime.py",
  "sandboxes/tests/test_sandbox/test_cli_args.py",
  "sandboxes/tests/test_sandbox/test_codex_runtime.py",
  "sandboxes/tests/test_sandbox/test_config_and_staging.py",
  "sandboxes/tests/test_sandbox/test_image_golden.py",
  "sandboxes/tests/test_sandbox/test_image_layers_pin.py",
  "sandboxes/tests/test_sandbox/test_image_layers_registry.py",
  "sandboxes/tests/test_sandbox/test_image_manifest.py",
  "sandboxes/tests/test_sandbox/test_image_run_commands_golden.py",
  "sandboxes/tests/test_sandbox/test_image_tools.py",
  "sandboxes/tests/test_sandbox/test_launch_options_registry.py",
  "sandboxes/tests/test_sandbox/test_modal_image_precondition.py",
  "sandboxes/tests/test_sandbox/test_sandbox_context.py",
  "sandboxes/tests/test_sandbox/test_snapshot_tool_refresh.py",
  "sandboxes/tests/test_sandbox/test_snapshots_startup.py",
  "sandboxes/tests/test_sandbox/test_startup_dependencies.py",
  "sandboxes/tests/test_sandbox/test_startup_dispatch.py",
  "sandboxes/tests/test_sandbox/test_startup_git_identity.py",
  "sandboxes/tests/test_sandbox/test_startup_in_image.py",
  "sandboxes/tests/test_sandbox/test_startup_readiness.py",
  "sandboxes/tests/test_sandbox/test_startup_split_proof.py",
  "sandboxes/tests/test_sandbox/test_startup_stages.py",
  "sandboxes/tests/test_sandbox/test_startup_usage_access.py",
  "sandboxes/tests/test_sandbox/test_t3_image.py",
  "sandboxes/tests/test_sandbox/test_t3_launch_ssh.py",
  "sandboxes/tests/test_sandbox/test_t3_pair.py",
  "sandboxes/tests/test_sandbox/test_t3_startup.py",
  "sandboxes/tests/test_sandbox/test_t3_usage_layout.py",
  "sandboxes/tests/test_sandbox/test_tooling_precedence.py",
  "sandboxes/tests/test_sandbox/test_usage_access_writers.py",
  "sandboxes/tests/test_sandbox/test_xfce.py",
  "sandboxes/tests/test_staging_env/test_delivery_exclusion.py",
  "sandboxes/tests/test_app_scaffolder/test_cli_workspace.py",
  "sandboxes/tests/test_t3_version_agreement.py",
]);

/**
 * Explicit exact-file dependencies that no import or path literal shows (ADR 0187 amendment 2026-12-19). Each entry
 * names a test and the exact existing repository files it depends on; no directories or globs. The graph treats them
 * as specific scanned dependencies, so they prevent widening, unlike DECLARED_READS repository sweeps.
 */
export const EXPLICIT_DEPENDENCIES = Object.freeze(
  ENVIRONMENT_IMAGE_TESTS.map((test) => Object.freeze({test, paths: ENVIRONMENT_IMAGE_PATHS})),
);

/** What a check needs before it can run. Each key is probed once per run by prerequisites.mjs. */
export const PREREQUISITES = Object.freeze({
  node: "Node.js 20 or newer",
  pnpm: "pnpm 10 or newer on PATH (the repository's packageManager is pnpm 10.31.0)",
  "pnpm-12": "pnpm 12.25.1 through scripts/checks/pnpm12/pnpm, which needs npx (the first run downloads pnpm 12 from the npm registry)",
  "npm-11": "npm 11 on PATH (the App Template URL-install test)",
  docker: "a reachable Docker daemon (`docker info` succeeds)",
  "python-venv":
    "the repository `.venv` with pytest and pytest-xdist (Development Sandbox worktree: `repo-bootstrap --include python`; contributor host: `python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt`)",
  zensical:
    "the documentation builder in `.venv` (Development Sandbox worktree: `repo-bootstrap --include python`; contributor host: `.venv/bin/python -m pip install -e '.[docs]'` after `python3 -m venv .venv` if `.venv` is missing; in a uv-created `.venv` that has no pip, `uv pip install --python .venv/bin/python -r requirements.txt`)",
  "dashboard-dependencies": "Factory Dashboard dependencies (`pnpm install` at the repository root)",
  "dashboard-deployer-dependencies": "Deployment Dashboard dependencies (`pnpm install` at the repository root)",
  "resource-plane-dependencies": "Resource Plane dependencies (`pnpm install` at the repository root)",
  "secrets-dashboard-dependencies": "Secrets Dashboard dependencies (`pnpm install` at the repository root)",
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

/** The App Template checks also depend on the factory CLI that packages the template and the Python code that scaffolds projects. */
const appTemplatePaths = Object.freeze([
  "app-template/",
  "sandboxes/sandbox/app_scaffolder/",
  "sandboxes/sandbox/projects/",
  "sandboxes/sandbox/template_node.py",
  "sandboxes/tests/test_app_template",
  "sandboxes/tests/test_app_scaffolder/",
]);

/** Paths whose changes select the slow on-demand sandbox section (ADR 0187 amendment 2026-12-19). */
const slowSandboxPaths = Object.freeze([
  "sandboxes/sandbox/_outcomes.py",
  "sandboxes/sandbox/agent_config/",
  "sandboxes/sandbox/agent_feedback/",
  "sandboxes/sandbox/age_passphrase.py",
  "sandboxes/sandbox/antigravity/",
  "sandboxes/sandbox/app_deploy/",
  "sandboxes/sandbox/app_scaffolder/",
  "sandboxes/sandbox/apps/",
  "sandboxes/sandbox/caddy_deploy.py",
  "sandboxes/sandbox/caddy_store/",
  "sandboxes/sandbox/caddy_wildcard/",
  "sandboxes/sandbox/claude_login/",
  "sandboxes/sandbox/codex_login/",
  "sandboxes/sandbox/dashboard_deploy.py",
  "sandboxes/sandbox/dashboard_self_deploy.py",
  "sandboxes/sandbox/deployment_host/",
  "sandboxes/sandbox/deployments/",
  "sandboxes/sandbox/device_signins/",
  "sandboxes/sandbox/docker/",
  "sandboxes/sandbox/drive_backup/",
  "sandboxes/sandbox/factory_db.py",
  "sandboxes/sandbox/host_config/",
  "sandboxes/sandbox/host_ingress/",
  "sandboxes/sandbox/host_key/",
  "sandboxes/sandbox/host_ssh.py",
  "sandboxes/sandbox/infra_deploy.py",
  "sandboxes/sandbox/issues/",
  "sandboxes/sandbox/launch_options/",
  "sandboxes/sandbox/launcher.py",
  "sandboxes/sandbox/openshell/",
  "sandboxes/sandbox/projects/",
  "sandboxes/sandbox/quotas/",
  "sandboxes/sandbox/release_channel/",
  "sandboxes/sandbox/sandbox_credentials/",
  "sandboxes/sandbox/settings_transfer/",
  "sandboxes/sandbox/snapshots.py",
  "sandboxes/sandbox/state_cli.py",
  "sandboxes/sandbox/t3.py",
  "sandboxes/sandbox/t3_usage/",
  "sandboxes/sandbox/trusted_devices/",
  "sandboxes/sandbox/web.py",
  "sandboxes/sandbox/web_app.py",
  "sandboxes/sandbox/workstation/",
  "sandboxes/sandbox/writing_model/",
  "sandboxes/shared/sandbox_context.py",
  "sandboxes/scripts/local_dev_login.py",
  "sandboxes/tests/test_drive_backup/",
  "sandboxes/tests/test_state_backup.py",
  "sandboxes/tests/test_app_ownership/",
  "sandboxes/tests/test_host_ingress/",
  "sandboxes/tests/test_agent_feedback_validation.py",
  "sandboxes/tests/test_agent_feedback_credentials.py",
  "sandboxes/tests/test_agent_feedback_submission.py",
  "sandboxes/tests/test_t3_usage/test_store_and_routes.py",
  "sandboxes/tests/test_apps/test_coordination.py",
  "sandboxes/tests/test_sandbox/test_outcomes.py",
  "sandboxes/tests/test_workstation/",
  "sandboxes/tests/test_deployment_stack_plans.py",
  "sandboxes/tests/test_local_dev_login.py",
  "sandboxes/tests/test_settings_transfer/test_st_import.py",
  "sandboxes/tests/test_quotas/",
]);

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
  // The sandbox suite pins the factory's default timezone, so an operator's TZ or DEFAULT_TIMEZONE is removed for its steps.
  // The frozen Clean-Room test file is left out by name and named in the output; a skip would make the check incomplete.
  const sandboxEnv = {TZ: null, DEFAULT_TIMEZONE: null, ...anonymousDocker};
  const sandboxIgnores = FROZEN_TESTS.map((item) => `--ignore=${item.path}`);
  // Three sandbox tests read the App Template release tags and skip without them, and a skip makes the check incomplete.
  // A fresh Development Sandbox clone is shallow and has none, so the check fetches them first (ADR 0187, amended 2026-12-18).
  const releaseTags = {cwd: repoRoot, argv: [process.execPath, at("scripts", "checks", "app-template-tags.mjs"), repoRoot]};
  const pytestStep = (markerExpression, extraArgv = []) => ({
    cwd: repoRoot,
    argv: [python, "-m", "pytest", "-q", "-rs", "-m", markerExpression, ...extraArgv, ...sandboxIgnores],
    env: sandboxEnv,
  });
  // The regular sandbox run is every test that no on-demand section marks, so the sections and the regular run partition the suite.
  const regularExpression = `not (${ONDEMAND_MARKERS.join(" or ")})`;
  // The sandbox suite reads the App Template packages' build output (its environment fingerprint walks each `dist`), and the
  // App Template checks rebuild that output. They therefore never run together: every sandbox check holds this group too.
  const sandboxGroup = ["sandboxes", "app-template"];
  const section = (id, marker, label, requires, paths, group = sandboxGroup, extraPytestArgv = []) => ({
    id: `sandboxes:${id}`,
    subsystem: "sandboxes",
    tier: "ondemand",
    group,
    label,
    requires,
    steps: [pytestStep(marker, extraPytestArgv)],
    excluded: FROZEN_TESTS,
    reportsSkips: true,
    paths,
    unitTests: {kind: "pytest", marker},
  });

  return [
    {
      id: "sandboxes:pytest",
      subsystem: "sandboxes",
      tier: "regular",
      label: "Sandbox Python suite, regular tier (also runs the dev runner's Node tests and the documentation contracts)",
      requires: ["python-venv"],
      group: sandboxGroup,
      prepare: [releaseTags],
      steps: [pytestStep(regularExpression)],
      excluded: FROZEN_TESTS,
      reportsSkips: true,
      unitTests: {kind: "pytest", marker: null},
    },
    // Real T3 servers from every native fixture contend for limited CPU and memory under xdist workers; run serially.
    section(
      "native-t3",
      "native_t3",
      "Native T3 Code journeys: the real T3 binary and its Node protocol suites",
      ["python-venv"],
      [
        "sandboxes/sandbox/t3",
        "sandboxes/sandbox/_t3_snapshot.py",
        "sandboxes/tests/test_t3",
        "sandboxes/tests/test_sandbox/test_t3",
        "sandboxes/tests/test_apps/test_settling_native_t3.py",
        "sandboxes/tests/test_device_signins_native.py",
      ],
      sandboxGroup,
      ["-n", "0"],
    ),
    section(
      "slow-sandbox",
      "slow_sandbox",
      "Slow sandbox tests moved out of the regular tier: backup encryption, Drive backup, host, deployment and subprocess suites",
      ["python-venv"],
      slowSandboxPaths,
    ),
    {
      id: "scripts:node-tests",
      subsystem: "scripts",
      tier: "regular",
      label: "Node tests of the dev runner and this check runner",
      requires: ["node"],
      steps: [{cwd: repoRoot, argv: ["node", "--test", ...nodeTestFiles]}],
      coveredBy: "sandboxes:pytest",
      coverageTests: ["sandboxes/tests/test_dev_runner.py"],
      unitTests: {kind: "node"},
    },
    {
      id: "docs:build",
      subsystem: "docs",
      tier: "ondemand",
      label: "Documentation build in strict mode",
      requires: ["zensical"],
      steps: [{cwd: repoRoot, argv: [zensical, "build", "--strict"]}],
      paths: ["docs/", "mkdocs.yml", ...SHARED_ROOT_DOCS],
    },
    {
      id: "docs:agent-skills",
      subsystem: "docs",
      tier: "regular",
      label: "Agent skill frontmatter, invocation settings and links, including the shipped skill bundles",
      requires: ["node"],
      steps: [{cwd: repoRoot, argv: [process.execPath, at("scripts", "checks", "agent-skills.mjs"), repoRoot]}],
      paths: [".agents/skills/", "sandboxes/shared/skills/", "app-template/skills.json", "app-template/skills-starter/", "docs/agents/"],
    },
    {
      id: "dashboard:test",
      subsystem: "dashboard",
      tier: "regular",
      group: "dashboard",
      label: "Factory Dashboard tests",
      requires: ["pnpm", "dashboard-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard", "test"]}],
      paths: ["dashboard/"],
    },
    {
      id: "dashboard:typecheck",
      subsystem: "dashboard",
      tier: "regular",
      group: "dashboard",
      label: "Factory Dashboard typecheck",
      requires: ["pnpm", "dashboard-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard", "typecheck"]}],
      paths: ["dashboard/"],
    },
    {
      id: "dashboard:build",
      subsystem: "dashboard",
      tier: "ondemand",
      group: "dashboard",
      label: "Factory Dashboard production build",
      requires: ["pnpm", "dashboard-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard", "build"]}],
      paths: ["dashboard/"],
    },
    {
      id: "dashboard-deployer:test",
      subsystem: "dashboard-deployer",
      tier: "regular",
      group: "dashboard-deployer",
      label: "Deployment Dashboard tests",
      requires: ["pnpm", "dashboard-deployer-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard-deployer", "test"]}],
      paths: ["dashboard-deployer/"],
    },
    {
      id: "dashboard-deployer:typecheck",
      subsystem: "dashboard-deployer",
      tier: "regular",
      group: "dashboard-deployer",
      label: "Deployment Dashboard typecheck",
      requires: ["pnpm", "dashboard-deployer-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard-deployer", "typecheck"]}],
      paths: ["dashboard-deployer/"],
    },
    {
      id: "dashboard-deployer:build",
      subsystem: "dashboard-deployer",
      tier: "ondemand",
      group: "dashboard-deployer",
      label: "Deployment Dashboard production build",
      requires: ["pnpm", "dashboard-deployer-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "dashboard-deployer", "build"]}],
      paths: ["dashboard-deployer/"],
    },
    {
      id: "secrets-dashboard:test",
      subsystem: "secrets-stack",
      tier: "regular",
      group: "secrets-stack",
      label: "Secrets Dashboard tests (Basic login, route handlers and page rendering)",
      requires: ["pnpm", "secrets-dashboard-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "secrets-stack/dashboard", "test"]}],
      paths: ["secrets-stack/dashboard/"],
    },
    {
      id: "secrets-dashboard:typecheck",
      subsystem: "secrets-stack",
      tier: "regular",
      group: "secrets-stack",
      label: "Secrets Dashboard typecheck",
      requires: ["pnpm", "secrets-dashboard-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "secrets-stack/dashboard", "typecheck"]}],
      paths: ["secrets-stack/dashboard/"],
    },
    {
      id: "secrets-dashboard:build",
      subsystem: "secrets-stack",
      tier: "ondemand",
      group: "secrets-stack",
      label: "Secrets Dashboard production build",
      requires: ["pnpm", "secrets-dashboard-dependencies"],
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "secrets-stack/dashboard", "build"]}],
      paths: ["secrets-stack/dashboard/"],
    },
    {
      id: "secrets-store-api:test",
      subsystem: "secrets-stack",
      tier: "regular",
      group: "secrets-stack",
      label: "Secrets Store API tests (SQLite, age keys and the real HTTP routes)",
      requires: ["python-venv"],
      steps: [{cwd: repoRoot, argv: [python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "secrets-stack/store-api/tests"]}],
      paths: ["secrets-stack/store-api/"],
    },
    {
      id: "resource-plane:test",
      subsystem: "resource-plane",
      tier: "ondemand",
      label: "Resource Plane tests (Docker-backed Postgres and SeaweedFS containers)",
      requires: ["pnpm", "resource-plane-dependencies", "docker"],
      group: "docker",
      steps: [{cwd: repoRoot, argv: ["pnpm", "--dir", "resource-plane", "test"]}],
      paths: ["resource-plane/"],
    },
    {
      id: "app-template:packages",
      subsystem: "app-template",
      tier: "ondemand",
      group: ["app-template", "docker"],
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
      paths: appTemplatePaths,
    },
    {
      id: "app-template:integration",
      subsystem: "app-template",
      tier: "ondemand",
      group: ["app-template", "docker"],
      label: "App Template integration suite (packs, installs, builds, migrates and health-checks an app)",
      requires: ["pnpm-12", "npm-11", "docker", "python-venv"],
      steps: [
        {cwd: at("app-template", "integration"), argv: ["pnpm", "install", "--frozen-lockfile"], env: appTemplateEnv},
        {cwd: at("app-template", "integration"), argv: ["pnpm", "run", "typecheck"], env: appTemplateEnv},
        {cwd: at("app-template", "integration"), argv: ["pnpm", "test"], env: appTemplateEnv, timeoutMs: 600_000},
      ],
      probeDir: at("app-template", "integration"),
      paths: appTemplatePaths,
    },
  ];
}

/** Checks in a subsystem, in declaration order. */
export function checksFor(checks, subsystem) {
  return checks.filter((check) => check.subsystem === subsystem);
}
