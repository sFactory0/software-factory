// Affected-check selection and test narrowing (ADR 0187 amendment "Affected checks", amended by ADR 0255).
import {test} from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {DECLARED_READS, developerChecks, EXPLICIT_DEPENDENCIES, SHARED_ROOT_DOCS} from "../checks/registry.mjs";
import {buildReferenceGraph, readMatcher} from "../checks/graph.mjs";
import {buildTestSuites, pythonTestMarkers} from "../checks/suites.mjs";
import {isNoCheckPath, repositoryFiles, selectAffected, subsystemOf} from "../checks/selection.mjs";
import {describeAffectedSelection} from "../check.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");

function makeRepo(files) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "check-selection-"));
  for (const [file, text] of Object.entries(files)) {
    const absolute = path.join(root, file);
    fs.mkdirSync(path.dirname(absolute), {recursive: true});
    fs.writeFileSync(absolute, text);
  }
  return root;
}

function syntheticChecks(root) {
  const pytest = (id, tier, marker, extra = {}) => ({
    id,
    subsystem: "sandboxes",
    tier,
    label: id,
    requires: [],
    steps: [{cwd: root, argv: ["python", "-m", "pytest", "-q", ...(marker ? ["-m", marker] : [])]}],
    unitTests: {kind: "pytest", marker},
    ...extra,
  });
  return [
    pytest("sandboxes:pytest", "regular", null),
    pytest("sandboxes:native-t3", "ondemand", "native_t3"),
    pytest("sandboxes:slow-sandbox", "ondemand", "slow_sandbox"),
    {
      id: "scripts:node-tests",
      subsystem: "scripts",
      tier: "regular",
      label: "node",
      requires: [],
      steps: [{cwd: root, argv: ["node", "--test", "scripts/dev/a.test.mjs", "scripts/dev/b.test.mjs", "scripts/dev/unrelated.test.mjs"]}],
      coveredBy: "sandboxes:pytest",
      coverageTests: ["sandboxes/tests/test_dev_runner.py"],
      unitTests: {kind: "node"},
    },
    {
      id: "dashboard:test",
      subsystem: "dashboard",
      tier: "regular",
      label: "dashboard test",
      requires: [],
      steps: [{cwd: root, argv: ["dashboard-test"]}],
      paths: ["dashboard/"],
    },
    {
      id: "dashboard:build",
      subsystem: "dashboard",
      tier: "ondemand",
      label: "dashboard build",
      requires: [],
      steps: [{cwd: root, argv: ["dashboard-build"]}],
      paths: ["dashboard/"],
    },
    {
      id: "docs:build",
      subsystem: "docs",
      tier: "ondemand",
      label: "docs build",
      requires: [],
      steps: [{cwd: root, argv: ["docs-build"]}],
      paths: ["docs/"],
    },
  ];
}

const syntheticFiles = {
  "sandboxes/sandbox/helper.py": "VALUE = 1\n",
  "sandboxes/sandbox/feature.py": "from sandbox.helper import VALUE\n",
  "sandboxes/sandbox/unused.py": "UNUSED = True\n",
  "sandboxes/sandbox/__init__.py": "",
  "sandboxes/tests/conftest.py": "from support import SUPPORT\n",
  "sandboxes/tests/support.py": "SUPPORT = 1\n",
  "sandboxes/tests/test_support_user.py": "from support import SUPPORT\ndef test_support():\n    assert SUPPORT == 1\n",
  "sandboxes/tests/test_feature.py": "from sandbox.feature import VALUE\ndef test_feature():\n    assert VALUE == 1\n",
  "sandboxes/tests/test_other.py": "def test_other():\n    assert True\n",
  "sandboxes/tests/test_native.py": "import pytest\npytestmark = pytest.mark.native_t3\ndef test_native():\n    pass\n",
  "sandboxes/tests/test_mixed.py": "import pytest\n@pytest.mark.native_t3\ndef test_native(): pass\ndef test_plain(): pass\n",
  "sandboxes/tests/test_dev_runner.py": 'from pathlib import Path\nROOT = Path(__file__).resolve().parents[2]\nSCRIPT_DIR = ROOT / "scripts"\n',
  "sandboxes/tests/test_styles.py": 'from pathlib import Path\nROOT = Path(__file__).resolve().parents[2]\nSTYLE = ROOT / "dashboard/apps/web/app/globals.css"\n',
  "sandboxes/tests/test_readme.py": 'from pathlib import Path\nROOT = Path(__file__).resolve().parents[2]\nREADME = ROOT / "README.md"\n',
  "sandboxes/tests/test_declared.py": "def test_declared(): pass\n",
  "scripts/dev/a.test.mjs": 'import {value} from "./lib.mjs"\n',
  "scripts/dev/b.test.mjs": "export {}\n",
  "scripts/dev/lib.mjs": "export const value = 1\n",
  "scripts/dev/unrelated.test.mjs": "export {}\n",
  "dashboard/apps/web/app/globals.css": "body {}\n",
  "dashboard/apps/web/app/page.tsx": "export default function Page() {}\n",
  "docs/guide.md": "# Guide\n",
  "README.md": "# Readme\n",
  "AGENTS.md": "# Rules\n",
  "sandboxes/AGENTS.md": "# Sandbox rules\n",
};

const declaredReads = [{test: "sandboxes/tests/test_declared.py", reads: ["**/AGENTS.md"]}];

