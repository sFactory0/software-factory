// Command lines and environments of the two Local Factory processes (pure, so they can be tested).
import os from "node:os";
import path from "node:path";
import { dbPath, toolsBinDir } from "./data-dir.mjs";
import { venvPython } from "./python.mjs";

export const HOST = "127.0.0.1";
export const DEFAULT_BACKEND_PORT = 8000;
export const DEFAULT_DASHBOARD_PORT = 3000;

/** Directories put first on PATH so the backend finds the provisioned tools. */
export function toolDirs({ repoRoot, dataDir, home = os.homedir() }) {
  return [
    path.dirname(venvPython(path.join(repoRoot, ".venv"))),
    path.join(repoRoot, "node_modules", ".bin"),
    toolsBinDir(dataDir),
    path.join(home, ".opencode", "bin"),
  ];
}

export function backendCommand({ repoRoot, port, reload = true }) {
  const args = ["-m", "uvicorn", "sandbox.server:app", "--app-dir", "sandboxes", "--host", HOST, "--port", String(port), "--workers", "1"];
  // `--reload-dir` limits the watcher to backend sources, so the data directory and node_modules stay quiet.
  if (reload) {
    args.push("--reload", "--reload-dir", "sandboxes/sandbox", "--reload-dir", "sandboxes/shared");
  }
  return { command: venvPython(path.join(repoRoot, ".venv")), args, cwd: repoRoot };
}

export function backendEnv({ env, repoRoot, dataDir, port, login, home }) {
  const dirs = toolDirs({ repoRoot, dataDir, home });
  return {
    ...env,
    PATH: [...dirs, env.PATH ?? ""].filter(Boolean).join(path.delimiter),
    VIRTUAL_ENV: path.join(repoRoot, ".venv"),
    PYTHONUNBUFFERED: "1",
    FACTORY_BACKEND_LOCAL: "1",
    FACTORY_LOCAL_FACTORY: "1",
    // A Local Factory is its own live factory; the backend refuses to start without an explicit role (issue #765).
    FACTORY_INSTANCE_ROLE: "live",
    FACTORY_BACKEND_HOST: HOST,
    FACTORY_BACKEND_PORT: String(port),
    FACTORY_DATA_DIR: dataDir,
    FACTORY_STATE_DIR: dataDir,
    FACTORY_STATE_DB_PATH: dbPath(dataDir),
    WEB_UI_USERNAME: login.username,
    WEB_UI_PASSWORD: login.password,
  };
}

export function dashboardCommand({ repoRoot, port }) {
  return {
    command: "pnpm",
    args: ["--filter", "@dashboard/web", "exec", "next", "dev", "--hostname", HOST, "--port", String(port)],
    cwd: repoRoot,
  };
}

export function dashboardEnv({ env, backendPort, port, dataDir, login }) {
  return {
    ...env,
    PORT: String(port),
    SANDBOX_CONTROL_PLANE_URL: `http://${HOST}:${backendPort}`,
    // A Local Factory is its own live factory; the dashboard fails closed without an explicit role (issue #772, ADR 0184).
    FACTORY_INSTANCE_ROLE: "live",
    FACTORY_DATA_DIR: dataDir,
    WEB_UI_USERNAME: login.username,
    WEB_UI_PASSWORD: login.password,
  };
}
