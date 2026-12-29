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
  dirs.stateDir = path.join(dirs.data, "data");
  dirs.backendEnvFile = path.join(dirs.app, "backend.env");
  dirs.unitSource = path.join(dirs.app, "software-factory-backend.service");
  dirs.unitFile = path.join(dirs.xdgConfig, "systemd", "user", "software-factory-backend.service");
  dirs.releases = path.join(dirs.app, "backend", "releases");
  dirs.backendCurrent = path.join(dirs.app, "backend", "current");
  dirs.backendPrevious = path.join(dirs.app, "backend", "previous");
  // Every docker and systemctl call is appended here in the order it ran, for the ordering assertions.
  dirs.order = path.join(root, "order.log");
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

/**
 * A Docker CLI double. It records argv, reports `compose version` and `info` as configured, answers the
 * image, container and network calls the backend install makes, and fails `docker pull` for any reference
 * containing `pullFailure`. `docker cp` streams `fixtureTar`, the image's /app tree. `docker ps` lists
 * `legacyContainers`, the Docker-era backend, and `docker rm` fails when `legacyRemoveFails` is set.
 */
function fakeDocker(
  dirs,
  { composeVersion = 0, info = 0, pullFailure = "", fixtureTar = "", legacyContainers = [], legacyRemoveFails = false } = {},
) {
  const log = path.join(dirs.root, "docker.log");
  const network = path.join(dirs.root, "network.exists");
  writeShim(
    dirs,
    "docker",
    [
      `printf '%s\\n' "$*" >> ${shQuote(log)}`,
      `printf 'docker %s\\n' "$*" >> ${shQuote(dirs.order)}`,
      'if [ "$1" = "compose" ] && [ "$2" = "version" ]; then',
      `  exit ${composeVersion}`,
      "fi",
      'if [ "$1" = "info" ]; then',
      `  exit ${info}`,
      "fi",
      'if [ "$1" = "pull" ]; then',
      ...(pullFailure ? [`  case "$2" in *${shQuote(pullFailure)}*) exit 1 ;; esac`] : []),
      "  exit 0",
      "fi",
      'if [ "$1" = "image" ] && [ "$2" = "inspect" ]; then',
      '  if [ "$3" = "-f" ]; then printf \'sha256:%s\\n\' "$(printf %s "$5" | sha256sum | cut -c1-64)"; fi',
      "  exit 0",
      "fi",
      'if [ "$1" = "create" ]; then echo test-container; exit 0; fi',
      `if [ "$1" = "cp" ]; then cat ${shQuote(fixtureTar)}; exit $?; fi`,
      // One container ID per line, as `docker ps -aq` prints them.
      'if [ "$1" = "ps" ]; then',
      `  printf '%s\\n' ${legacyContainers.map(shQuote).join(" ")}`,
      "  exit 0",
      "fi",
      'if [ "$1" = "rm" ]; then',
      `  exit ${legacyRemoveFails ? 1 : 0}`,
      "fi",
      // The network file holds what `docker network inspect -f` would print for the IPAM config.
      'if [ "$1" = "network" ] && [ "$2" = "inspect" ]; then',
      `  [ -f ${shQuote(network)} ] || exit 1`,
      `  cat ${shQuote(network)}`,
      "  exit 0",
      "fi",
      'if [ "$1" = "network" ] && [ "$2" = "create" ]; then',
      `  printf '%s\\n' '172.31.250.0/24 172.31.250.1 ' > ${shQuote(network)}`,
      "  exit 0",
      "fi",
      "exit 0",
    ].join("\n"),
  );
  return log;
}

/**
 * Host tools for the backend install: python3 (version check, venv), systemctl --user, loginctl and curl.
 * The venv interpreter records its arguments and never runs pip, which would need the network.
 */
