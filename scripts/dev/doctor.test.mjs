import assert from "node:assert/strict";
import test from "node:test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { blockingFailures, checkNode, checkPython, checkSops, checkVersioned, findExecutable, formatReport, isWsl, runDoctor, writeToolsReport } from "./doctor.mjs";
import { toolsReportPath } from "./data-dir.mjs";
import { atLeast, compareVersions, parseVersion } from "./versions.mjs";

// The Image Manifest is the one pin authority; the doctor hint repeats its OpenCode version and digest.
const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const IMAGE_MANIFEST = path.resolve(REPO_ROOT, "sandboxes/shared/image/manifest.yaml");
const IMAGE_VERSIONS = path.resolve(REPO_ROOT, "sandboxes/shared/image/_versions.py");

test("parseVersion reads the version out of real --version outputs", () => {
  assert.equal(parseVersion("codex-cli 0.171.0\n"), "0.171.0");
  assert.equal(parseVersion("2.1.332 (Claude Code)"), "2.1.332");
  assert.equal(parseVersion("git version 2.43.0"), "2.43.0");
  assert.equal(parseVersion("Python 3.12.15"), "3.12.15");
  assert.equal(parseVersion("v24.22.3"), "24.22.3");
  assert.equal(parseVersion("2.4"), "2.4.0");
  assert.equal(parseVersion("no version here"), null);
  assert.equal(parseVersion(undefined), null);
});

test("version comparison is numeric, not lexical", () => {
  assert.equal(compareVersions("3.9.0", "3.11.0"), -1);
  assert.equal(compareVersions("3.11", "3.11.0"), 0);
  assert.ok(atLeast("3.12.1", "3.11"));
  assert.ok(!atLeast("3.10.14", "3.11"));
});

test("checkVersioned: ok, pinned mismatch, missing", () => {
  const exec = (output, ok = true) => () => ({ ok, output });
  assert.deepEqual(checkVersioned({ name: "codex", tier: "provisioned", command: "c", exec: exec("codex-cli 0.171.0"), pinned: "0.171.0" }).status, "ok");
  const drift = checkVersioned({ name: "codex", tier: "provisioned", command: "c", exec: exec("codex-cli 0.150.0"), pinned: "0.171.0" });
  assert.equal(drift.status, "warn");
  assert.match(drift.detail, /pinned 0\.171\.0/);
  const missing = checkVersioned({ name: "git", tier: "required", command: "git", exec: exec("", false), hint: "Install git." });
  assert.equal(missing.status, "missing");
  assert.equal(missing.hint, "Install git.");
  assert.equal(checkVersioned({ name: "x", tier: "required", command: "x", exec: exec("hello") }).status, "warn");
});

test("checkPython and checkNode flag versions below the minimum", () => {
  assert.equal(checkPython({ command: "python3", version: "3.12.1" }).status, "ok");
  const none = checkPython(null, [{ command: "python3", version: "3.10.12" }]);
  assert.equal(none.status, "missing");
  assert.match(none.detail, /python3 3\.10\.12/);
  assert.equal(checkNode("20.11.0").status, "ok");
  assert.equal(checkNode("18.19.0").status, "missing");
});

test("checkSops maps each download outcome", () => {
  assert.equal(checkSops({ status: "present", detail: "v3.13.3, checksum verified" }).status, "ok");
  assert.match(checkSops({ status: "downloaded", detail: "v3.13.3, checksum verified" }).detail, /downloaded/);
  assert.equal(checkSops({ status: "failed", detail: "offline" }).status, "warn");
  assert.equal(checkSops({ status: "unsupported", detail: "no build" }).status, "warn");
});

test("findExecutable returns the first match in PATH order", () => {
  const exists = (file) => file === "/b/tool" || file === "/c/tool";
  assert.equal(findExecutable("tool", ["/a", "/b", "/c"], exists), "/b/tool");
  assert.equal(findExecutable("tool", ["/a"], exists), null);
});

test("isWsl reads the kernel release", () => {
  assert.equal(isWsl("linux", "5.15.167.4-microsoft-standard-WSL2"), true);
  assert.equal(isWsl("linux", "6.8.0-generic"), false);
  assert.equal(isWsl("darwin", "microsoft"), false);
});

const base = (overrides = {}) => ({
  python: { found: { command: "python3", version: "3.12.1" }, tooOld: [] },
  sops: { status: "present", detail: "v3.13.3, checksum verified" },
  repoRoot: "/nonexistent-repo",
  dirs: [],
  pinned: { "@openai/codex": "0.171.0", "@anthropic-ai/claude-code": "2.1.332" },
  platform: "linux",
  arch: "x64",
  exec: (command) => ({ ok: true, output: command.includes("claude") ? "2.1.332 (Claude Code)" : command.includes("codex") ? "codex-cli 0.171.0" : "tool 1.0.0" }),
  home: "/nonexistent-home",
  ...overrides,
});