function withRepo(files, run) {
  const root = makeRepo(files);
  try {
    return run(root, Object.keys(files).sort());
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
}

test("static marker analysis separates module-marked, decorator-marked and mixed files", () => {
  const module = pythonTestMarkers("import pytest\npytestmark = pytest.mark.native_t3\ndef test_a():\n    pass\n");
  assert.deepEqual([...module.moduleMarkers], ["native_t3"]);
  assert.equal(module.allMarked, true);
  const mixed = pythonTestMarkers("import pytest\n@pytest.mark.native_t3\ndef test_a(): pass\ndef test_b(): pass\n");
  assert.deepEqual([...mixed.present], ["native_t3"]);
  assert.equal(mixed.allMarked, false);
  const classMarked = pythonTestMarkers("import pytest\n@pytest.mark.slow_sandbox\nclass TestA:\n    def test_a(self): pass\n");
  assert.equal(classMarked.allMarked, true);
  assert.deepEqual([...classMarked.present], ["slow_sandbox"]);
});

test("declared-read patterns treat **/ as optional directories and dir/ as a prefix", () => {
  assert.equal(readMatcher("**/AGENTS.md")("AGENTS.md"), true);
  assert.equal(readMatcher("**/AGENTS.md")("sandboxes/AGENTS.md"), true);
  assert.equal(readMatcher("**/*.py")("conftest.py"), true);
  assert.equal(readMatcher("**/*.py")("sandboxes/tests/test_a.py"), true);
  assert.equal(readMatcher("**/*.py")("sandboxes/tests/test_a.pyc"), false);
  assert.equal(readMatcher("docs/")("docs/guide.md"), true);
  assert.equal(readMatcher(".")("anything"), true);
});

test("a transitive import selects only the test that reaches it and narrows the check to that test file", () => {
  withRepo(syntheticFiles, (root, files) => {
    const checks = syntheticChecks(root);
    const plan = selectAffected(checks, ["sandboxes/sandbox/helper.py"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(plan.details.get("sandboxes:pytest").tests, ["sandboxes/tests/test_feature.py"]);
    assert.equal(plan.details.has("sandboxes:native-t3"), false);
    assert.equal(plan.details.has("dashboard:test"), false);
    const pytest = plan.checks.find((check) => check.id === "sandboxes:pytest");
    assert.equal(pytest.steps[0].argv.at(-1), "sandboxes/tests/test_feature.py");
    assert.match(plan.details.get("sandboxes:pytest").testReasons.get("sandboxes/tests/test_feature.py"), /sandboxes\/sandbox\/helper\.py -> sandboxes\/sandbox\/feature\.py -> sandboxes\/tests\/test_feature\.py/);
    assert.deepEqual(plan.widened, []);
  });
});

test("a code file that reaches no dependent test widens to its subsystem", () => {
  withRepo(syntheticFiles, (root, files) => {
    const checks = syntheticChecks(root);
    const plan = selectAffected(checks, ["sandboxes/sandbox/unused.py"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(plan.widened.map((item) => item.scope), ["sandboxes"]);
    for (const id of ["sandboxes:pytest", "sandboxes:native-t3", "sandboxes:slow-sandbox"]) {
      assert.equal(plan.details.get(id).full, true, `${id} must be widened`);
      assert.equal(plan.checks.find((check) => check.id === id).selectedTests, null);
    }
    assert.equal(plan.details.has("dashboard:test"), false);
  });
});

test("a changed test file runs itself; marked files join their section, and mixed files join both suites", () => {
  withRepo(syntheticFiles, (root, files) => {
    const checks = syntheticChecks(root);
    const changed = selectAffected(checks, ["sandboxes/tests/test_other.py"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(changed.details.get("sandboxes:pytest").tests, ["sandboxes/tests/test_other.py"]);
    assert.deepEqual(changed.widened, []);
    const native = selectAffected(checks, ["sandboxes/tests/test_native.py"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(native.details.get("sandboxes:native-t3").tests, ["sandboxes/tests/test_native.py"]);
    assert.equal(native.details.has("sandboxes:pytest"), false);
    const mixed = selectAffected(checks, ["sandboxes/tests/test_mixed.py"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(mixed.details.get("sandboxes:pytest").tests, ["sandboxes/tests/test_mixed.py"]);
    assert.deepEqual(mixed.details.get("sandboxes:native-t3").tests, ["sandboxes/tests/test_mixed.py"]);
  });
});

test("a conftest change selects the tests it applies to; a support module reaches only its consumers", () => {
  withRepo(syntheticFiles, (root, files) => {
    const checks = syntheticChecks(root);
    const conftest = selectAffected(checks, ["sandboxes/tests/conftest.py"], {repoRoot: root, allFiles: files, declaredReads});
    assert.ok(conftest.details.get("sandboxes:pytest").tests.includes("sandboxes/tests/test_other.py"));
    assert.ok(conftest.details.get("sandboxes:pytest").tests.includes("sandboxes/tests/test_feature.py"));
    assert.ok(!conftest.details.get("sandboxes:pytest").tests.includes("sandboxes/tests/test_native.py"));
    assert.ok(conftest.details.get("sandboxes:native-t3").tests.includes("sandboxes/tests/test_native.py"));
    assert.ok(conftest.details.get("sandboxes:native-t3").tests.includes("sandboxes/tests/test_mixed.py"));
    const support = selectAffected(checks, ["sandboxes/tests/support.py"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(support.details.get("sandboxes:pytest").tests, ["sandboxes/tests/test_support_user.py"]);
    assert.deepEqual(support.widened, []);
  });
});

test("a path literal links a cross-language contract test, and a project path selects its whole checks", () => {
  withRepo(syntheticFiles, (root, files) => {
    const checks = syntheticChecks(root);
    const style = selectAffected(checks, ["dashboard/apps/web/app/globals.css"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(style.details.get("sandboxes:pytest").tests, ["sandboxes/tests/test_styles.py"]);
    assert.equal(style.details.get("dashboard:test").full, true);
    assert.equal(style.details.get("dashboard:build").full, true);
    const page = selectAffected(checks, ["dashboard/apps/web/app/page.tsx"], {repoRoot: root, allFiles: files, declaredReads});
    assert.equal(page.details.get("dashboard:test").full, true);
    assert.equal(page.details.get("sandboxes:pytest"), undefined, "dashboard checks run whole; no unrelated Python suite");
    assert.deepEqual(page.widened, []);
    const docs = selectAffected(checks, ["docs/guide.md"], {repoRoot: root, allFiles: files, declaredReads});
    assert.equal(docs.details.get("docs:build").full, true);
    assert.deepEqual(docs.widened, []);
  });
});

test("a declared read reaches its test, and directory references do not stand in for a specific dependency", () => {
  withRepo(syntheticFiles, (root, files) => {
    const checks = syntheticChecks(root);
    const nested = selectAffected(checks, ["sandboxes/AGENTS.md"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(nested.details.get("sandboxes:pytest").tests, ["sandboxes/tests/test_declared.py"]);
    assert.deepEqual(nested.widened, []);
    const unowned = selectAffected(checks, ["AGENTS.md"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(unowned.widened.map((item) => item.scope), ["every check"]);
    assert.deepEqual(unowned.unowned, ["AGENTS.md"]);
    assert.equal(unowned.details.get("docs:build").full, true);
    assert.equal(unowned.details.get("dashboard:test").full, true);
  });
});

test("an unowned file with a specific dependent test does not widen; shared paths select everything", () => {
  withRepo(syntheticFiles, (root, files) => {
    const checks = syntheticChecks(root);
    const readme = selectAffected(checks, ["README.md"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(readme.details.get("sandboxes:pytest").tests, ["sandboxes/tests/test_readme.py"]);
    assert.deepEqual(readme.widened, []);
    assert.deepEqual(readme.unowned, ["README.md"]);
    const shared = selectAffected(checks, ["package.json"], {repoRoot: root, allFiles: files, declaredReads});
    for (const check of checks) assert.equal(shared.details.get(check.id).full, true, `${check.id} must run in full`);
    assert.deepEqual(shared.shared, ["package.json"]);
  });
});

test("a package initializer widens its subsystem", () => {
  withRepo(syntheticFiles, (root, files) => {
    const checks = syntheticChecks(root);
    const plan = selectAffected(checks, ["sandboxes/sandbox/__init__.py"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(plan.widened.map((item) => item.scope), ["sandboxes"]);
    assert.equal(plan.details.get("sandboxes:pytest").full, true);
    assert.equal(plan.details.get("sandboxes:native-t3").full, true);
    assert.equal(plan.details.get("dashboard:test"), undefined);
  });
});

test("node test files narrow scripts:node-tests, and coverage is confirmed only by a covering test that runs", () => {
  withRepo(syntheticFiles, (root, files) => {
    const checks = syntheticChecks(root);
    const plan = selectAffected(checks, ["scripts/dev/lib.mjs"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(plan.details.get("scripts:node-tests").tests, ["scripts/dev/a.test.mjs"]);
    const node = plan.checks.find((check) => check.id === "scripts:node-tests");
    assert.deepEqual(node.steps[0].argv.slice(-1), ["scripts/dev/a.test.mjs"]);
    assert.deepEqual(plan.details.get("sandboxes:pytest").tests, ["sandboxes/tests/test_dev_runner.py"]);
    assert.equal(node.coveredByConfirmed, true);
    const unconfirmedChecks = checks.map((check) => (check.id === "scripts:node-tests" ? {...check, coverageTests: ["sandboxes/tests/test_feature.py"]} : check));
    const unconfirmed = selectAffected(unconfirmedChecks, ["scripts/dev/lib.mjs"], {repoRoot: root, allFiles: files, declaredReads});
    assert.equal(unconfirmed.checks.find((check) => check.id === "scripts:node-tests").coveredByConfirmed, false);
  });
});

test("the affected report explains narrowed tests, whole checks, widening and unowned files", () => {
  withRepo(syntheticFiles, (root, files) => {
    const checks = syntheticChecks(root);
    const changed = ["sandboxes/sandbox/helper.py", "dashboard/apps/web/app/page.tsx"];
    const plan = selectAffected(checks, changed, {repoRoot: root, allFiles: files, declaredReads});
    const lines = describeAffectedSelection(changed, "origin/main", plan, plan.checks, checks);
    assert.match(lines[0], /^Affected selection: \d+ of \d+ checks for 2 changed files against origin\/main\.$/);
    assert.match(lines.join("\n"), /sandboxes:pytest\s+selected 1 test file:/);
    assert.match(lines.join("\n"), /sandboxes\/sandbox\/helper\.py -> sandboxes\/sandbox\/feature\.py -> sandboxes\/tests\/test_feature\.py/);
    assert.match(lines.join("\n"), /dashboard:test\s+run whole: dashboard\/apps\/web\/app\/page\.tsx \(declared path\)/);
    const widePlan = selectAffected(checks, ["AGENTS.md"], {repoRoot: root, allFiles: files, declaredReads});
    const wideLines = describeAffectedSelection(["AGENTS.md"], "origin/main", widePlan, widePlan.checks, checks).join("\n");
    assert.match(wideLines, /widened selection:/);
    assert.match(wideLines, /not owned by any subsystem: AGENTS\.md/);
    assert.match(wideLines, /AGENTS\.md: ownership gap \(no SUBSYSTEM_ROOTS entry covers it\), no dependent test reached, widened to every check; add "AGENTS\.md" under its subsystem in scripts\/checks\/registry\.mjs/);
  });
});

test("an unowned nested file names its top-level directory as the root to add", () => {
  const files = {...syntheticFiles, "loose-pkg/helper.py": "VALUE = 2\n"};
  withRepo(files, (root, all) => {
    const checks = syntheticChecks(root);
    const plan = selectAffected(checks, ["loose-pkg/helper.py"], {repoRoot: root, allFiles: all, declaredReads});
    assert.deepEqual(plan.unowned, ["loose-pkg/helper.py"]);
    assert.deepEqual(plan.widened.map((item) => item.scope), ["every check"]);
    assert.equal(
      plan.widened[0].reason,
      'loose-pkg/helper.py: ownership gap (no SUBSYSTEM_ROOTS entry covers it), no dependent test reached, widened to every check; add "loose-pkg/" under its subsystem in scripts/checks/registry.mjs',
    );
  });
});

test("the affected report prints every test-file reason when a change reaches more than two tests", () => {
  withRepo(syntheticFiles, (root, files) => {
    const checks = syntheticChecks(root);
    const changed = ["sandboxes/tests/conftest.py"];
    const plan = selectAffected(checks, changed, {repoRoot: root, allFiles: files, declaredReads});
    const pytest = plan.details.get("sandboxes:pytest");
    assert.equal(pytest.full, false);
    const reasons = [...pytest.testReasons.values()];
    assert.ok(reasons.length > 2, `expected more than two test-file reasons, got ${reasons.length}`);
    const lines = describeAffectedSelection(changed, "origin/main", plan, plan.checks, checks);
    const report = lines.join("\n");
    assert.doesNotMatch(report, /\(\+\d+ more/);
    assert.match(report, new RegExp(`sandboxes:pytest\\s+selected ${pytest.tests.length} test files:`));
    let lastIndex = -1;
    for (const reason of reasons) {
      const index = lines.indexOf(`      ${reason}`);
      assert.ok(index > lastIndex, `every test-file reason must print once, in order: ${reason}`);
      lastIndex = index;
    }
  });
});

test("the affected report prints every whole-check reason when a change supplies more than two", () => {
  const files = {...syntheticFiles, "dashboard/apps/web/app/layout.tsx": "export default function Layout() {}\n"};
  withRepo(files, (root, all) => {
    const checks = syntheticChecks(root);
    const changed = ["dashboard/apps/web/app/globals.css", "dashboard/apps/web/app/layout.tsx", "dashboard/apps/web/app/page.tsx"];
    const plan = selectAffected(checks, changed, {repoRoot: root, allFiles: all, declaredReads});
    const dashboard = plan.details.get("dashboard:test");
    assert.equal(dashboard.full, true);
    assert.equal(dashboard.reasons.length, 3);
    const lines = describeAffectedSelection(changed, "origin/main", plan, plan.checks, checks);
    const report = lines.join("\n");
    assert.doesNotMatch(report, /\(\+\d+ more/);
    const expected = `  ${"dashboard:test".padEnd(30)} run whole: ${dashboard.reasons.join("; ")}`;
    assert.ok(lines.includes(expected), `expected complete whole-check reasons:\n${expected}\nGot:\n${report}`);
  });
});

test("subsystemOf matches whole directory names, so dashboard is not the repository root", () => {
  assert.equal(subsystemOf("dashboard/app.tsx"), "dashboard");
  assert.equal(subsystemOf("readme.md"), null);
});

test("an agent skill change selects its lightweight check without widening, and other agent files stay within docs", () => {
  const checks = developerChecks(repoRoot);
  const skill = selectAffected(checks, [".agents/skills/list-operator-decisions/SKILL.md"], {repoRoot});
  assert.equal(skill.details.get("docs:agent-skills")?.full, true);
  assert.deepEqual([...skill.details].filter(([, detail]) => detail.full).map(([id]) => id), ["docs:agent-skills"]);
  assert.equal(skill.details.has("docs:build"), false);
  for (const [id, detail] of skill.details) {
    if (id === "docs:agent-skills") continue;
    assert.equal(detail.full, false, `${id} must narrow to the reached test files`);
  }
  assert.deepEqual(skill.widened, []);
  assert.deepEqual(skill.unowned, []);
  const otherAgentFile = selectAffected(checks, [".agents/other.md"], {repoRoot});
  assert.ok([...otherAgentFile.details.values()].every((detail) => !detail.full));
  assert.equal(otherAgentFile.details.has("dashboard:test"), false);
  assert.deepEqual(otherAgentFile.widened, []);
  assert.equal(subsystemOf(".agents/skills/list-operator-decisions/SKILL.md"), "docs");
});

test("every input of the agent-skills check selects it", () => {
  const checks = developerChecks(repoRoot);
  for (const file of [
    ".agents/skills/pr/agents/openai.yaml",
    "sandboxes/shared/skills/run-project/SKILL.md",
    "app-template/skills.json",
    "app-template/skills-starter/AGENTS.md",
    "docs/agents/triage-labels.md",
  ]) {
    const plan = selectAffected(checks, [file], {repoRoot});
    assert.equal(plan.details.get("docs:agent-skills")?.full, true, `${file} must select docs:agent-skills`);
  }
});

test("the real registry isolates dashboard, docs, backend and script changes", () => {
  const checks = developerChecks(repoRoot);
  const dashboard = selectAffected(checks, ["dashboard/apps/web/app/page.tsx"], {repoRoot});
  assert.equal(dashboard.details.get("dashboard:test")?.full, true);
  assert.equal(dashboard.details.get("dashboard:typecheck")?.full, true);
  assert.equal(dashboard.details.get("dashboard:build")?.full, true);
  const dashboardPython = dashboard.details.get("sandboxes:pytest");
  assert.ok(dashboardPython && !dashboardPython.full && dashboardPython.tests.length < 20, "dashboard change must not run the backend suite");
  assert.equal(dashboard.details.has("sandboxes:native-t3"), false);
  assert.equal(dashboard.details.has("resource-plane:test"), false);
  assert.equal(dashboard.details.has("docs:build"), false);

  const docs = selectAffected(checks, ["docs/guides/cli.md"], {repoRoot});
  assert.equal(docs.details.get("docs:build")?.full, true);
  const docsPython = docs.details.get("sandboxes:pytest");
  assert.ok(docsPython && !docsPython.full && docsPython.tests.length < 10);
  assert.equal(docs.details.has("dashboard:test"), false);

  const backend = selectAffected(checks, ["sandboxes/sandbox/docker/_client.py"], {repoRoot});
  const backendPython = backend.details.get("sandboxes:pytest");
  const backendSlow = backend.details.get("sandboxes:slow-sandbox");
  assert.ok(backendPython && !backendPython.full);
  assert.ok(backendSlow && !backendSlow.full, "the moved Docker client test narrows the slow section");
  assert.ok(backendSlow.tests.includes("sandboxes/tests/test_docker/test_client.py"), "the moved Docker client test runs in the slow section");
  assert.equal(backend.details.has("dashboard:test"), false);

  const scripts = selectAffected(checks, ["scripts/dev/python.mjs"], {repoRoot});
  const node = scripts.checks.find((check) => check.id === "scripts:node-tests");
  assert.ok(node?.selectedTests.includes("scripts/dev/python.test.mjs"));
  assert.equal(scripts.details.get("sandboxes:pytest").tests.includes("sandboxes/tests/test_dev_runner.py"), true);
  assert.equal(node.coveredByConfirmed, true);

  const shared = selectAffected(checks, ["pyproject.toml"], {repoRoot});
  for (const check of checks) assert.equal(shared.details.get(check.id)?.full, true, `${check.id} must be selected in full`);
  assert.ok(DECLARED_READS.every((item) => fs.existsSync(path.join(repoRoot, item.test))), "declared tests must exist");
});

test("the real registry owns the Secrets Store API package: its suite runs in full and nothing widens", () => {
  const checks = developerChecks(repoRoot);
  const file = "secrets-stack/store-api/secrets_store_api/_store.py";
  assert.ok(fs.existsSync(path.join(repoRoot, file)), `${file} must exist`);
  assert.equal(subsystemOf(file), "secrets-stack", "the package must be owned by the secrets-stack subsystem");
  const plan = selectAffected(checks, [file], {repoRoot});
  assert.equal(plan.details.get("secrets-store-api:test")?.full, true, "the Secrets Store API suite must run in full");
  const whole = [...plan.details].filter(([, detail]) => detail.full).map(([id]) => id);
  assert.deepEqual(whole, ["secrets-store-api:test"], "no other check runs whole for a Secrets Store API file");
  assert.deepEqual(plan.widened, [], "an owned package file must not widen selection");
  assert.deepEqual(plan.unowned, [], "an owned package file must not be unowned");
  assert.deepEqual(plan.shared, [], "a package file is not shared configuration");
});

test("repository workflow changes select the manual-dispatch trigger test without widening", () => {
  const checks = developerChecks(repoRoot);
  for (const file of [".github/workflows/docs.yml", ".github/workflows/new.yml", ".github/workflows/new.yaml"]) {
    const plan = selectAffected(checks, [file], {repoRoot});
    assert.ok(
      plan.details.get("sandboxes:pytest")?.tests.includes("sandboxes/tests/test_github_workflows.py"),
      `${file} must select sandboxes/tests/test_github_workflows.py`,
    );
    assert.deepEqual(plan.widened, [], `${file} must not widen selection`);
  }
});

test("every shared root policy doc is docs-owned, selects docs:build whole and never widens", () => {
  const checks = developerChecks(repoRoot);
  for (const file of SHARED_ROOT_DOCS) {
    const plan = selectAffected(checks, [file], {repoRoot});
    assert.equal(subsystemOf(file), "docs", `${file} must be docs-owned`);
    assert.equal(plan.details.get("docs:build")?.full, true, `${file} must select docs:build in full`);
    assert.equal(plan.details.has("docs:agent-skills"), false, `${file} must not select docs:agent-skills`);
    assert.deepEqual(plan.widened, [], `${file} must not widen selection`);
    assert.deepEqual(plan.unowned, [], `${file} must not be unowned`);
    assert.deepEqual(plan.shared, [], `${file} must not be shared configuration`);
    const whole = [...plan.details].filter(([, detail]) => detail.full).map(([id]) => id);
    assert.deepEqual(whole, ["docs:build"], `${file} must select only docs:build in full`);
    for (const [id, detail] of plan.details) {
      if (id === "docs:build") continue;
      assert.equal(detail.full, false, `${file} must not select ${id} in full`);
    }
  }
  const testing = selectAffected(checks, ["testing.md"], {repoRoot});
  const pytest = testing.details.get("sandboxes:pytest");
  if (pytest) assert.equal(pytest.full, false, "tests that read testing.md must stay narrowed");
});

test("a system-map edit is docs-owned and narrows to the System Map contract and standards tests", () => {
  const checks = developerChecks(repoRoot);
  // Non-quoted paths keep these tests out of the reference graph, so a map edit does not select scripts:node-tests.
  const mapRoot = ["system", "map"].join("-") + "/";
  const reachedTests = [
    `sandboxes/tests/test_system_map.py`,
    `sandboxes/tests/test_documentation_contracts.py`,
    `sandboxes/tests/test_standards.py`,
  ];
  for (const file of [`${mapRoot}entry-points.yaml`, `${mapRoot}new-section.yaml`]) {
    const plan = selectAffected(checks, [file], {repoRoot});
    assert.equal(subsystemOf(file), "docs", `${file} must be docs-owned`);
    assert.deepEqual(plan.widened, [], `${file} must not widen selection`);
    assert.deepEqual(plan.unowned, [], `${file} must not be unowned`);
    assert.deepEqual(plan.shared, [], `${file} must not be shared configuration`);
    const selectedIds = [...plan.details.keys()];
    assert.ok(selectedIds.includes("sandboxes:pytest"), `${file} must select the sandbox suite`);
    assert.deepEqual(selectedIds.filter((id) => !id.startsWith("sandboxes:")), [], `${file} must select only sandbox checks`);
    const pytest = plan.details.get("sandboxes:pytest");
    assert.equal(pytest.full, false, `${file} must narrow the sandbox suite`);
    for (const test of reachedTests) {
      assert.ok(pytest.tests.includes(test), `${file} must reach ${test}`);
    }
    // The System Map fixer test reads the map too. It is a regular guard (REGULAR_GUARDS, ADR 0187 amendment 2026-12-28), so a
    // map edit reaches it in the regular suite and selects no slow test. The path is joined so this file names no Python test
    // as a literal: a literal would make this Node test a dependent.
    const fixer = ["sandboxes", "tests", "test_system_map_fixer.py"].join("/");
    assert.ok(pytest.tests.includes(fixer), `${file} must reach the regular fixer test`);
    assert.equal(plan.details.has("sandboxes:slow-sandbox"), false, `${file} must select no slow test`);
    for (const id of [
      "docs:build",
      "docs:agent-skills",
      "dashboard:test",
      "resource-plane:test",
      "app-template:packages",
      "app-template:integration",
    ]) {
      assert.equal(plan.details.has(id), false, `${file} must not select ${id}`);
    }
  }
});

test("the slow sandbox marker leaves the regular suite while age_passphrase stays regular", () => {
  const checks = developerChecks(repoRoot);
  const moved = selectAffected(checks, ["sandboxes/tests/test_drive_backup/test_service.py"], {repoRoot});
  assert.ok(moved.details.get("sandboxes:slow-sandbox").tests.includes("sandboxes/tests/test_drive_backup/test_service.py"), "a marked file runs in the slow section");
  assert.equal(moved.details.get("sandboxes:slow-sandbox").full, false, "the slow section is narrowed to the reached marked files");
  const movedRegular = moved.details.get("sandboxes:pytest");
  assert.equal(movedRegular.full, false);
  assert.ok(!movedRegular.tests.includes("sandboxes/tests/test_drive_backup/test_service.py"), "a marked file must not run in the regular suite");
  assert.deepEqual(moved.widened, []);
  const age = selectAffected(checks, ["sandboxes/tests/test_age_passphrase.py"], {repoRoot});
  assert.ok(age.details.get("sandboxes:pytest").tests.includes("sandboxes/tests/test_age_passphrase.py"));
  assert.ok(!(age.details.get("sandboxes:slow-sandbox")?.tests ?? []).includes("sandboxes/tests/test_age_passphrase.py"), "the age guard is never on demand");
  assert.deepEqual(age.widened, []);
});

test("a production change reaches a moved test in the slow section and its regular neighbour in the regular suite, never both", () => {
  withRepo({
    "sandboxes/sandbox/helper.py": "VALUE = 1\n",
    "sandboxes/tests/test_plain.py": "from sandbox.helper import VALUE\ndef test_plain():\n    assert VALUE == 1\n",
    "sandboxes/tests/test_moved.py": "import pytest\nfrom sandbox.helper import VALUE\npytestmark = pytest.mark.slow_sandbox\ndef test_moved():\n    assert VALUE == 1\n",
  }, (root, files) => {
    const plan = selectAffected(syntheticChecks(root), ["sandboxes/sandbox/helper.py"], {repoRoot: root, allFiles: files, declaredReads});
    assert.deepEqual(plan.details.get("sandboxes:pytest").tests, ["sandboxes/tests/test_plain.py"]);
    assert.deepEqual(plan.details.get("sandboxes:slow-sandbox").tests, ["sandboxes/tests/test_moved.py"]);
    assert.equal(plan.details.get("sandboxes:slow-sandbox").full, false, "a marked test narrows its section rather than running it whole");
    assert.deepEqual(plan.widened, [], "a reached test prevents widening");
  });
});

test("a change to a production module reached by moved drive backup tests selects them in the slow section, narrowed and unwidened", () => {
  const checks = developerChecks(repoRoot);
  const plan = selectAffected(checks, ["sandboxes/sandbox/drive_backup/_crypto.py"], {repoRoot});
  const slow = plan.details.get("sandboxes:slow-sandbox");
  assert.equal(slow.full, false, "the moved tests narrow the slow section");
  assert.ok(slow.tests.includes("sandboxes/tests/test_drive_backup/test_crypto.py"), "the moved crypto test runs in the slow section");
  assert.ok(!plan.details.get("sandboxes:pytest").tests.includes("sandboxes/tests/test_drive_backup/test_crypto.py"), "the moved crypto test must not run in the regular suite");
  assert.deepEqual(plan.widened, [], "reached tests prevent subsystem widening");
});

test("an age_passphrase change keeps its regular guard in the regular suite while its moved consumers run on demand", () => {
  const checks = developerChecks(repoRoot);
  const plan = selectAffected(checks, ["sandboxes/sandbox/age_passphrase.py"], {repoRoot});
  assert.ok(plan.details.get("sandboxes:pytest").tests.includes("sandboxes/tests/test_age_passphrase.py"), "the age guard runs in the regular suite");
  assert.ok(plan.details.get("sandboxes:slow-sandbox").tests.includes("sandboxes/tests/test_drive_backup/test_crypto.py"), "a moved consumer runs in the slow section");
  assert.ok(!plan.details.get("sandboxes:slow-sandbox").tests.includes("sandboxes/tests/test_age_passphrase.py"), "the age guard is never on demand");
  assert.deepEqual(plan.widened, []);
});

test("production directory literals do not fan out, while test/support files still name directories", () => {
  const files = {
    "sandboxes/scripts/setup.sh": "#!/bin/sh\n",
    "sandboxes/shared/image/_paths.py": 'from pathlib import Path\nREPO = Path(__file__).resolve().parents[2]\nSCRIPTS = REPO / "scripts"\n',
    "sandboxes/shared/image/_scan.py": 'from pathlib import Path\nREPO = Path(__file__).resolve().parents[2]\nSCRIPTS = REPO / "scripts"\nFOUND = list(SCRIPTS.rglob("*"))\n',
    "sandboxes/shared/image/_exact.py": 'from pathlib import Path\nREPO = Path(__file__).resolve().parents[2]\nSETUP = REPO / "scripts" / "setup.sh"\n',
    "sandboxes/shared/image/__init__.py": "from ._paths import SCRIPTS\n",
    "sandboxes/tests/test_image_consumer.py": "from shared.image import SCRIPTS\n",
    "sandboxes/tests/test_scan_consumer.py": "from shared.image import _scan\n",
    "sandboxes/tests/test_exact_consumer.py": "from shared.image._exact import SETUP\n",
    "sandboxes/tests/test_tree_sweep.py": 'from pathlib import Path\nROOT = Path(__file__).resolve().parents[2]\nSCRIPTS = ROOT / "sandboxes/scripts"\n',
  };
  withRepo(files, (root, all) => {
    const checks = syntheticChecks(root);
    const plan = selectAffected(checks, ["sandboxes/scripts/setup.sh"], {
      repoRoot: root,
      allFiles: all,
      declaredReads: [],
      explicitDependencies: [],
    });
    const tests = plan.details.get("sandboxes:pytest").tests;
    assert.ok(tests.includes("sandboxes/tests/test_tree_sweep.py"), "a test-side directory literal still reaches its files");
    assert.ok(tests.includes("sandboxes/tests/test_exact_consumer.py"), "a production exact file literal still reaches its consumer");
    assert.ok(!tests.includes("sandboxes/tests/test_image_consumer.py"), "a production directory literal must not fan out through its package");
    assert.ok(!tests.includes("sandboxes/tests/test_scan_consumer.py"), "a production directory scan must not fan out through its package");
    assert.deepEqual(plan.widened, []);
  });
});

test("explicit exact-path dependencies are specific scanned dependencies and do not widen", () => {
  const files = {
    "sandboxes/scripts/setup.sh": "#!/bin/sh\n",
    "sandboxes/tests/test_setup_reader.py": "def test_setup_reader(): pass\n",
    "sandboxes/tests/test_unrelated.py": "def test_unrelated(): pass\n",
  };
  withRepo(files, (root, all) => {
    const checks = syntheticChecks(root);
    const plan = selectAffected(checks, ["sandboxes/scripts/setup.sh"], {
      repoRoot: root,
      allFiles: all,
      declaredReads: [],
      explicitDependencies: [{test: "sandboxes/tests/test_setup_reader.py", paths: ["sandboxes/scripts/setup.sh"]}],
    });
    assert.deepEqual(plan.details.get("sandboxes:pytest").tests, ["sandboxes/tests/test_setup_reader.py"]);
    assert.match(
      plan.details.get("sandboxes:pytest").testReasons.get("sandboxes/tests/test_setup_reader.py"),
      /sandboxes\/scripts\/setup\.sh -> sandboxes\/tests\/test_setup_reader\.py/,
    );
    assert.deepEqual(plan.widened, []);
  });
});

test("whole-directory and glob declared reads never count as specific dependencies", () => {
  const files = {
    "sandboxes/scripts/setup.sh": "#!/bin/sh\n",
    "sandboxes/tests/test_declared_dir.py": "def test_declared_dir(): pass\n",
  };
  withRepo(files, (root, all) => {
    const checks = syntheticChecks(root);
    for (const reads of [["sandboxes/scripts/"], ["sandboxes/**/*.sh"]]) {
      const plan = selectAffected(checks, ["sandboxes/scripts/setup.sh"], {
        repoRoot: root,
        allFiles: all,
        declaredReads: [{test: "sandboxes/tests/test_declared_dir.py", reads}],
        explicitDependencies: [],
      });
      const detail = plan.details.get("sandboxes:pytest");
      assert.deepEqual(plan.widened.map((item) => item.scope), ["sandboxes"], `${reads} must not suppress widening`);
      assert.equal(detail.full, true, `${reads} extends selection only by widening`);
      assert.equal(plan.details.get("sandboxes:native-t3").full, true);
    }
  });
});

test("the real setup selection preserves genuine image/startup tests without shared.image fan-out", () => {
  const checks = developerChecks(repoRoot);
  const changed = ["sandboxes/scripts/setup.sh"];
  const plan = selectAffected(checks, changed, {repoRoot});
  const regular = plan.details.get("sandboxes:pytest");
  const slow = plan.details.get("sandboxes:slow-sandbox");
  assert.equal(regular.full, false);
  assert.equal(slow.full, false);
  const selected = [...regular.tests, ...slow.tests];
  for (const test of [
    "sandboxes/tests/test_sandbox/test_t3_startup.py",
    "sandboxes/tests/test_sandbox/test_claude_runtime.py",
    "sandboxes/tests/test_openshell/test_image.py",
    "sandboxes/tests/test_sandbox/test_startup_git_identity.py",
    "sandboxes/tests/test_sandbox/test_startup_stages.py",
    "sandboxes/tests/test_sandbox/test_image_tools.py",
  ]) {
    assert.ok(selected.includes(test), `setup.sh must select ${test}`);
  }
  for (const test of [
    "sandboxes/tests/test_billing.py",
    "sandboxes/tests/test_age_passphrase.py",
    "sandboxes/tests/test_apps/test_models.py",
    "sandboxes/tests/test_host_config/test_hc_launch.py",
  ]) {
    assert.ok(!selected.includes(test), `unrelated shared.image consumer ${test} must not be selected`);
  }
  assert.deepEqual(plan.widened, []);
  assert.deepEqual(plan.unowned, []);
  assert.deepEqual(plan.shared, []);
  const lines = describeAffectedSelection(changed, "origin/main", plan, plan.checks.filter((check) => plan.details.has(check.id)), checks);
  const report = lines.join("\n");
  assert.doesNotMatch(report, /\(\+\d+ more/);
  for (const detail of plan.details.values()) {
    for (const reason of detail.testReasons.values()) assert.ok(lines.includes(`      ${reason}`), `missing reason line: ${reason}`);
  }
});

test("the six-file PR #604 change keeps startup and image coverage with no widened, unowned or shared files", () => {
  const checks = developerChecks(repoRoot);
  const changed = [
    "docs/adr/0150-launch-options-are-declared-once.md",
    "sandboxes/scripts/setup.sh",
    "sandboxes/shared/provider_setup.py",
    "sandboxes/tests/test_provider_setup.py",
    "sandboxes/tests/test_sandbox/test_t3_startup.py",
    "sandboxes/tests/test_sandbox/test_usage_access_writers.py",
  ];
  const plan = selectAffected(checks, changed, {repoRoot});
  assert.deepEqual(plan.widened, []);
  assert.deepEqual(plan.unowned, []);
  assert.deepEqual(plan.shared, []);
  const regular = plan.details.get("sandboxes:pytest");
  const slow = plan.details.get("sandboxes:slow-sandbox");
  const selected = [...regular.tests, ...slow.tests];
  for (const test of [
    "sandboxes/tests/test_sandbox/test_t3_startup.py",
    "sandboxes/tests/test_sandbox/test_claude_runtime.py",
    "sandboxes/tests/test_openshell/test_image.py",
    "sandboxes/tests/test_provider_setup.py",
    "sandboxes/tests/test_sandbox/test_usage_access_writers.py",
  ]) {
    assert.ok(selected.includes(test), `${test} must stay selected`);
  }
  assert.ok(!regular.tests.includes("sandboxes/tests/test_billing.py"));
  assert.ok(!regular.tests.includes("sandboxes/tests/test_age_passphrase.py"));
  const whole = [...plan.details].filter(([, detail]) => detail.full).map(([id]) => id);
  assert.deepEqual(whole, ["docs:build"], "only the docs build runs whole for the ADR change");
});


test("a check-runner test narrows affected tests instead of selecting every check", () => {
  const checks = developerChecks(repoRoot);
  const file = "scripts/check-tests/selection.test.mjs";
  const plan = selectAffected(checks, [file], {repoRoot});
  assert.deepEqual(plan.shared, []);
  assert.deepEqual(plan.widened, []);
  assert.ok(plan.details.get("scripts:node-tests")?.tests.includes(file), "the moved test must narrow scripts:node-tests to itself");
  assert.equal(plan.details.get("scripts:node-tests").full, false);
  assert.equal([...plan.details.values()].some((detail) => detail.full), false, "no check may run whole for a check-runner test change");
  assert.ok(plan.selected.size < checks.length, "a check-runner test must not select every check");
});

test("production check-runner files still select every check", () => {
  const checks = developerChecks(repoRoot);
  const file = "scripts/checks/selection.mjs";
  const plan = selectAffected(checks, [file], {repoRoot});
  assert.deepEqual(plan.shared, [file]);
  for (const check of checks) assert.equal(plan.details.get(check.id)?.full, true, `${check.id} must run in full for ${file}`);
});

test("declared static no-check paths select nothing and report as unowned", () => {
  const checks = developerChecks(repoRoot);
  const noCheckFiles = repositoryFiles(repoRoot).filter(isNoCheckPath);
  assert.ok(noCheckFiles.length > 0, "expected declared static no-check files");
  const staticFiles = noCheckFiles.slice(0, 3);
  const staticPlan = selectAffected(checks, staticFiles, {repoRoot});
  assert.deepEqual(staticPlan.shared, []);
  assert.deepEqual(staticPlan.widened, []);
  assert.equal(staticPlan.details.size, 0);
  assert.deepEqual(staticPlan.unowned, [...staticFiles].sort());
});

test("no declared static no-check path has a specific test dependency", () => {
  const checks = developerChecks(repoRoot);
  const files = repositoryFiles(repoRoot);
  const graph = buildReferenceGraph({repoRoot, files, explicitDependencies: EXPLICIT_DEPENDENCIES});
  const suites = buildTestSuites({repoRoot, files, checks});
  const noCheckFiles = files.filter(isNoCheckPath);
  assert.ok(noCheckFiles.length > 0, "expected declared static no-check files");
  for (const file of noCheckFiles) {
    const tests = [...graph.specificReachFrom(file).reached].filter((candidate) => suites.checksByTest.has(candidate));
    assert.deepEqual(tests, [], `${file} is declared no-check but specific tests depend on it: ${tests.join(", ")}`);
  }
});

test("static files read by tests select those tests without widening", () => {
  const checks = developerChecks(repoRoot);
  // Joined names keep this file from becoming a path-literal dependent of the tests it names.
  const landingTest = ["scripts", "landing", "landing.test.mjs"].join("/");
  const docsContractTest = ["sandboxes", "tests", "test_documentation_contracts.py"].join("/");
  for (const [file, checkId, testFile] of [
    ["landing/index.html", "scripts:node-tests", landingTest],
    ["landing/styles.css", "scripts:node-tests", landingTest],
    ["landing/favicon.svg", "scripts:node-tests", landingTest],
    ["VISION.md", "sandboxes:pytest", docsContractTest],
    ["installer/README.md", "sandboxes:pytest", docsContractTest],
  ]) {
    const plan = selectAffected(checks, [file], {repoRoot});
    assert.deepEqual(plan.shared, []);
    assert.deepEqual(plan.widened, []);
    assert.ok(plan.details.get(checkId)?.tests.includes(testFile), `${file} must select ${testFile}`);
    assert.equal(plan.details.get(checkId).full, false);
    assert.equal([...plan.details.values()].some((detail) => detail.full), false, `${file} must not run any check whole`);
  }
});

test("a synthetic declared no-check path selects nothing while an unknown unowned code file widens to every check", () => {
  const files = {
    ...syntheticFiles,
    ".github/pr-assets/demo.png": "png",
    ".github/ISSUE_TEMPLATE/absorption-proposal.md": "template",
    "loose-area/widget.js": "export {}\n",
  };
  withRepo(files, (root, all) => {
    const checks = syntheticChecks(root);
    const staticPlan = selectAffected(checks, [".github/pr-assets/demo.png"], {repoRoot: root, allFiles: all, declaredReads});
    assert.deepEqual(staticPlan.widened, []);
    assert.equal(staticPlan.details.size, 0);
    assert.deepEqual(staticPlan.unowned, [".github/pr-assets/demo.png"]);
    const templatePlan = selectAffected(checks, [".github/ISSUE_TEMPLATE/absorption-proposal.md"], {repoRoot: root, allFiles: all, declaredReads});
    assert.deepEqual(templatePlan.widened.map((item) => item.scope), ["every check"]);
    const unknown = selectAffected(checks, ["loose-area/widget.js"], {repoRoot: root, allFiles: all, declaredReads});
    assert.deepEqual(unknown.widened.map((item) => item.scope), ["every check"]);
    for (const check of checks) assert.equal(unknown.details.get(check.id)?.full, true, `${check.id} must widen`);
  });
});
