// Startup "doctor" for the Local Factory: reports each tool's tier and state (ADR 0131, decision 4).
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { toolsReportPath } from "./data-dir.mjs";
import { MIN_PYTHON } from "./python.mjs";
import { atLeast, parseVersion } from "./versions.mjs";

export const MIN_NODE = "20.0";
export const TIERS = ["required", "provisioned", "detected"];

export const INSTALL_GUIDANCE = {
  antigravity:
    "Download the pinned linux-x64 CLI named in sandboxes/Dockerfile, extract it, and put `antigravity` on PATH.",
  // The pinned npm tarball and its sha512 (sandboxes/shared/image/manifest.yaml, versions.opencode_*). The doctor test
  // checks this text against the manifest; the installer script is not used (ADR 0131 decision 4, ADR 0025).
  opencode:
    "On Linux x64 with glibc and AVX2, install the pinned OpenCode 2.6.7 CLI, checking the npm tarball's sha512 before extraction: " +
    "`curl -fsSL -o /tmp/opencode.tgz https://registry.npmjs.org/@opencode/cli-linux-x64/-/cli-linux-x64-2.6.7.tgz && " +
    "echo 'e297e99b4aa662eac53d625edf47affe1c3a053b9bd2681d2e4060aae913b10c703a1fc3205d1eac9b01d2649b4fa5523094bc8bf6721e530e41502f49f6ef44  /tmp/opencode.tgz' | sha512sum -c - && " +
    "tar -xzf /tmp/opencode.tgz -C /tmp package/bin/opencode && install -D -m 0755 /tmp/package/bin/opencode ~/.opencode/bin/opencode && rm -rf /tmp/opencode.tgz /tmp/package`. " +
    "On WSL2, run these steps in the WSL Linux shell, not in Windows. " +
    "On macOS, or on a CPU without AVX2 or on musl libc, there is no verified artifact: do not run an installer script. Leave OpenCode uninstalled; its features stay gated there, and the rest of the Local Factory still runs.",
};

export function runVersion(command, args = ["--version"]) {
  const result = spawnSync(command, args, { encoding: "utf8", timeout: 20_000 });
  if (result.error || result.status !== 0) return { ok: false, output: `${result.stderr ?? ""}${result.error?.message ?? ""}` };
  return { ok: true, output: `${result.stdout}${result.stderr}` };
}

/** First executable named `name` in `dirs`, or null. */
export function findExecutable(name, dirs, exists = (file) => {
  try {
    fs.accessSync(file, fs.constants.X_OK);
    return fs.statSync(file).isFile();
  } catch {
    return false;
  }
}) {
  for (const dir of dirs) {
    const candidate = path.join(dir, name);
    if (exists(candidate)) return candidate;
  }
  return null;
}

export const pathDirs = (env = process.env) => (env.PATH ?? "").split(path.delimiter).filter(Boolean);

export function isWsl(platform = process.platform, release = os.release()) {
  return platform === "linux" && /microsoft|wsl/i.test(release);
}

const entry = (name, tier, status, detail, hint) => ({ name, tier, status, detail, ...(hint ? { hint } : {}) });

/** Version of a tool whose `--version` output we parse; `pinned` adds a mismatch warning. */
export function checkVersioned({ name, tier, command, exec = runVersion, pinned, hint }) {
  const result = exec(command);
  if (!result.ok) return entry(name, tier, "missing", "not found or does not run", hint);
  const version = parseVersion(result.output);
  if (!version) return entry(name, tier, "warn", "runs, but its version could not be read");
  if (pinned && version !== pinned) {
    return entry(name, tier, "warn", `${version} (pinned ${pinned})`, "Run `pnpm install` to restore the pinned version.");
  }
  return entry(name, tier, "ok", pinned ? `${version} (pinned)` : version);
}

export function checkPython(found, tooOld = []) {
  if (found) return entry("python", "required", "ok", `${found.version} (${found.command})`);
  const old = tooOld.length ? ` Found only ${tooOld.map((p) => `${p.command} ${p.version}`).join(", ")}.` : "";
  return entry("python", "required", "missing", `Python ${MIN_PYTHON} or newer is required.${old}`, "Install Python 3.11+ and make it available as python3.");
}