function fakeHostTools(dirs, { systemdReady = true, pythonOk = true } = {}) {
  const logs = {
    python: path.join(dirs.root, "python.log"),
    systemctl: path.join(dirs.root, "systemctl.log"),
    loginctl: path.join(dirs.root, "loginctl.log"),
    journal: path.join(dirs.root, "journalctl.log"),
    curl: path.join(dirs.root, "curl.log"),
  };
  // The installer the renderer returns: it fails when FAKE_CLI_INSTALL_FAILS is set, and otherwise writes the
  // tools tree and install.json that the real installer writes. __RELEASE__ is the release directory.
  const renderedInstaller = path.join(dirs.root, "rendered-cli-installer.sh");
  fs.writeFileSync(
    renderedInstaller,
    [
      "set -euo pipefail",
      'if [ -n "${FAKE_CLI_INSTALL_FAILS:-}" ]; then',
      "  printf '%s\\n' 'pinned host CLI download failed' >&2",
      "  exit 1",
      "fi",
      'tools="__RELEASE__/tools"',
      'mkdir -p "$tools/bin" "$tools/node/bin"',
      `printf '%s\\n' '{"schema_version": 1}' > "$tools/install.json"`,
      `printf '%s\\n' "Installed pinned host CLIs into $tools"`,
      "",
    ].join("\n"),
  );
  // The venv interpreter records its arguments and never runs pip, which would need the network. For the
  // renderer call (its code names render_install_script, and the release directory is the last argument) it
  // prints the installer for that release.
  const stub = path.join(dirs.root, "venv-python");
  fs.writeFileSync(
    stub,
    [
      "#!/bin/sh",
      `printf '%s\\n' "$*" >> ${shQuote(logs.python)}`,
      'case "$2" in',
      `  *render_install_script*) sed "s|__RELEASE__|$3|g" ${shQuote(renderedInstaller)} ;;`,
      "esac",
      "exit 0",
      "",
    ].join("\n"),
  );
  fs.chmodSync(stub, 0o755);
  writeShim(
    dirs,
    "python3",
    [
      'if [ "$1" = "-c" ]; then',
      `  exit ${pythonOk ? 0 : 1}`,
      "fi",
      'if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then',
      `  mkdir -p "$3/bin" && cp ${shQuote(stub)} "$3/bin/python" && chmod 0755 "$3/bin/python"`,
      "  exit $?",
      "fi",
      "exit 1",
    ].join("\n"),
  );
  writeShim(
    dirs,
    "systemctl",
    [
      `printf '%s\\n' "$*" >> ${shQuote(logs.systemctl)}`,
      `printf 'systemctl %s\\n' "$*" >> ${shQuote(dirs.order)}`,
      'if [ "$1" = "--user" ] && [ "$2" = "show-environment" ]; then',
      `  exit ${systemdReady ? 0 : 1}`,
      "fi",
      'if [ "$1" = "--user" ] && [ "$2" = "is-active" ]; then echo active; fi',
      "exit 0",
    ].join("\n"),
  );
  writeShim(dirs, "loginctl", `printf '%s\\n' "$*" >> ${shQuote(logs.loginctl)}\nexit 0`);
  writeShim(dirs, "journalctl", `printf '%s\\n' "$*" >> ${shQuote(logs.journal)}\nexit 0`);
  writeShim(dirs, "curl", `printf '%s\\n' "$*" >> ${shQuote(logs.curl)}\nexit 0`);
  return logs;
}

/** The backend source tree that `docker cp <container>:/app -` streams, with its locked requirements. */
function writeBackendFixture(dirs) {
  const source = path.join(dirs.root, "fixture-source");
  const files = {
    "app/requirements-host.lock": "# fixture lock\n",
    "app/sandboxes/sandbox/server.py": "app = None\n",
    "app/pyproject.toml": '[project]\nname = "fixture"\n',
  };
  for (const [relative, body] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(source, relative)), { recursive: true });
    fs.writeFileSync(path.join(source, relative), body);
  }
  const tarball = path.join(dirs.root, "backend-app.tar");
  const result = spawnSync("tar", ["-C", source, "-cf", tarball, "app"], { encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr);
  return tarball;
}

/** KEY=VALUE lines of an env file, comments skipped. */
function envValues(text) {
  const values = {};
  for (const line of text.split("\n")) {
    if (!line || line.startsWith("#")) continue;
    const at = line.indexOf("=");
    values[line.slice(0, at)] = line.slice(at + 1);
  }
  return values;
}

/** A top-level constant of install.sh, such as BACKEND_GATEWAY="172.31.250.1". */
function installerConstant(source, name) {
  const match = source.match(new RegExp(`^${name}="([^"]+)"$`, "m"));
  assert.ok(match, `expected ${name} in install.sh`);
  return match[1];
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

test("the Local Factory declares an explicit live instance role for the backend and the dashboard", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { composeVersion: 1, info: 1 });
    assert.equal(run(dirs, ["install", "--dry-run"]).status, 0);
    const backendRole = envValues(fs.readFileSync(dirs.backendEnvFile, "utf8")).FACTORY_INSTANCE_ROLE;
    assert.equal(backendRole, "live", "the backend environment role");
    const composeCopies = {
      "checked-in": fs.readFileSync(COMPOSE, "utf8"),
      embedded: embeddedCompose(fs.readFileSync(INSTALLER, "utf8")),
    };
    for (const [label, compose] of Object.entries(composeCopies)) {
      const webRole = serviceEnvironment(compose, "web").FACTORY_INSTANCE_ROLE;
      assert.equal(webRole, "live", `${label} web role`);
      assert.equal(webRole, backendRole, `${label} web role must match the backend`);
    }
  });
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

