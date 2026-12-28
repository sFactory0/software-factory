// Installer contract tests for the Local Factory launcher (installer/install.sh).
// No Docker daemon, network, or root: every Docker call goes through a PATH shim and every run uses
// a temporary HOME/XDG tree. Subprocess environments are built from scratch, so operator settings
// cannot leak in. One optional check validates the checked-in Compose file with the Compose CLI.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const INSTALLER = path.join(REPO_ROOT, "installer", "install.sh");
const COMPOSE = path.join(REPO_ROOT, "installer", "docker-compose.local.yml");
const LINUX_ONLY = { skip: process.platform !== "linux" && "Linux only" };
const SYSTEM_PATH = ["/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"].join(path.delimiter);

function createSandbox() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "sf-installer-"));
  const dirs = {
    root,
    home: path.join(root, "home"),
    xdgData: path.join(root, "xdg-data"),
    xdgConfig: path.join(root, "xdg-config"),
    xdgBin: path.join(root, "xdg-bin"),
    shim: path.join(root, "shim"),
    tmp: path.join(root, "tmp"),
  };
  dirs.app = path.join(dirs.xdgData, "software-factory");
  dirs.data = path.join(dirs.home, ".software-factory");
  dirs.envFile = path.join(dirs.app, ".env");
  dirs.loginFile = path.join(dirs.data, "login.env");
  for (const dir of [dirs.home, dirs.xdgData, dirs.xdgConfig, dirs.xdgBin, dirs.shim, dirs.tmp]) {
    fs.mkdirSync(dir, { recursive: true });
  }
  // Exercise the Linux x86_64 path regardless of the machine running the tests; the refusal test
  // replaces this shim with aarch64.
  writeShim(dirs, "uname", 'case "$1" in\n-m) echo x86_64 ;;\n-s) echo Linux ;;\n*) echo Linux ;;\nesac');
  return dirs;
}

function writeShim(dirs, name, body) {
  const file = path.join(dirs.shim, name);
  fs.writeFileSync(file, `#!/bin/sh\n${body}\n`);
  fs.chmodSync(file, 0o755);
}

function shQuote(value) {
  return `'${value.replaceAll("'", "'\\''")}'`;
}

/** A Docker CLI double that records argv and can fail `compose version` or `info`. */
function fakeDocker(dirs, { composeVersion = 0, info = 0 } = {}) {
  const log = path.join(dirs.root, "docker.log");
  writeShim(
    dirs,
    "docker",
    [
      `printf '%s\\n' "$*" >> ${shQuote(log)}`,
      'if [ "$1" = "compose" ] && [ "$2" = "version" ]; then',
      `  exit ${composeVersion}`,
      "fi",
      'if [ "$1" = "info" ]; then',
      `  exit ${info}`,
      "fi",
      "exit 0",
    ].join("\n"),
  );
  return log;
}

function baseEnv(dirs, extra = {}) {
  return {
    PATH: [dirs.shim, SYSTEM_PATH].join(path.delimiter),
    HOME: dirs.home,
    XDG_DATA_HOME: dirs.xdgData,
    XDG_CONFIG_HOME: dirs.xdgConfig,
    XDG_BIN_HOME: dirs.xdgBin,
    TMPDIR: dirs.tmp,
    LANG: "C",
    LC_ALL: "C",
    FACTORY_NO_OPEN: "1",
    ...extra,
  };
}

function run(dirs, args, extra = {}) {
  return spawnSync("bash", [INSTALLER, ...args], {
    env: baseEnv(dirs, extra),
    encoding: "utf8",
    timeout: 30_000,
  });
}

function combined(result) {
  return `${result.stdout ?? ""}${result.stderr ?? ""}`;
}

function embeddedCompose(installerSource) {
  const match = installerSource.match(/<<'COMPOSE_YAML'\n([\s\S]*?)\nCOMPOSE_YAML\n/);
  assert.ok(match, "expected an embedded COMPOSE_YAML heredoc");
  return `${match[1]}\n`;
}

function composeServiceBlock(compose, service) {
  const lines = compose.split("\n");
  const start = lines.indexOf(`  ${service}:`);
  assert.notEqual(start, -1, `expected a ${service} service`);
  const rest = lines.slice(start + 1);
  const end = rest.findIndex((line) => /^  \S/.test(line));
  return (end === -1 ? rest : rest.slice(0, end)).join("\n");
}