export function checkNode(version = process.versions.node) {
  return atLeast(version, MIN_NODE)
    ? entry("node", "required", "ok", version)
    : entry("node", "required", "missing", `${version} is older than ${MIN_NODE}`, "Install Node.js 20 or newer.");
}

function checkDetected({ name, binary, dirs, exec, platform, arch, extraDirs = [] }) {
  if (name === "antigravity" && !(platform === "linux" && arch === "x64")) {
    return entry(name, "detected", "unsupported", `Linux x64 only (this is ${platform} ${arch})`, "Antigravity features stay gated on this machine.");
  }
  const located = findExecutable(binary, [...dirs, ...extraDirs]);
  if (!located) {
    return entry(name, "detected", "missing", "not installed; its features are gated", INSTALL_GUIDANCE[name]);
  }
  const version = parseVersion(exec(located, ["--version"]).output);
  return entry(name, "detected", "ok", `${version ?? "found"} (${located})`);
}

export function checkSops(result) {
  switch (result.status) {
    case "present":
    case "downloaded":
      return entry("sops", "provisioned", "ok", `${result.detail}${result.status === "downloaded" ? ", downloaded" : ""}`);
    case "unsupported":
      return entry("sops", "provisioned", "warn", result.detail, "Install sops yourself and put it on PATH.");
    default:
      return entry("sops", "provisioned", "warn", `download failed: ${result.detail}`, "Central Config Store decryption stays unavailable until sops is on PATH or the download succeeds.");
  }
}

/** Runs every check. `pinned` maps package names to their pinned versions. */
export function runDoctor({ python, sops, repoRoot, dirs, pinned, platform = process.platform, arch = process.arch, exec = runVersion, home = os.homedir() }) {
  const bin = path.join(repoRoot, "node_modules", ".bin");
  return [
    checkPython(python.found, python.tooOld),
    checkNode(),
    checkVersioned({ name: "git", tier: "required", command: "git", exec, hint: "Install git." }),
    checkVersioned({ name: "codex", tier: "provisioned", command: path.join(bin, "codex"), exec, pinned: pinned["@openai/codex"], hint: "Run `pnpm install` to provision the pinned codex package." }),
    checkVersioned({ name: "claude-code", tier: "provisioned", command: path.join(bin, "claude"), exec, pinned: pinned["@anthropic-ai/claude-code"], hint: "Run `pnpm install`. If pnpm reports ignored build scripts, run `pnpm approve-builds` and allow @anthropic-ai/claude-code." }),
    checkSops(sops),
    checkDetected({ name: "antigravity", binary: "antigravity", dirs, exec, platform, arch }),
    checkDetected({ name: "opencode", binary: "opencode", dirs, exec, platform, arch, extraDirs: [path.join(home, ".opencode", "bin")] }),
  ];
}

export const blockingFailures = (results) => results.filter((r) => r.tier === "required" && r.status !== "ok");

const MARK = { ok: "ok  ", warn: "warn", missing: "MISS", unsupported: "n/a " };

export function formatReport(results) {
  const lines = ["Doctor"];
  for (const tier of TIERS) {
    lines.push(`  ${tier}`);
    for (const r of results.filter((item) => item.tier === tier)) {
      lines.push(`    [${MARK[r.status] ?? r.status}] ${r.name.padEnd(12)} ${r.detail}`);
      if (r.hint && r.status !== "ok") lines.push(`           ${r.hint}`);
    }
  }
  return lines.join("\n");
}

/**
 * Saves the report beside the Local Factory's database so the Factory Backend can serve it to the Setup Checklist
 * (ADR 0131, decision 4). It is a snapshot taken when the runner started. The write is atomic, so the backend never
 * reads half a file, and a failure only costs the checklist its tool items: it is reported, not thrown.
 */
export function writeToolsReport(dataDir, results, now = new Date()) {
  const file = toolsReportPath(dataDir);
  const temporary = `${file}.${process.pid}.tmp`;
  try {
    const tools = results.map(({ name, tier, status, detail, hint }) => ({ name, tier, status, detail, ...(hint ? { hint } : {}) }));
    fs.writeFileSync(temporary, `${JSON.stringify({ generated_at: now.toISOString(), tools }, null, 2)}\n`, { mode: 0o600 });
    fs.renameSync(temporary, file);
    return true;
  } catch {
    fs.rmSync(temporary, { force: true });
    return false;
  }
}