test("install --skip-pull stages the backend from the local image, and the default still pulls", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    const log = fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs) });
    const host = fakeHostTools(dirs);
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
    assert.ok(!dockerCalls.includes(" pull"), "install --skip-pull must not pull any image");
    assert.match(dockerCalls, / up -d --remove-orphans/);
    assert.ok(dockerCalls.includes("create sf-local-backend:test"), "the backend source comes from the local image");
    assert.ok(
      dockerCalls.includes("network create --driver bridge --subnet 172.31.250.0/24 --gateway 172.31.250.1 software-factory-local"),
      "the dedicated network is created with its gateway",
    );
    assert.ok(fs.readFileSync(dirs.envFile, "utf8").includes("FACTORY_BACKEND_IMAGE=sf-local-backend:test"));
    assert.ok(fs.readFileSync(host.curl, "utf8").includes("http://172.31.250.1:8100/health"), "backend health is checked at the gateway");

    const release = fs.readlinkSync(dirs.backendCurrent);
    assert.equal(path.dirname(release), dirs.releases, "current points at a staged release");
    assert.ok(fs.existsSync(path.join(release, ".complete")), "the release is marked complete after pip succeeds");
    assert.match(fs.readFileSync(host.python, "utf8"), /-m pip install --disable-pip-version-check --no-cache-dir --require-hashes -r .*requirements-host\.lock/);
    assert.equal(fs.readFileSync(dirs.unitFile, "utf8"), fs.readFileSync(dirs.unitSource, "utf8"), "the installed unit is the rendered one");
    const systemctl = fs.readFileSync(host.systemctl, "utf8");
    assert.match(systemctl, /--user daemon-reload/);
    assert.match(systemctl, /--user enable -- software-factory-backend\.service/);
    assert.match(systemctl, /--user restart -- software-factory-backend\.service/);

    const normal = run(dirs, ["install", "--no-open"], localImages);
    assert.equal(normal.status, 0, combined(normal));
    dockerCalls = fs.readFileSync(log, "utf8");
    assert.ok(dockerCalls.includes(" pull"), "a normal install still pulls the dashboard image");
    assert.ok(dockerCalls.includes("pull sf-local-backend:test"), "a normal install pulls the backend image for its source");
    assert.equal(fs.readdirSync(dirs.releases).length, 1, "a re-run of the same image reuses its completed release");

    fs.rmSync(log, { force: true });
    const skippedByEnv = run(dirs, ["install", "--no-open"], { ...localImages, FACTORY_SKIP_PULL: "1" });
    assert.equal(skippedByEnv.status, 0, combined(skippedByEnv));
    assert.match(skippedByEnv.stdout, /Skipping image pull/);
    assert.ok(!fs.readFileSync(log, "utf8").includes(" pull"), "FACTORY_SKIP_PULL=1 must not pull any image");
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
    for (const expected of ["name: software-factory", "127.0.0.1:", "software-factory-local", 'profiles: ["tunnel"]']) {
      assert.ok(output.includes(expected), `compose-config output should contain ${expected}`);
    }
    assert.ok(!/^  factory-backend:/m.test(output), "the backend is a host service, not a Compose service");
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