function serviceEnvironment(compose, service) {
  const lines = composeServiceBlock(compose, service).split("\n");
  const start = lines.indexOf("    environment:");
  assert.notEqual(start, -1, `${service} must declare an environment mapping`);
  const environment = {};
  for (const line of lines.slice(start + 1)) {
    if (!line.startsWith("      ")) break;
    if (line.trimStart().startsWith("#")) continue;
    const match = line.match(/^      ([A-Za-z_][A-Za-z0-9_]*):\s*(.+?)\s*$/);
    assert.ok(match, `unexpected ${service} environment line: ${line}`);
    environment[match[1]] = match[2].replace(/^"(.*)"$/, "$1");
  }
  return environment;
}

function passwordFrom(file) {
  const line = fs.readFileSync(file, "utf8").split("\n").find((entry) => entry.startsWith("WEB_UI_PASSWORD="));
  assert.ok(line, `expected WEB_UI_PASSWORD in ${file}`);
  return line.slice("WEB_UI_PASSWORD=".length);
}

function withSandbox(fn) {
  const dirs = createSandbox();
  const savedEnv = { ...process.env };
  try {
    return fn(dirs);
  } finally {
    for (const key of Object.keys(process.env)) {
      if (!(key in savedEnv)) delete process.env[key];
    }
    Object.assign(process.env, savedEnv);
    fs.rmSync(dirs.root, { recursive: true, force: true });
  }
}

test("installer script parses with bash -n", () => {
  const result = spawnSync("bash", ["-n", INSTALLER], { encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr);
});

test("the embedded Compose file matches the checked-in copy", () => {
  const source = fs.readFileSync(INSTALLER, "utf8");
  assert.equal(embeddedCompose(source), fs.readFileSync(COMPOSE, "utf8"));
});

test("the Local Factory Compose services declare an explicit live instance role", () => {
  const composeCopies = {
    "checked-in": fs.readFileSync(COMPOSE, "utf8"),
    embedded: embeddedCompose(fs.readFileSync(INSTALLER, "utf8")),
  };
  for (const [label, compose] of Object.entries(composeCopies)) {
    const backendRole = serviceEnvironment(compose, "factory-backend").FACTORY_INSTANCE_ROLE;
    const webRole = serviceEnvironment(compose, "web").FACTORY_INSTANCE_ROLE;
    assert.equal(backendRole, "live", `${label} factory-backend role`);
    assert.equal(webRole, "live", `${label} web role`);
    assert.equal(webRole, backendRole, `${label} web role must match factory-backend`);
  }
});

test("help and version work without Docker", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    const log = fakeDocker(dirs, { composeVersion: 1, info: 1 });
    const help = run(dirs, ["help"]);
    assert.equal(help.status, 0, combined(help));
    for (const command of ["install", "upgrade", "tunnel", "autostart", "uninstall"]) {
      assert.ok(help.stdout.includes(command), `help should mention ${command}`);
    }
    const version = run(dirs, ["version"]);
    assert.equal(version.status, 0, combined(version));
    assert.match(version.stdout, /installer \d+\.\d+\.\d+/);
    assert.equal(fs.existsSync(log), false, "help and version must not call Docker");
  });
});

test("install --dry-run writes 0600 files, 0700 directories, and reuses the password", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    const log = fakeDocker(dirs, { composeVersion: 1, info: 1 });
    const first = run(dirs, ["install", "--dry-run"]);
    assert.equal(first.status, 0, combined(first));
    assert.ok(first.stdout.includes(dirs.app), "dry run prints the app dir");
    assert.ok(first.stdout.includes(dirs.data), "dry run prints the data dir");
    assert.ok(first.stdout.includes("docker compose"), "dry run prints the compose command");

    assert.equal(fs.statSync(dirs.app).mode & 0o777, 0o700);
    assert.equal(fs.statSync(dirs.data).mode & 0o777, 0o700);
    assert.equal(fs.statSync(path.join(dirs.data, "data")).mode & 0o777, 0o700);
    assert.equal(fs.statSync(dirs.envFile).mode & 0o777, 0o600);
    assert.equal(fs.statSync(dirs.loginFile).mode & 0o777, 0o600);

    const password = passwordFrom(dirs.loginFile);
    assert.match(password, /^[A-Za-z0-9]{24}$/);
    const envText = fs.readFileSync(dirs.envFile, "utf8");
    assert.match(envText, /^WEB_UI_USERNAME=operator$/m);
    assert.ok(envText.includes(`WEB_UI_PASSWORD=${password}`));
    assert.ok(envText.includes(`FACTORY_DATA_DIR=${dirs.data}`));
    assert.equal(fs.existsSync(log), false, "dry run must not call Docker");

    const second = run(dirs, ["install", "--dry-run"]);
    assert.equal(second.status, 0, combined(second));
    assert.equal(passwordFrom(dirs.loginFile), password, "the generated password is reused");
    assert.ok(fs.readFileSync(dirs.envFile, "utf8").includes(`WEB_UI_PASSWORD=${password}`));
  });
});

