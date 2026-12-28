// `pnpm run dev`: starts a Local Factory (ADR 0131).
import fs from "node:fs";
import path from "node:path";
import { backendCommand, backendEnv, dashboardCommand, dashboardEnv, DEFAULT_BACKEND_PORT, DEFAULT_DASHBOARD_PORT, HOST, toolDirs } from "./commands.mjs";
import { ensureDataDir, resolveDataDir, dbPath } from "./data-dir.mjs";
import { blockingFailures, formatReport, isWsl, pathDirs, runDoctor, writeToolsReport } from "./doctor.mjs";
import { resolveLogin } from "./login.mjs";
import { pickPort } from "./ports.mjs";
import { startManaged, stopAll, waitForHealth } from "./processes.mjs";
import { ensureVenv, findPython } from "./python.mjs";
import { ensureSops } from "./sops.mjs";

const HELP = `Usage: pnpm run dev [-- options]

Starts a Local Factory: the Factory Backend and the Factory Dashboard on 127.0.0.1.

Options:
  --doctor      Print the tool report and exit without starting anything
  --no-reload   Start the backend without auto-reload
  --help        Show this help

Environment:
  FACTORY_DATA_DIR         Data directory (default ~/.software-factory)
  WEB_UI_USERNAME / WEB_UI_PASSWORD   Override the generated login
  FACTORY_BACKEND_PORT     Backend port (default ${DEFAULT_BACKEND_PORT}, or the next free port)
  FACTORY_DASHBOARD_PORT   Dashboard port (default ${DEFAULT_DASHBOARD_PORT}, or the next free port)

The runner sets FACTORY_INSTANCE_ROLE=live for both the backend and the dashboard;
no .env or operator role setup is needed.`;

const say = (message) => process.stdout.write(`${message}\n`);
const log = (message) => say(`[dev] ${message}`);

export function parseArgs(argv) {
  const flags = new Set(argv.filter((arg) => arg !== "--"));
  const unknown = [...flags].filter((flag) => !["--doctor", "--no-reload", "--help", "-h"].includes(flag));
  if (unknown.length) throw new Error(`Unknown option ${unknown[0]}. Use --help.`);
  return { doctor: flags.has("--doctor"), reload: !flags.has("--no-reload"), help: flags.has("--help") || flags.has("-h") };
}

function pinnedVersions(repoRoot) {
  const pkg = JSON.parse(fs.readFileSync(path.join(repoRoot, "package.json"), "utf8"));
  return pkg.devDependencies ?? {};
}

export function banner({ dashboardUrl, backendUrl, login, dataDir, loginFile }) {
  const lines = [
    "",
    "Local Factory is running",
    `  Dashboard  ${dashboardUrl}`,
    `  Backend    ${backendUrl}  (loopback only)`,
    `  Login      ${login.username} / ${login.password}`,
    loginFile ? `             saved in ${loginFile}` : "             from WEB_UI_USERNAME / WEB_UI_PASSWORD",
    `  Data       ${dataDir}`,
    "",
    "Press Ctrl+C to stop.",
    "",
  ];
  return lines.join("\n");
}

export async function main({ argv, env = process.env, repoRoot }) {
  const options = parseArgs(argv);
  if (options.help) {
    say(HELP);
    return 0;
  }
  if (process.platform === "win32") {
    throw new Error("Native Windows is not supported. Run the Local Factory from WSL2.");
  }
  if (isWsl()) log("WSL2 detected");

  const dataDir = ensureDataDir(resolveDataDir({ env, repoRoot }));
  const python = findPython();
  const dirs = [...toolDirs({ repoRoot, dataDir }), ...pathDirs(env)];
  const sops = await ensureSops({ dataDir, log });
  const report = runDoctor({ python, sops, repoRoot, dirs, pinned: pinnedVersions(repoRoot) });
  say(formatReport(report));
  if (!writeToolsReport(dataDir, report)) log("Could not save the tool report; the Setup Checklist will not list missing tools.");

  const blocking = blockingFailures(report);
  if (blocking.length) {
    throw new Error(`Required tools are missing: ${blocking.map((r) => r.name).join(", ")}.`);
  }
  if (options.doctor) return 0;

  if (!fs.existsSync(path.join(repoRoot, "dashboard", "apps", "web", "node_modules", "next"))) {
    throw new Error("Dashboard dependencies are not installed. Run `pnpm install` from the repository root first.");
  }

  const login = resolveLogin({ env, dataDir });
  const { python: venvPython } = ensureVenv({ repoRoot, python: python.found, log });
  if (!fs.existsSync(venvPython)) throw new Error("The virtual environment has no Python interpreter.");

  const backendPort = await pickPort({ name: "Factory Backend", preferred: DEFAULT_BACKEND_PORT, configured: env.FACTORY_BACKEND_PORT });
  const dashboardPort = await pickPort({ name: "Factory Dashboard", preferred: DEFAULT_DASHBOARD_PORT, configured: env.FACTORY_DASHBOARD_PORT });

  const children = [];
  let stopping = false;
  const shutdown = async (reason) => {
    if (stopping) return;
    stopping = true;
    log(`Stopping (${reason})`);
    await stopAll(children);
  };
  for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) {
    process.on(signal, () => {
      shutdown(signal).then(() => process.exit(0));
    });
  }

  try {
    const be = backendCommand({ repoRoot, port: backendPort, reload: options.reload });
    log(`Starting the Factory Backend on ${HOST}:${backendPort}`);
    const backend = startManaged({ name: "backend", ...be, env: backendEnv({ env, repoRoot, dataDir, port: backendPort, login }) });
    children.push(backend);
    await waitForHealth(`http://${HOST}:${backendPort}/health`, { timeoutMs: 120_000, watch: [backend] });

    const fe = dashboardCommand({ repoRoot, port: dashboardPort });
    log(`Starting the Factory Dashboard on ${HOST}:${dashboardPort}`);
    const dashboard = startManaged({ name: "dashboard", ...fe, env: dashboardEnv({ env, backendPort, port: dashboardPort, dataDir, login }) });
    children.push(dashboard);
    await waitForHealth(`http://${HOST}:${dashboardPort}/api/health`, { timeoutMs: 180_000, watch: [dashboard, backend] });

    say(banner({ dashboardUrl: `http://${HOST}:${dashboardPort}`, backendUrl: `http://${HOST}:${backendPort}`, login, dataDir, loginFile: login.file }));
    log(`State database: ${dbPath(dataDir)}`);

    const first = await Promise.race(children.map((c) => c.done));
    if (!stopping) {
      log(`${first.name} exited (${first.signal ?? `code ${first.code}`})`);
      await shutdown(`${first.name} exited`);
      return first.code || 1;
    }
    return 0;
  } catch (error) {
    await shutdown("startup failed");
    throw error;
  }
}