test("tunnel set stores an https public URL in both environments and restarts the backend", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    const log = fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs) });
    const host = fakeHostTools(dirs);
    const installed = run(dirs, ["install", "--skip-pull", "--no-open"], {
      FACTORY_VERSION: "test",
      FACTORY_BACKEND_IMAGE: "sf-local-backend:test",
      DASHBOARD_WEB_IMAGE: "sf-local-dashboard:test",
    });
    assert.equal(installed.status, 0, combined(installed));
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
    assert.equal(
      envValues(fs.readFileSync(dirs.backendEnvFile, "utf8")).FACTORY_PUBLIC_URL,
      "https://factory.example.com",
      "the backend unit reads the public URL from its environment file",
    );
    assert.ok(!combined(result).includes("test-token-123"), "the tunnel token is never printed");
    assert.ok(!combined(result).includes(password), "the dashboard password is never printed");
    const dockerCalls = fs.readFileSync(log, "utf8");
    assert.match(dockerCalls, /--profile tunnel up -d --force-recreate tunnel/);
    assert.match(dockerCalls, /up -d --force-recreate --no-deps web/);
    assert.ok(!dockerCalls.includes("--no-deps factory-backend"), "no backend container is recreated");
    assert.match(fs.readFileSync(host.systemctl, "utf8"), /--user restart -- software-factory-backend\.service/);

    const cleared = run(dirs, ["tunnel", "clear"]);
    assert.equal(cleared.status, 0, combined(cleared));
    const clearedEnv = fs.readFileSync(dirs.envFile, "utf8");
    assert.ok(!clearedEnv.includes("CLOUDFLARE_TUNNEL_TOKEN="));
    assert.ok(!clearedEnv.includes("FACTORY_PUBLIC_URL="));
    assert.ok(!fs.readFileSync(dirs.backendEnvFile, "utf8").includes("FACTORY_PUBLIC_URL="), "clear removes the backend URL");
  });
});

test("the rendered backend unit, backend environment and Compose file agree on gateway, port and login", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { composeVersion: 1, info: 1 });
    assert.equal(run(dirs, ["install", "--dry-run"]).status, 0);
    const source = fs.readFileSync(INSTALLER, "utf8");
    const gateway = installerConstant(source, "BACKEND_GATEWAY");
    const network = installerConstant(source, "BACKEND_NETWORK");
    assert.equal(gateway, "172.31.250.1");

    const unit = fs.readFileSync(dirs.unitSource, "utf8");
    const execStart = unit.split("\n").find((line) => line.startsWith("ExecStart="));
    assert.ok(execStart, "the unit has an ExecStart");
    assert.ok(execStart.includes(`--host ${gateway} --port 8000 --workers 1`), "the unit binds the network gateway");
    for (const forbidden of ["127.0.0.1", "0.0.0.0", "--host ::", "docker"]) {
      assert.ok(!unit.includes(forbidden), `the unit must not mention ${forbidden}`);
    }
    assert.ok(unit.includes(`EnvironmentFile=${dirs.backendEnvFile}`), "the unit reads the backend environment file");
    assert.ok(unit.includes("Restart=on-failure"), "the unit restarts after a failure");
    assert.equal(fs.statSync(dirs.backendEnvFile).mode & 0o777, 0o600, "the backend environment file is mode 0600");

    const backendEnv = envValues(fs.readFileSync(dirs.backendEnvFile, "utf8"));
    assert.equal(backendEnv.FACTORY_BACKEND_HOST, gateway, "the backend environment binds the gateway");
    assert.equal(backendEnv.FACTORY_BACKEND_PORT, "8000");
    assert.equal(backendEnv.FACTORY_DATA_DIR, dirs.stateDir, "the backend uses the host state directory");
    assert.equal(backendEnv.FACTORY_STATE_DB_PATH, path.join(dirs.stateDir, "factory.db"));
    const login = envValues(fs.readFileSync(dirs.loginFile, "utf8"));
    assert.equal(backendEnv.WEB_UI_USERNAME, login.WEB_UI_USERNAME, "Basic Auth user stays on for the backend");
    assert.equal(backendEnv.WEB_UI_PASSWORD, login.WEB_UI_PASSWORD, "Basic Auth password stays on for the backend");

    const composeCopies = {
      "checked-in": fs.readFileSync(COMPOSE, "utf8"),
      embedded: embeddedCompose(source),
    };
    for (const [label, compose] of Object.entries(composeCopies)) {
      assert.ok(compose.includes(`SANDBOX_CONTROL_PLANE_URL: http://${gateway}:\${FACTORY_BACKEND_PORT:-8000}`), `${label} dashboard reaches the gateway`);
      assert.ok(compose.includes(`name: ${network}`), `${label} declares the dedicated network`);
      assert.ok(!/^  factory-backend:/m.test(compose), `${label} runs no backend container`);
      assert.ok(!compose.includes("8000:8000"), `${label} publishes no backend port`);
      assert.ok(!compose.includes("0.0.0.0:"), `${label} publishes nothing on every interface`);
    }
  });
});