test("install --skip-pull runs compose up without pulling, and the default still pulls", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    const log = fakeDocker(dirs);
    writeShim(dirs, "curl", "exit 0");
    const localImages = {
      FACTORY_VERSION: "test",
      FACTORY_BACKEND_IMAGE: "sf-local-backend:test",
      DASHBOARD_WEB_IMAGE: "sf-local-dashboard:test",
      FACTORY_DASHBOARD_PORT: "3100",
      FACTORY_BACKEND_PORT: "8100",
    };

    const skipped = run(dirs, ["install", "--skip-pull", "--no-open"], localImages);
    assert.equal(skipped.status, 0, combined(skipped));
    assert.match(skipped.stdout, /Skipping image pull/);
    let dockerCalls = fs.readFileSync(log, "utf8");
    assert.ok(!dockerCalls.includes(" pull"), "install --skip-pull must not call compose pull");
    assert.match(dockerCalls, / up -d/);
    assert.ok(fs.readFileSync(dirs.envFile, "utf8").includes("FACTORY_BACKEND_IMAGE=sf-local-backend:test"));

    const normal = run(dirs, ["install", "--no-open"], localImages);
    assert.equal(normal.status, 0, combined(normal));
    dockerCalls = fs.readFileSync(log, "utf8");
    assert.ok(dockerCalls.includes(" pull"), "a normal install still pulls");

    fs.rmSync(log, { force: true });
    const skippedByEnv = run(dirs, ["install", "--no-open"], { ...localImages, FACTORY_SKIP_PULL: "1" });
    assert.equal(skippedByEnv.status, 0, combined(skippedByEnv));
    assert.match(skippedByEnv.stdout, /Skipping image pull/);
    assert.ok(!fs.readFileSync(log, "utf8").includes(" pull"), "FACTORY_SKIP_PULL=1 must not call compose pull");
  });
});

test("open --no-open prints the URL and unknown options are rejected", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs);
    writeShim(dirs, "xdg-open", "exit 0");
    const opened = run(dirs, ["open", "--no-open"], { DISPLAY: ":99", FACTORY_NO_OPEN: "0" });
    assert.equal(opened.status, 0, combined(opened));
    assert.match(opened.stdout, /Open http:\/\/127\.0\.0\.1:3000\/setup to finish setup\./);
    assert.ok(!opened.stdout.includes("Opening "), "open --no-open must not launch a browser");

    const unknown = run(dirs, ["open", "--bogus"]);
    assert.notEqual(unknown.status, 0);
    assert.match(combined(unknown), /Unknown open option '--bogus'/);
  });
});

test("a non-x86_64 machine is refused with a clear message", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    writeShim(dirs, "uname", 'case "$1" in\n-m) echo aarch64 ;;\n-s) echo Linux ;;\n*) echo Linux ;;\nesac');
    const result = run(dirs, ["install", "--dry-run"]);
    assert.notEqual(result.status, 0);
    assert.match(combined(result), /Linux x86_64 only/);
    assert.match(combined(result), /aarch64/);
    assert.equal(fs.existsSync(dirs.envFile), false, "a refused install writes no env file");
  });
});

test("a missing Compose v2 plugin fails with an actionable message", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { composeVersion: 1 });
    const result = run(dirs, ["install"]);
    assert.notEqual(result.status, 0);
    assert.match(combined(result), /Compose v2 plugin/);
    assert.equal(fs.existsSync(dirs.envFile), false);
  });
});

test("an unreachable Docker daemon fails with an actionable message", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { composeVersion: 0, info: 1 });
    const result = run(dirs, ["install"]);
    assert.notEqual(result.status, 0);
    assert.match(combined(result), /Docker daemon/);
    assert.match(combined(result), /docker info/);
    assert.equal(fs.existsSync(dirs.envFile), false);
  });
});

test("compose-config writes and validates the Local Factory Compose file", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    const log = fakeDocker(dirs, { composeVersion: 0, info: 1 });
    const result = run(dirs, ["compose-config"]);
    assert.equal(result.status, 0, combined(result));
    const output = combined(result);
    for (const expected of ["name: software-factory", "127.0.0.1:", "factory-backend", 'profiles: ["tunnel"]']) {
      assert.ok(output.includes(expected), `compose-config output should contain ${expected}`);
    }
    assert.ok(!output.includes("dbhost-network"), "the Local Factory has no external dbhost network");
    assert.ok(fs.existsSync(path.join(dirs.app, "docker-compose.yml")));
    assert.match(fs.readFileSync(log, "utf8"), /config --quiet/);
  });
});

