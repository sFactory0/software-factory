// Invariants of the declared developer checks (ADR 0187). Runs under `node --test` and under the sandbox pytest run.
import {test} from "node:test";
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {DECLARED_READS, EXPLICIT_DEPENDENCIES, developerChecks, expandPattern, FROZEN_TESTS, NO_CHECK_PATHS, ONDEMAND_MARKERS, PREREQUISITES, REGULAR_GUARDS, SHARED_PATHS, SHARED_ROOT_DOCS, SUBSYSTEM_ROOTS, SUBSYSTEMS} from "../checks/registry.mjs";
import {readMatcher} from "../checks/graph.mjs";
import {DEFAULT_STEP_TIMEOUT_MS} from "../checks/runner.mjs";
import {buildTestSuites, narrowCheck} from "../checks/suites.mjs";
import {isNoCheckPath, isShared, subsystemOf} from "../checks/selection.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const checks = developerChecks(repoRoot);
const byId = new Map(checks.map((check) => [check.id, check]));

test("every check id is unique and names a declared subsystem and prerequisites", () => {
  assert.equal(byId.size, checks.length, "check ids must be unique");
  for (const check of checks) {
    assert.ok(check.subsystem in SUBSYSTEMS, `${check.id} names an undeclared subsystem`);
    for (const key of check.requires) assert.ok(key in PREREQUISITES, `${check.id} requires undeclared prerequisite ${key}`);
    assert.ok(check.steps.length > 0, `${check.id} declares no steps`);
  }
});

test("every subsystem has at least one check", () => {
  for (const subsystem of Object.keys(SUBSYSTEMS)) {
    assert.ok(checks.some((check) => check.subsystem === subsystem), `${subsystem} has no checks`);
  }
});

test("a covered check names an existing check that runs its own tests, and names the covering test files", () => {
  for (const check of checks.filter((item) => item.coveredBy)) {
    const target = byId.get(check.coveredBy);
    assert.ok(target, `${check.id} is covered by unknown check ${check.coveredBy}`);
    assert.equal(target.coveredBy, undefined, `${check.id} is covered by ${check.coveredBy}, which is itself covered`);
    assert.ok(check.coverageTests?.length > 0, `${check.id} must declare the test files that prove its coverage`);
    for (const file of check.coverageTests) assert.ok(fs.existsSync(path.join(repoRoot, file)), `${check.id} coverage test ${file} is missing`);
  }
});

test("every non-selectable check declares paths, and every selectable check declares a suite kind and valid marker", () => {
  for (const check of checks) {
    if (check.unitTests) {
      assert.ok(["pytest", "node"].includes(check.unitTests.kind), `${check.id} has an unknown unit test kind`);
      if (check.unitTests.kind === "pytest") {
        assert.ok(check.unitTests.marker === null || ONDEMAND_MARKERS.includes(check.unitTests.marker), `${check.id} declares an unknown pytest marker`);
      }
      continue;
    }
    assert.ok(check.paths?.length > 0, `${check.id} runs whole and must declare the paths that select it`);
  }
});

test("pytest selection metadata agrees with the registered marker expressions", () => {
  const pytestChecks = checks.filter((check) => check.unitTests?.kind === "pytest");
  for (const check of pytestChecks) {
    const marker = check.unitTests.marker;
    if (marker === null) {
      assert.ok(check.steps[0].argv.includes(`not (${ONDEMAND_MARKERS.join(" or ")})`), `${check.id} must run the regular expression`);
    } else {
      assert.equal(check.tier, "ondemand", `${check.id} is a marked section and must be on-demand`);
      assert.equal(check.steps[0].argv[check.steps[0].argv.lastIndexOf("-m") + 1], marker);
    }
  }
});

test("declared reads name existing tests, and every pattern matches a repository file", () => {
  const listed = spawnSync("git", ["ls-files"], {cwd: repoRoot, encoding: "utf8"});
  assert.equal(listed.status, 0, "expected a git checkout");
  const existing = listed.stdout.split("\n").filter(Boolean);
  for (const item of DECLARED_READS) {
    assert.ok(fs.existsSync(path.join(repoRoot, item.test)), `${item.test} is declared but missing`);
    assert.ok(item.reads.length > 0, `${item.test} declares no reads`);
    assert.ok(item.reads.some((pattern) => existing.some(readMatcher(pattern))), `${item.test} declares no pattern that matches a repository file`);
  }
});