test("a custom backend port reaches the unit, the backend environment and the dashboard URL", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { composeVersion: 0, info: 1 });
    assert.equal(run(dirs, ["install", "--dry-run"], { FACTORY_BACKEND_PORT: "8100" }).status, 0);
    assert.ok(fs.readFileSync(dirs.unitSource, "utf8").includes("--host 172.31.250.1 --port 8100"));
    assert.equal(envValues(fs.readFileSync(dirs.backendEnvFile, "utf8")).FACTORY_BACKEND_PORT, "8100");
    assert.ok(fs.readFileSync(dirs.envFile, "utf8").includes("FACTORY_BACKEND_PORT=8100"));
    if (hasDockerCompose) {
      const resolved = spawnSync(
        "docker",
        ["compose", "--project-name", "software-factory", "--env-file", dirs.envFile, "-f", path.join(dirs.app, "docker-compose.yml"), "config"],
        { encoding: "utf8", timeout: 30_000 },
      );
      assert.equal(resolved.status, 0, resolved.stderr);
      assert.ok(resolved.stdout.includes("SANDBOX_CONTROL_PLANE_URL: http://172.31.250.1:8100"), resolved.stdout);
    }
  });
});

test("install refuses before changing anything without Python 3.11 or a user systemd manager", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs) });
    fakeHostTools(dirs, { pythonOk: false });
    const noPython = run(dirs, ["install", "--no-open"]);
    assert.notEqual(noPython.status, 0);
    assert.match(combined(noPython), /Python 3\.11 or newer/);
    assert.equal(fs.existsSync(dirs.envFile), false, "a refused install writes no env file");
  });
  withSandbox((dirs) => {
    fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs) });
    fakeHostTools(dirs, { systemdReady: false });
    const noSystemd = run(dirs, ["install", "--no-open"]);
    assert.notEqual(noSystemd.status, 0);
    assert.match(combined(noSystemd), /systemctl --user/);
    assert.equal(fs.existsSync(dirs.envFile), false, "a refused install writes no env file");
  });
});

test("install refuses an app directory that systemd cannot read", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs);
    const appDir = path.join(dirs.root, "my apps", "software-factory");
    const result = run(dirs, ["install", "--dry-run"], { FACTORY_APP_DIR: appDir });
    assert.notEqual(result.status, 0);
    assert.match(combined(result), /letters, digits and \. _ \/ @ \+ - only/);
    assert.equal(fs.existsSync(path.join(dirs.root, "my apps")), false, "nothing is written");
  });
});

test("upgrade keeps the previous backend release, and a failed backend pull restores it", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs) });
    fakeHostTools(dirs);
    assert.equal(run(dirs, ["install", "--no-open"], { FACTORY_VERSION: "v1" }).status, 0);
    const v1Release = fs.readlinkSync(dirs.backendCurrent);

    const upgraded = run(dirs, ["upgrade", "--version", "v2"]);
    assert.equal(upgraded.status, 0, combined(upgraded));
    const v2Release = fs.readlinkSync(dirs.backendCurrent);
    assert.notEqual(v2Release, v1Release, "the upgrade switches the backend release");
    assert.equal(fs.readlinkSync(dirs.backendPrevious), v1Release, "the previous release is kept for rollback");
    assert.ok(fs.existsSync(v1Release), "the previous release directory still exists");
    assert.ok(fs.existsSync(path.join(v2Release, "tools", "install.json")), "each release owns its pinned host CLIs");
    assert.match(fs.readFileSync(dirs.envFile, "utf8"), /^FACTORY_VERSION=v2$/m);

    const upgradedAgain = run(dirs, ["upgrade", "--version", "v3"]);
    assert.equal(upgradedAgain.status, 0, combined(upgradedAgain));
    const v3Release = fs.readlinkSync(dirs.backendCurrent);
    assert.equal(fs.readlinkSync(dirs.backendPrevious), v2Release, "v2 becomes the retained previous release");
    assert.equal(fs.existsSync(v1Release), false, "a release older than current and previous is pruned");

    fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs), pullFailure: ":v4" });
    const failed = run(dirs, ["upgrade", "--version", "v4"]);
    assert.notEqual(failed.status, 0);
    assert.match(combined(failed), /Could not install the Factory Backend for version v4/);
    assert.match(combined(failed), /Restored version v3/);
    assert.equal(fs.readlinkSync(dirs.backendCurrent), v3Release, "the failed upgrade leaves v3 current");
    assert.match(fs.readFileSync(dirs.envFile, "utf8"), /^FACTORY_VERSION=v3$/m);
  });
});