// The checked-in artifact is what the embedded heredoc copies, but only Docker Compose can prove
// its interpolation and YAML are valid. This runs without a daemon or containers and skips when the
// Compose CLI is not installed.
const hasDockerCompose = spawnSync("docker", ["compose", "version"], { stdio: "ignore" }).status === 0;

test(
  "the checked-in Compose file passes docker compose config",
  {
    skip:
      process.platform !== "linux"
        ? "Linux only"
        : !hasDockerCompose && "docker compose is not installed",
  },
  () => {
    withSandbox((dirs) => {
      const composeFile = path.join(dirs.root, "docker-compose.local.yml");
      const envFile = path.join(dirs.root, "compose.env");
      fs.copyFileSync(COMPOSE, composeFile);
      fs.writeFileSync(
        envFile,
        [
          `FACTORY_DATA_DIR=${dirs.data}`,
          "FACTORY_VERSION=latest",
          "FACTORY_BACKEND_PORT=8000",
          "FACTORY_DASHBOARD_PORT=3000",
          "WEB_UI_USERNAME=operator",
          "WEB_UI_PASSWORD=test-only",
          "",
        ].join("\n"),
      );
      // env_file: .env resolves beside the Compose file, not through --env-file.
      fs.copyFileSync(envFile, path.join(dirs.root, ".env"));
      const result = spawnSync("docker", ["compose", "-f", composeFile, "--env-file", envFile, "config"], {
        encoding: "utf8",
        timeout: 30_000,
      });
      assert.equal(result.status, 0, result.stderr);
      assert.match(result.stdout, /name: software-factory/);
      assert.match(result.stdout, /host_ip: 127\.0\.0\.1/);
      assert.ok(!result.stdout.includes("dbhost-network"));
    });
  },
);

test("tunnel set stores an https public URL and starts the tunnel profile", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    const log = fakeDocker(dirs);
    assert.equal(run(dirs, ["install", "--dry-run"]).status, 0);
    const password = passwordFrom(dirs.loginFile);
    const result = run(dirs, [
      "tunnel",
      "set",
      "--token",
      "test-token-123",
      "--public-url",
      "https://factory.example.com",
    ]);
    assert.equal(result.status, 0, combined(result));
    const envText = fs.readFileSync(dirs.envFile, "utf8");
    assert.ok(envText.includes("CLOUDFLARE_TUNNEL_TOKEN=test-token-123"));
    assert.ok(envText.includes("FACTORY_PUBLIC_URL=https://factory.example.com"));
    assert.ok(!combined(result).includes("test-token-123"), "the tunnel token is never printed");
    assert.ok(!combined(result).includes(password), "the dashboard password is never printed");
    const dockerCalls = fs.readFileSync(log, "utf8");
    assert.match(dockerCalls, /--profile tunnel up -d --force-recreate tunnel/);
    assert.match(dockerCalls, /up -d --force-recreate --no-deps factory-backend web/);

    const cleared = run(dirs, ["tunnel", "clear"]);
    assert.equal(cleared.status, 0, combined(cleared));
    const clearedEnv = fs.readFileSync(dirs.envFile, "utf8");
    assert.ok(!clearedEnv.includes("CLOUDFLARE_TUNNEL_TOKEN="));
    assert.ok(!clearedEnv.includes("FACTORY_PUBLIC_URL="));
  });
});

test("tunnel set refuses a non-https public URL", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs);
    assert.equal(run(dirs, ["install", "--dry-run"]).status, 0);
    const result = run(dirs, [
      "tunnel",
      "set",
      "--token",
      "test-token-123",
      "--public-url",
      "http://factory.example.com",
    ]);
    assert.notEqual(result.status, 0);
    assert.match(combined(result), /https:\/\//);
    const envText = fs.readFileSync(dirs.envFile, "utf8");
    assert.ok(!envText.includes("CLOUDFLARE_TUNNEL_TOKEN="));
    assert.ok(!envText.includes("FACTORY_PUBLIC_URL="));
  });
});

test("uninstall --purge refuses without --yes and deletes nothing", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs);
    assert.equal(run(dirs, ["install", "--dry-run"]).status, 0);
    const result = run(dirs, ["uninstall", "--purge"]);
    assert.notEqual(result.status, 0);
    assert.match(combined(result), /--yes/);
    assert.ok(fs.existsSync(dirs.envFile));
    assert.ok(fs.existsSync(dirs.loginFile));
  });
});