test("explicit dependencies name existing tests and exact existing file paths", () => {
  assert.ok(EXPLICIT_DEPENDENCIES.length > 0, "expected declared explicit dependencies");
  const seen = new Set();
  for (const item of EXPLICIT_DEPENDENCIES) {
    assert.ok(!seen.has(item.test), `${item.test} is declared more than once`);
    seen.add(item.test);
    const testPath = path.join(repoRoot, item.test);
    assert.ok(fs.existsSync(testPath) && fs.statSync(testPath).isFile(), `${item.test} is declared but missing`);
    assert.ok(item.paths?.length > 0, `${item.test} declares no dependency paths`);
    for (const dependency of item.paths) {
      assert.ok(!/[*?]/.test(dependency), `${item.test} dependency ${dependency} must not be a glob`);
      assert.ok(!dependency.endsWith("/"), `${item.test} dependency ${dependency} must be an exact file, not a directory`);
      assert.ok(!path.isAbsolute(dependency), `${item.test} dependency ${dependency} must be repository-relative`);
      const absolute = path.join(repoRoot, dependency);
      assert.ok(fs.existsSync(absolute), `${item.test} dependency ${dependency} is missing`);
      assert.ok(fs.statSync(absolute).isFile(), `${item.test} dependency ${dependency} must be a file`);
    }
  }
  for (const [test, dependency] of [
    ["sandboxes/tests/test_sandbox/test_t3_startup.py", "sandboxes/scripts/setup.sh"],
    ["sandboxes/tests/test_sandbox/test_claude_runtime.py", "sandboxes/shared/startup.sh"],
    ["sandboxes/tests/test_sandbox/test_startup_git_identity.py", "sandboxes/shared/startup.sh"],
    ["sandboxes/tests/test_openshell/test_image.py", "sandboxes/shared/image/manifest.yaml"],
    ["sandboxes/tests/test_openshell/test_image.py", "sandboxes/shared/openshell-startup.sh"],
  ]) {
    const entry = EXPLICIT_DEPENDENCIES.find((item) => item.test === test);
    assert.ok(entry?.paths.includes(dependency), `${test} must declare ${dependency}`);
  }
});

test("no complete run executes the same command in the same directory twice", () => {
  const seen = new Map();
  for (const check of checks.filter((item) => !item.coveredBy)) {
    for (const step of check.steps) {
      const key = `${step.cwd}\0${step.argv.join("\0")}`;
      assert.ok(!seen.has(key), `${check.id} repeats the step of ${seen.get(key)}: ${step.argv.join(" ")}`);
      seen.set(key, check.id);
    }
  }
});

test("the App Template integration pnpm test step declares a timeout above the default step budget", () => {
  const integration = byId.get("app-template:integration");
  const testStep = integration.steps.find((step) => step.argv.join(" ") === "pnpm test");
  assert.ok(testStep, "app-template:integration must declare a pnpm test step");
  assert.ok(testStep.timeoutMs > DEFAULT_STEP_TIMEOUT_MS, "the integration pnpm test step must declare a timeout above the default");
  for (const step of integration.steps.filter((item) => item !== testStep)) {
    assert.equal(step.timeoutMs, undefined, "only the integration pnpm test step overrides the default timeout");
  }
});

test("the App Template integration check no longer requires npm 11 or describes packing", () => {
  const integration = byId.get("app-template:integration");
  assert.deepEqual(integration.requires, ["pnpm-12", "docker", "python-venv"]);
  assert.equal("npm-11" in PREREQUISITES, false, "the retired URL-install prerequisite must not remain");
  assert.ok(!integration.label.includes("packs"), "the label must describe scaffolding, not packing");
});

test("the Node test files of the dev runner and check runner are declared once and exist", () => {
  const scriptsTests = byId.get("scripts:node-tests");
  const files = scriptsTests.steps[0].argv.slice(2);
  assert.ok(files.length >= 3, "expected the dev runner and check runner test files");
  for (const file of files) assert.ok(fs.existsSync(path.join(repoRoot, file)), `${file} is declared but missing`);
});