test("install refuses to run the host backend over state another user owns", LINUX_ONLY, (t) => {
  if (typeof process.getuid !== "function" || process.getuid() !== 0) {
    t.skip("changing file ownership needs root");
    return;
  }
  withSandbox((dirs) => {
    installForLifecycle(dirs);
    const foreign = path.join(dirs.stateDir, "factory.db");
    fs.writeFileSync(foreign, "");
    fs.chownSync(foreign, 65534, 65534);
    const before = fs.readFileSync(dirs.envFile, "utf8");
    const result = run(dirs, ["install", "--no-open"], {
      FACTORY_VERSION: "test",
      FACTORY_BACKEND_IMAGE: "sf-local-backend:test",
      DASHBOARD_WEB_IMAGE: "sf-local-dashboard:test",
    });
    assert.notEqual(result.status, 0);
    assert.match(combined(result), /is not owned by you/);
    assert.match(combined(result), /sudo chown -R/);
    assert.equal(fs.readFileSync(dirs.envFile, "utf8"), before, "a refused install changes nothing");
  });
});

test("start refuses a gateway network that does not match the Local Factory addresses", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    installForLifecycle(dirs);
    fs.writeFileSync(path.join(dirs.root, "network.exists"), "10.99.0.0/24 10.99.0.1 \n");
    const result = run(dirs, ["start"]);
    assert.notEqual(result.status, 0);
    assert.match(combined(result), /exists with '10\.99\.0\.0\/24 10\.99\.0\.1'/);
  });
});

/** Installs once with local images through the doubles, for the lifecycle tests below. */
function installForLifecycle(dirs) {
  const dockerLog = fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs) });
  const host = fakeHostTools(dirs);
  const installed = run(dirs, ["install", "--skip-pull", "--no-open"], {
    FACTORY_VERSION: "test",
    FACTORY_BACKEND_IMAGE: "sf-local-backend:test",
    DASHBOARD_WEB_IMAGE: "sf-local-dashboard:test",
  });
  assert.equal(installed.status, 0, combined(installed));
  return { dockerLog, host };
}

test("stop, start and status drive the backend unit alongside the containers", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    const { dockerLog, host } = installForLifecycle(dirs);
    const stopped = run(dirs, ["stop"]);
    assert.equal(stopped.status, 0, combined(stopped));
    assert.match(fs.readFileSync(host.systemctl, "utf8"), /--user stop -- software-factory-backend\.service/);

    const started = run(dirs, ["start"]);
    assert.equal(started.status, 0, combined(started));
    assert.match(fs.readFileSync(host.systemctl, "utf8"), /--user restart -- software-factory-backend\.service/);
    assert.match(fs.readFileSync(dockerLog, "utf8"), /up -d --remove-orphans/);

    const status = run(dirs, ["status"]);
    assert.equal(status.status, 0, combined(status));
    assert.match(status.stdout, /Backend +http:\/\/172\.31\.250\.1:8000 +\(host service active, Docker network only\)/);
  });
});

test("doctor reports the backend release, unit, Python and health", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    installForLifecycle(dirs);
    const result = run(dirs, ["doctor"]);
    assert.match(result.stdout, /python3: 3\.11 or newer/);
    assert.match(result.stdout, /backend release: /);
    assert.match(result.stdout, /backend unit: active \(software-factory-backend\.service\)/);
    assert.match(result.stdout, /host CLIs: pinned set installed/);
    assert.match(result.stdout, /backend health: http:\/\/172\.31\.250\.1:8000\/health/);
  });
});

test("logs backend follows the backend journal", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    const { host } = installForLifecycle(dirs);
    const result = run(dirs, ["logs", "backend"]);
    assert.equal(result.status, 0, combined(result));
    assert.match(fs.readFileSync(host.journal, "utf8"), /--user -u software-factory-backend\.service --follow --lines=200/);
  });
});