test("runDoctor gates detected tools and passes required ones", () => {
  const results = runDoctor(base());
  const by = Object.fromEntries(results.map((r) => [r.name, r]));
  assert.equal(by.python.tier, "required");
  assert.equal(by.codex.tier, "provisioned");
  assert.equal(by.sops.tier, "provisioned");
  assert.equal(by.antigravity.tier, "detected");
  assert.equal(by.antigravity.status, "missing");
  assert.match(by.antigravity.hint, /sandboxes\/Dockerfile/);
  assert.deepEqual(blockingFailures(results), []);
});

test("the OpenCode hint installs the manifest's pinned tarball and verifies its sha512 before extracting", () => {
  const manifest = fs.readFileSync(IMAGE_MANIFEST, "utf8");
  const version = manifest.match(/^\s*opencode_version: "([^"]+)"/m)?.[1];
  const sha512 = manifest.match(/^\s*opencode_sha512: "([0-9a-f]{128})"/m)?.[1];
  assert.ok(version && sha512, "the image manifest must pin opencode_version and opencode_sha512");
  const hint = runDoctor(base()).find((r) => r.name === "opencode").hint;
  assert.ok(hint.includes(`OpenCode ${version} `), "the hint must name the pinned version");
  const download = `https://registry.npmjs.org/@opencode/cli-linux-x64/-/cli-linux-x64-${version}.tgz`;
  // _versions.py builds the Image Manifest's tarball URL from the same version; the hint must name that URL too.
  const built = fs.readFileSync(IMAGE_VERSIONS, "utf8").match(/OPENCODE_TARBALL_URL = \(\s*f"([^"{]+)\{OPENCODE_VERSION\}([^"]*)"/);
  assert.ok(built, "_versions.py must build OPENCODE_TARBALL_URL from OPENCODE_VERSION");
  assert.equal(`${built[1]}${version}${built[2]}`, download, "_versions.py must build the URL the hint names");
  const verify = `echo '${sha512}  /tmp/opencode.tgz' | sha512sum -c -`;
  const extract = "tar -xzf /tmp/opencode.tgz -C /tmp package/bin/opencode";
  const positions = [download, verify, extract, "install -D -m 0755 /tmp/package/bin/opencode ~/.opencode/bin/opencode"].map((step) => hint.indexOf(step));
  assert.ok(positions.every((position) => position >= 0), `the hint must contain each step: ${positions}`);
  assert.deepEqual([...positions].sort((a, b) => a - b), positions);
  assert.doesNotMatch(hint, /opencode\.ai|\|\s*(?:ba|z)?sh\b/, "the hint must not pipe a remote installer into a shell");
});

test("antigravity is unsupported off linux x64", () => {
  for (const [platform, arch] of [["darwin", "arm64"], ["linux", "arm64"]]) {
    const r = runDoctor(base({ platform, arch })).find((x) => x.name === "antigravity");
    assert.equal(r.status, "unsupported");
  }
});

test("a missing required tool blocks; a missing provisioned or detected tool does not", () => {
  const results = runDoctor(base({ python: { found: null, tooOld: [] }, exec: () => ({ ok: false, output: "" }) }));
  assert.deepEqual(blockingFailures(results).map((r) => r.name).sort(), ["git", "python"]);
  assert.equal(results.find((r) => r.name === "codex").status, "missing");
});

test("formatReport groups by tier and shows hints only for problems", () => {
  const text = formatReport(runDoctor(base()));
  assert.match(text, /required\n\s+\[ok {2}\] python/);
  assert.match(text, /provisioned/);
  assert.match(text, /detected/);
  assert.match(text, /\[MISS\] antigravity/);
  assert.doesNotMatch(text, /Install git/);
});

test("writeToolsReport saves each tool atomically for the Factory Backend and reports a failure instead of throwing", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "doctor-report-"));
  try {
    const results = [
      { name: "python", tier: "required", status: "ok", detail: "3.12.1" },
      { name: "opencode", tier: "detected", status: "missing", detail: "not installed", hint: "Install it.", extra: "dropped" },
    ];
    assert.equal(writeToolsReport(dir, results, new Date("2026-12-01T10:00:00Z")), true);
    const saved = JSON.parse(fs.readFileSync(toolsReportPath(dir), "utf8"));
    assert.equal(saved.generated_at, "2026-12-01T10:00:00.000Z");
    assert.deepEqual(saved.tools[1], { name: "opencode", tier: "detected", status: "missing", detail: "not installed", hint: "Install it." });
    assert.equal(saved.tools[0].hint, undefined);
    assert.deepEqual(fs.readdirSync(dir), ["tools.json"]);
    assert.equal(writeToolsReport(path.join(dir, "does", "not", "exist"), results), false);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