test("actionable prerequisites name the exact setup command", () => {
  for (const command of ["repo-bootstrap --include python", "python3 -m venv .venv", ".venv/bin/python -m pip install -r requirements.txt"]) {
    assert.ok(PREREQUISITES["python-venv"].includes(command), `python-venv must name ${command}`);
  }
  for (const command of ["repo-bootstrap --include python", ".venv/bin/python -m pip install -e '.[docs]'", "uv pip install --python .venv/bin/python -r requirements.txt", "python3 -m venv .venv"]) {
    assert.ok(PREREQUISITES.zensical.includes(command), `zensical must name ${command}`);
  }
  for (const key of ["dashboard-dependencies", "resource-plane-dependencies"]) {
    assert.ok(PREREQUISITES[key].includes("`pnpm install` at the repository root"), `${key} must name pnpm install at the repository root`);
  }
});

test("expandPattern returns sorted matches of a single-star final segment", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "registry-pattern-"));
  try {
    fs.mkdirSync(path.join(root, "pkg"));
    for (const name of ["b.test.mjs", "a.test.mjs", "c.mjs"]) fs.writeFileSync(path.join(root, "pkg", name), "");
    assert.deepEqual(expandPattern(root, "pkg/*.test.mjs"), ["pkg/a.test.mjs", "pkg/b.test.mjs"]);
    assert.deepEqual(expandPattern(root, "missing/*.test.mjs"), []);
    assert.deepEqual(expandPattern(root, "pkg/exact.mjs"), ["pkg/exact.mjs"]);
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("only App Template steps put the pnpm 12 shim first on PATH, so the sandbox lockfile test keeps the operator's pnpm", () => {
  const shim = path.join(repoRoot, "scripts", "checks", "pnpm12", "pnpm");
  fs.accessSync(shim, fs.constants.X_OK);
  const shimDir = path.dirname(shim);
  const appTemplate = checks.filter((check) => check.subsystem === "app-template");
  assert.ok(appTemplate.length > 0, "the App Template checks must be declared");
  for (const check of appTemplate) {
    for (const step of check.steps) {
      assert.equal(step.env?.PATH?.split(path.delimiter)[0], shimDir, `${check.id} must put the shim first on PATH`);
    }
  }
  for (const check of checks.filter((check) => check.subsystem !== "app-template")) {
    for (const step of check.steps) {
      assert.equal(step.env?.PATH, undefined, `${check.id} must leave PATH to the operator`);
    }
  }
});

test("the sandbox suite needs no release-tag preparation after ADR 0246, and pytest stays the step narrowing rewrites", () => {
  const sandbox = byId.get("sandboxes:pytest");
  assert.equal(sandbox.prepare, undefined, "no App Template release tags are fetched after release packaging was removed");
  assert.ok(sandbox.steps[0].argv.includes("pytest"), "narrowing appends test files to step 0, so pytest must stay there");
});

test("the frozen test list is empty after ADR 0246 removed the Clean-Room Run, and any frozen file stays ignored by name", () => {
  const sandbox = byId.get("sandboxes:pytest");
  assert.equal(FROZEN_TESTS.length, 0, "no frozen test file remains after the Clean-Room Run was removed");
  for (const item of FROZEN_TESTS) {
    assert.ok(sandbox.steps[0].argv.includes(`--ignore=${item.path}`), `${item.path} must be ignored by name`);
    assert.ok(sandbox.excluded.some((entry) => entry.path === item.path), `${item.path} must be named in the check output`);
    assert.ok(fs.existsSync(path.join(repoRoot, item.path)), `${item.path} is frozen but missing`);
  }
});

test("the Docker steps pull through the anonymous Docker configuration, and no other step sets one", () => {
  const anonymous = path.join(repoRoot, ".cache", "checks", "docker-anonymous");
  for (const check of checks) {
    const pullsThroughDocker = check.subsystem === "sandboxes" || check.subsystem === "app-template";
    for (const step of check.steps) {
      if (pullsThroughDocker) assert.equal(step.env?.DOCKER_CONFIG, anonymous, `${check.id} must pull anonymously`);
      else assert.equal(step.env?.DOCKER_CONFIG, undefined, `${check.id} must not set a Docker configuration`);
    }
  }
});

test("every check has a declared tier, and every on-demand check declares paths that exist in the repository", () => {
  for (const check of checks) {
    assert.ok(["regular", "ondemand"].includes(check.tier), `${check.id} must declare tier regular or ondemand`);
    if (check.tier !== "ondemand") continue;
    assert.ok(check.paths?.length > 0, `${check.id} must declare the paths that select it`);
    for (const pattern of check.paths) {
      const directory = path.join(repoRoot, path.dirname(pattern));
      const stem = path.basename(pattern);
      const found = pattern.endsWith("/")
        ? fs.existsSync(path.join(repoRoot, pattern))
        : fs.existsSync(directory) && fs.readdirSync(directory).some((name) => name.startsWith(stem));
      assert.ok(found, `${check.id} declares path ${pattern}, which matches nothing`);
    }
  }
});

test("the regular sandbox run excludes every on-demand section, and each section runs exactly one marker", () => {
  const sandboxRegular = byId.get("sandboxes:pytest");
  assert.equal(sandboxRegular.tier, "regular");
  const argv = sandboxRegular.steps[0].argv;
  const expression = argv[argv.lastIndexOf("-m") + 1];
  for (const marker of ONDEMAND_MARKERS) assert.match(expression, new RegExp(`not \\(.*\\b${marker}\\b`), `the regular run must leave out ${marker}`);
  const sections = checks.filter((check) => check.tier === "ondemand" && check.id.startsWith("sandboxes:"));
  assert.ok(sections.length === ONDEMAND_MARKERS.length, "each on-demand Python marker has one section");
  for (const marker of ONDEMAND_MARKERS) {
    const section = sections.filter((check) => check.steps[0].argv.includes(marker));
    assert.equal(section.length, 1, `${marker} must belong to exactly one section`);
    assert.ok([section[0].group].flat().includes("sandboxes"), "sections share the sandbox suite's group so they never overlap");
  }
});

test("every on-demand marker is declared in pyproject.toml, so pytest knows the section names", () => {
  const pyproject = fs.readFileSync(path.join(repoRoot, "pyproject.toml"), "utf8");
  for (const marker of ONDEMAND_MARKERS) assert.match(pyproject, new RegExp(`"${marker}: `), `${marker} must be declared under [tool.pytest.ini_options] markers`);
});

test("native T3 runs serially with -n 0, including after narrowing to reached test files", () => {
  const native = byId.get("sandboxes:native-t3");
  assert.ok(native, "the native T3 section must be declared");
  const argv = native.steps[0].argv;
  const workers = argv.indexOf("-n");
  assert.notEqual(workers, -1, "native T3 must override pytest-xdist worker count");
  assert.equal(argv[workers + 1], "0", "native T3 must run one real T3 server at a time");
  assert.equal(argv[argv.lastIndexOf("-m") + 1], "native_t3");
  const narrowed = narrowCheck(native, ["sandboxes/tests/test_device_signins_native.py"]);
  const narrowedArgv = narrowed.steps[0].argv;
  assert.equal(narrowedArgv[narrowedArgv.indexOf("-n") + 1], "0");
  assert.equal(narrowedArgv.at(-1), "sandboxes/tests/test_device_signins_native.py");
  for (const check of checks.filter((item) => item.id.startsWith("sandboxes:") && item.id !== "sandboxes:native-t3")) {
    const args = check.steps[0].argv;
    const index = args.indexOf("-n");
    assert.ok(index === -1 || args[index + 1] !== "0", `${check.id} must keep the configured xdist concurrency`);
  }
});

test("every sandbox check holds the sandbox suite's group, so the Python runs never overlap", () => {
  for (const check of checks.filter((item) => item.subsystem === "sandboxes")) {
    assert.ok([check.group].flat().includes("sandboxes"), `${check.id} runs the sandbox Python suite and must hold its group`);
  }
});

test("every sandbox check also holds the App Template group, because the sandbox suite reads the packages' build output", () => {
  for (const check of checks.filter((item) => item.subsystem === "sandboxes")) {
    assert.ok([check.group].flat().includes("app-template"), `${check.id} reads App Template build output and must hold the app-template group`);
  }
});

test("every check that requires Docker holds the docker group, so Docker-backed checks never overlap", () => {
  const dockerChecks = checks.filter((check) => check.requires.includes("docker"));
  assert.ok(dockerChecks.length >= 3, "the sandbox image, App Template and Resource Plane checks need Docker");
  for (const check of dockerChecks) {
    assert.ok([check.group].flat().includes("docker"), `${check.id} requires Docker and must hold the docker group`);
  }
});

test("root rendered policy docs are shared and owned by the docs subsystem", () => {
  assert.deepEqual([...SHARED_ROOT_DOCS], ["testing.md", "CONTRIBUTING.md", "GLOSSARY.md", "SECURITY.md"]);
  const docsBuild = byId.get("docs:build");
  for (const file of SHARED_ROOT_DOCS) {
    assert.ok(fs.existsSync(path.join(repoRoot, file)), `${file} is declared but missing`);
    assert.ok(SUBSYSTEM_ROOTS.docs.includes(file), `${file} must be a docs subsystem root`);
    assert.ok(docsBuild.paths.includes(file), `${file} must be a declared docs:build path`);
  }
  assert.ok(!SHARED_ROOT_DOCS.some((file) => byId.get("docs:agent-skills").paths.includes(file)), "agent-skills does not claim root docs");
});

test("the agent-skills check selects on every input it reads", () => {
  const {paths} = byId.get("docs:agent-skills");
  assert.deepEqual(paths, [
    ".agents/skills/",
    "sandboxes/shared/skills/",
    "app-template/skills.json",
    "app-template/skills-starter/",
    "docs/agents/",
  ]);
  for (const input of paths) assert.ok(fs.existsSync(path.join(repoRoot, input)), `${input} is declared but missing`);
});

test("system-map is docs-owned, keeps its contract test regular, and is not claimed by docs build or agent-skills", () => {
  // Non-quoted paths keep this test out of the reference graph, so a map edit does not select scripts:node-tests.
  const mapRoot = ["system", "map"].join("-") + "/";
  assert.ok(SUBSYSTEM_ROOTS.docs.includes(mapRoot), `${mapRoot} must be a docs subsystem root`);
  const mapDir = path.join(repoRoot, mapRoot);
  const mapFiles = fs.readdirSync(mapDir).filter((name) => name.endsWith(".yaml"));
  assert.ok(mapFiles.length > 0, "the System Map YAML files must exist");
  const contractTest = `sandboxes/tests/test_system_map.py`;
  assert.ok(fs.existsSync(path.join(repoRoot, contractTest)), "the System Map contract test must exist");
  const listed = spawnSync("git", ["ls-files"], {cwd: repoRoot, encoding: "utf8"});
  assert.equal(listed.status, 0, "expected a git checkout");
  const suites = buildTestSuites({repoRoot, files: listed.stdout.split("\n").filter(Boolean), checks});
  assert.deepEqual(suites.checksByTest.get(contractTest), ["sandboxes:pytest"], `${contractTest} must run in the regular sandbox suite only`);
  assert.ok(suites.allowedByCheck.get("sandboxes:pytest")?.has(contractTest), `${contractTest} must belong to sandboxes:pytest`);
  for (const id of ["docs:build", "docs:agent-skills"]) {
    const claims = byId.get(id).paths.some((pattern) => (mapRoot + "entry-points.yaml").startsWith(pattern));
    assert.equal(claims, false, `${id} must not claim ${mapRoot}`);
  }
});

test("the slow sandbox marker maps to one on-demand section with existing paths and sandbox groups", () => {
  assert.ok(ONDEMAND_MARKERS.includes("slow_sandbox"), "slow_sandbox must be a declared on-demand marker");
  const section = byId.get("sandboxes:slow-sandbox");
  assert.ok(section, "sandboxes:slow-sandbox must be declared");
  assert.equal(section.tier, "ondemand");
  assert.deepEqual(section.unitTests, {kind: "pytest", marker: "slow_sandbox"});
  assert.equal(section.steps[0].argv[section.steps[0].argv.lastIndexOf("-m") + 1], "slow_sandbox");
  assert.ok([section.group].flat().includes("sandboxes"));
  assert.ok([section.group].flat().includes("app-template"));
  assert.ok(section.paths.includes("sandboxes/tests/test_drive_backup/"));
  assert.ok(section.paths.includes("sandboxes/tests/test_state_backup.py"));
});

test("moved slow test files are on-demand only while age_passphrase tests stay regular", () => {
  const listed = spawnSync("git", ["ls-files"], {cwd: repoRoot, encoding: "utf8"});
  const files = listed.stdout.split("\n").filter(Boolean);
  const suites = buildTestSuites({repoRoot, files, checks});
  const slow = suites.allowedByCheck.get("sandboxes:slow-sandbox");
  const regular = suites.allowedByCheck.get("sandboxes:pytest");
  assert.ok(slow && slow.size > 0, "the slow-sandbox section must own marked test files");
  for (const file of ["sandboxes/tests/test_drive_backup/test_service.py", "sandboxes/tests/test_state_backup.py"]) {
    assert.ok(slow.has(file), `${file} must belong to the slow-sandbox section`);
    assert.equal(regular.has(file), false, `${file} must leave the regular suite`);
  }
  const ageFile = "sandboxes/tests/test_age_passphrase.py";
  assert.ok(regular.has(ageFile), `${ageFile} must stay in the regular suite`);
  assert.equal(slow.has(ageFile), false, `${ageFile} must not be marked slow_sandbox`);
});

test("every regular guard exists and runs only in the regular suite, never in an on-demand section", () => {
  const listed = spawnSync("git", ["ls-files"], {cwd: repoRoot, encoding: "utf8"});
  const files = listed.stdout.split("\n").filter(Boolean);
  const suites = buildTestSuites({repoRoot, files, checks});
  assert.ok(REGULAR_GUARDS.length >= 9, "the regular guard list names the contract, encryption, dev runner and image guards");
  for (const file of REGULAR_GUARDS) {
    assert.ok(fs.existsSync(path.join(repoRoot, file)), `${file} is a regular guard but does not exist`);
    assert.deepEqual(suites.checksByTest.get(file), ["sandboxes:pytest"], `${file} is a regular guard and must run only in the regular suite`);
  }
});

test("a file with a module-level slow marker runs only in the slow section and never also runs a native or Docker test", () => {
  const listed = spawnSync("git", ["ls-files"], {cwd: repoRoot, encoding: "utf8"});
  const files = listed.stdout.split("\n").filter(Boolean);
  const suites = buildTestSuites({repoRoot, files, checks});
  const moduleMarked = files.filter((file) => /^sandboxes\/tests\/.*\.py$/.test(file)
    && /^pytestmark\s*=.*pytest\.mark\.slow_sandbox/m.test(fs.readFileSync(path.join(repoRoot, file), "utf8")));
  assert.ok(moduleMarked.length > 0, "the moved test files carry a module-level slow_sandbox marker");
  for (const file of moduleMarked) {
    const text = fs.readFileSync(path.join(repoRoot, file), "utf8");
    assert.deepEqual(suites.checksByTest.get(file), ["sandboxes:slow-sandbox"], `${file} is marked slow_sandbox and must run only in the slow section`);
    assert.doesNotMatch(text, /pytest\.mark\.native_t3/, `${file} would run a native test in two sections`);
  }
});

test("each Next.js typecheck clears its generated route types and regenerates them with next typegen before tsc, from the app's own directory", () => {
  for (const [id, app] of [["dashboard:typecheck", "dashboard/apps/web"], ["secrets-dashboard:typecheck", "secrets-stack/dashboard"]]) {
    const check = byId.get(id);
    assert.deepEqual(check.clear, [`${app}/.next/types`, `${app}/.next/dev/types`], `${id} must clear the route types it reads`);
    assert.equal(check.prepare.length, 1, `${id} must regenerate the route types before its typecheck`);
    assert.deepEqual(check.prepare[0].argv, ["pnpm", "exec", "next", "typegen"]);
    assert.equal(check.prepare[0].cwd, path.join(repoRoot, ...app.split("/")));
    assert.equal(check.prepare[0].env.FACTORY_DASHBOARD_DIST_DIR, null, `${id} must not read a moved build directory`);
  }
});

test("the dashboard build reads the same .next directory that its typecheck clears, so no moved build directory reaches either", () => {
  assert.equal(byId.get("dashboard:build").steps[0].env.FACTORY_DASHBOARD_DIST_DIR, null);
  assert.equal(byId.get("dashboard:test").steps[0].env, undefined, "the dashboard test step needs no build-directory override");
});

test("the Resource Plane check clears its generated route types before its tests", () => {
  assert.deepEqual(byId.get("resource-plane:test").clear, ["resource-plane/apps/web/.next/types", "resource-plane/apps/web/.next/dev/types"]);
});

test("every Python step writes its bytecode under the check cache, never into the source tree", () => {
  const cacheRoot = path.join(repoRoot, ".cache", "checks", "pycache");
  const pythonSteps = checks.flatMap((check) => check.steps.filter((step) => /(^|\/)python$/.test(step.argv[0])).map((step) => ({id: check.id, step})));
  assert.deepEqual(
    [...new Set(pythonSteps.map(({id}) => id))].sort(),
    ["sandboxes:native-t3", "sandboxes:pytest", "sandboxes:slow-sandbox", "secrets-store-api:test"],
    "the Python steps are the sandbox suite and its sections, and the Secrets Store API tests",
  );
  for (const {id, step} of pythonSteps) {
    assert.equal(step.env?.PYTHONPYCACHEPREFIX, cacheRoot, `${id} must set the bytecode cache prefix`);
  }
  // The App Template steps run the factory CLI through pnpm, so every one of them carries the prefix in its environment instead.
  for (const step of byId.get("app-template:integration").steps) {
    assert.equal(step.env.PYTHONPYCACHEPREFIX, cacheRoot, "the factory CLI that the integration suite runs imports from the repository");
  }
});


test("shared paths contain no test files and declared no-check paths are disjoint, unowned tracked files", () => {
  const listed = spawnSync("git", ["ls-files"], {cwd: repoRoot, encoding: "utf8"});
  assert.equal(listed.status, 0, "git ls-files must work in the test checkout");
  const files = listed.stdout.split("\n").filter(Boolean);
  const testFiles = files.filter((file) => file.endsWith(".test.mjs"));
  assert.ok(testFiles.some((file) => file.startsWith("scripts/check-tests/")), "check-runner tests must live in scripts/check-tests/");
  assert.deepEqual(files.filter((file) => file.startsWith("scripts/checks/") && file.endsWith(".test.mjs")), [], "no check-runner test may live under the shared scripts/checks/ path");
  for (const file of testFiles) assert.equal(isShared(file), false, `${file} must not be shared configuration`);
  assert.ok(NO_CHECK_PATHS.length > 0, "static repository paths need explicit no-check classification");
  for (const [index, pattern] of NO_CHECK_PATHS.entries()) {
    assert.equal(isShared(pattern.replace(/\/$/, "")), false, `${pattern} must not overlap shared configuration`);
    assert.equal(subsystemOf(pattern.replace(/\/$/, "")), null, `${pattern} must stay outside owned subsystems`);
    const matched = files.filter((file) => (pattern.endsWith("/") ? file.startsWith(pattern) : file === pattern));
    assert.ok(matched.length > 0, `NO_CHECK_PATHS entry ${pattern} matches no tracked file`);
    for (const file of matched) {
      assert.equal(isNoCheckPath(file), true, `${file} must match its no-check entry`);
      assert.equal(isShared(file), false, `${file} must not be shared configuration`);
      assert.equal(subsystemOf(file), null, `${file} must not be owned by a subsystem`);
      assert.equal(EXPLICIT_DEPENDENCIES.some(({paths}) => paths.includes(file)), false, `${file} must not also be an explicit test dependency`);
    }
    for (const other of NO_CHECK_PATHS.slice(index + 1)) {
      assert.equal(pattern.startsWith(other) || other.startsWith(pattern), false, `${pattern} and ${other} overlap`);
    }
  }
});