test("uninstall removes the backend unit and network, and keeps the data", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    const { dockerLog, host } = installForLifecycle(dirs);
    const result = run(dirs, ["uninstall"]);
    assert.equal(result.status, 0, combined(result));
    assert.equal(fs.existsSync(dirs.unitFile), false, "the backend unit file is removed");
    assert.match(fs.readFileSync(host.systemctl, "utf8"), /--user disable --now -- software-factory-backend\.service/);
    assert.match(fs.readFileSync(dockerLog, "utf8"), /network rm software-factory-local/);
    assert.ok(fs.existsSync(dirs.stateDir), "the state directory is kept without --purge");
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

// The Local Factory provisions the Factory Host service's pinned CLIs through the same renderer (ADR 0248 S2.5),
// so the versions and digests live once, in shared/image/manifest.yaml. The renderer's output is doubled here.
const LOCAL_IMAGE_ENV = {
  FACTORY_VERSION: "test",
  FACTORY_BACKEND_IMAGE: "sf-local-backend:test",
  DASHBOARD_WEB_IMAGE: "sf-local-dashboard:test",
};

test("install provisions the pinned host CLIs into the release and puts them first on the backend PATH", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs) });
    const host = fakeHostTools(dirs);
    const installed = run(dirs, ["install", "--skip-pull", "--no-open"], LOCAL_IMAGE_ENV);
    assert.equal(installed.status, 0, combined(installed));
    assert.match(combined(installed), /Installed the pinned host CLIs into /);

    const pythonLog = fs.readFileSync(host.python, "utf8");
    assert.match(pythonLog, /from sandbox\.host_service\._tools import render_install_script/, "the host-service renderer is used");
    assert.equal(pythonLog.split("sandbox.host_service._tools import render_install_script").length - 1, 1, "the release renders its CLIs once");

    const release = fs.readlinkSync(dirs.backendCurrent);
    assert.ok(fs.existsSync(path.join(release, "tools", "install.json")), "the release owns its pinned CLIs");
    assert.ok(!fs.existsSync(path.join(release, ".host-cli-install.sh")), "the rendered installer is removed after it runs");

    const basePath = installerConstant(fs.readFileSync(INSTALLER, "utf8"), "HOST_TOOL_BASE_PATH");
    const backendEnv = envValues(fs.readFileSync(dirs.backendEnvFile, "utf8"));
    assert.equal(
      backendEnv.PATH,
      `${dirs.backendCurrent}/tools/bin:${dirs.backendCurrent}/tools/node/bin:${basePath}`,
      "the backend PATH puts the active release's pinned CLIs before the standard directories",
    );
    assert.equal(backendEnv.FACTORY_HOST_SERVICE, "1");
    assert.equal(backendEnv.FACTORY_HOST_SERVICE_TOOLS_DIR, `${dirs.backendCurrent}/tools`);
    const unit = fs.readFileSync(dirs.unitSource, "utf8");
    assert.ok(!/^Environment="?PATH=/m.test(unit), "PATH is set once, in the environment file that systemd applies over Environment=");
  });
});

test("the backend PATH base matches the Factory Host service renderer", () => {
  const tools = fs.readFileSync(path.join(REPO_ROOT, "sandboxes", "sandbox", "host_service", "_tools.py"), "utf8");
  const match = tools.match(/^DEFAULT_TOOL_PATH = "([^"]+)"$/m);
  assert.ok(match, "expected DEFAULT_TOOL_PATH in the host-service renderer");
  assert.equal(installerConstant(fs.readFileSync(INSTALLER, "utf8"), "HOST_TOOL_BASE_PATH"), match[1]);
});

test("a failed pinned CLI install stops the install before the backend unit starts", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs) });
    const host = fakeHostTools(dirs);
    const failed = run(dirs, ["install", "--skip-pull", "--no-open"], { ...LOCAL_IMAGE_ENV, FAKE_CLI_INSTALL_FAILS: "1" });
    assert.notEqual(failed.status, 0);
    assert.match(combined(failed), /pinned host CLI download failed/);
    assert.match(combined(failed), /The Factory Backend could not be installed/);
    assert.equal(fs.existsSync(dirs.backendCurrent), false, "no release becomes current");
    assert.deepEqual(fs.readdirSync(dirs.releases), [], "the incomplete release is removed");
    const systemctl = fs.existsSync(host.systemctl) ? fs.readFileSync(host.systemctl, "utf8") : "";
    assert.ok(!systemctl.includes("restart"), "the backend unit does not start");
  });
});

test("re-running install reuses the completed release and its pinned CLIs without rendering again", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs) });
    const host = fakeHostTools(dirs);
    assert.equal(run(dirs, ["install", "--skip-pull", "--no-open"], LOCAL_IMAGE_ENV).status, 0);
    const renders = () => fs.readFileSync(host.python, "utf8").split("sandbox.host_service._tools import render_install_script").length - 1;
    assert.equal(renders(), 1);
    const again = run(dirs, ["install", "--skip-pull", "--no-open"], LOCAL_IMAGE_ENV);
    assert.equal(again.status, 0, combined(again));
    assert.equal(renders(), 1, "a completed release is not rendered again");
    assert.equal(fs.readdirSync(dirs.releases).length, 1, "the re-run keeps one release");
    assert.ok(fs.existsSync(path.join(fs.readlinkSync(dirs.backendCurrent), "tools", "install.json")));
  });
});

test("install retires the Docker-era backend container before the backend unit starts", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs), legacyContainers: ["legacy-backend-1"] });
    fakeHostTools(dirs);
    const installed = run(dirs, ["install", "--skip-pull", "--no-open"], LOCAL_IMAGE_ENV);
    assert.equal(installed.status, 0, combined(installed));
    assert.match(combined(installed), /Removed the Docker-era backend container/);
    const order = fs.readFileSync(dirs.order, "utf8").split("\n");
    const listed = order.findIndex((line) => line.startsWith("docker ps -aq") && line.includes("label=com.docker.compose.service=factory-backend"));
    const removed = order.indexOf("docker rm -f legacy-backend-1");
    const restarted = order.indexOf("systemctl --user restart -- software-factory-backend.service");
    assert.ok(listed !== -1 && removed !== -1 && restarted !== -1, `expected a listing, a removal and a restart in ${dirs.order}`);
    assert.ok(listed < removed && removed < restarted, "the legacy container is removed before the backend unit restarts");
  });
});

test("a Docker-era container that cannot be removed stops the install before the backend unit starts", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs), legacyContainers: ["legacy-backend-1"], legacyRemoveFails: true });
    const host = fakeHostTools(dirs);
    const result = run(dirs, ["install", "--skip-pull", "--no-open"], LOCAL_IMAGE_ENV);
    assert.notEqual(result.status, 0);
    assert.match(combined(result), /Could not remove the Docker-era backend container; the backend unit was not started/);
    const systemctl = fs.existsSync(host.systemctl) ? fs.readFileSync(host.systemctl, "utf8") : "";
    assert.ok(!systemctl.includes("restart"), "the backend unit does not start beside the container");
  });
});

test("install refuses a gateway network that does not match before changing any file", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs) });
    fakeHostTools(dirs);
    fs.writeFileSync(path.join(dirs.root, "network.exists"), "10.99.0.0/24 10.99.0.1 \n");
    const result = run(dirs, ["install", "--skip-pull", "--no-open"], LOCAL_IMAGE_ENV);
    assert.notEqual(result.status, 0);
    assert.match(combined(result), /exists with '10\.99\.0\.0\/24 10\.99\.0\.1'/);
    assert.match(combined(result), /Nothing was changed/);
    assert.equal(fs.existsSync(dirs.app), false, "no app directory is created");
    assert.equal(fs.existsSync(dirs.backendCurrent), false, "no backend release becomes current");
  });
});

test("upgrade refuses a gateway network that does not match, and keeps the installed release", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    installForLifecycle(dirs);
    const installedRelease = fs.readlinkSync(dirs.backendCurrent);
    fs.writeFileSync(path.join(dirs.root, "network.exists"), "10.99.0.0/24 10.99.0.1 \n");
    const result = run(dirs, ["upgrade", "--version", "v2"]);
    assert.notEqual(result.status, 0);
    assert.match(combined(result), /version test is still installed/);
    assert.equal(fs.readlinkSync(dirs.backendCurrent), installedRelease, "the installed release is unchanged");
  });
});

test("a digest-pinned backend image reference is pulled by digest and used as the backend source", LINUX_ONLY, () => {
  withSandbox((dirs) => {
    const digest = `ghcr.io/youngmahesh/software-factory-factory-backend@sha256:${"a".repeat(64)}`;
    const log = fakeDocker(dirs, { fixtureTar: writeBackendFixture(dirs) });
    fakeHostTools(dirs);
    const result = run(dirs, ["install", "--no-open"], { ...LOCAL_IMAGE_ENV, FACTORY_BACKEND_IMAGE: digest });
    assert.equal(result.status, 0, combined(result));
    assert.ok(fs.readFileSync(log, "utf8").includes(`pull ${digest}`), "the digest reference is pulled");
    assert.ok(fs.readFileSync(dirs.envFile, "utf8").includes(`FACTORY_BACKEND_IMAGE=${digest}`), "the digest is recorded in .env");
  });
});
