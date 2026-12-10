// Start an isolated Local Factory and call its Basic-authenticated API.
import {spawn} from "node:child_process";
import {createWriteStream} from "node:fs";
import {mkdir} from "node:fs/promises";
import {createServer} from "node:net";
import {once} from "node:events";
import path from "node:path";

export class FactoryError extends Error {}

export class ApiError extends Error {
  constructor(method, route, status, detail) {
    super(`${method} ${route} answered ${status}: ${detail}`);
    this.status = status;
    this.route = route;
    this.detail = detail;
  }
}

export async function freePort() {
  const server = createServer();
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const {port} = server.address();
  await new Promise((resolve) => server.close(resolve));
  return port;
}

export function apiClient(baseUrl, {username, password}) {
  const authorization = `Basic ${Buffer.from(`${username}:${password}`).toString("base64")}`;
  async function call(method, route, body, timeoutMs = 30_000) {
    let response;
    try {
      response = await fetch(new URL(route, baseUrl), {
        method,
        headers: {
          Authorization: authorization,
          ...(body === undefined ? {} : {"Content-Type": "application/json"}),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(timeoutMs),
      });
    } catch (error) {
      throw new FactoryError(`${method} ${route} could not be reached: ${error.message}`);
    }
    const text = await response.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = text;
    }
    if (!response.ok) {
      const detail = data && typeof data === "object" ? data.detail ?? data.error ?? JSON.stringify(data) : String(data ?? "");
      throw new ApiError(method, route, response.status, String(detail).slice(0, 2000));
    }
    return data;
  }
  return {
    get: (route) => call("GET", route),
    post: (route, body) => call("POST", route, body),
    put: (route, body) => call("PUT", route, body),
    delete: (route) => call("DELETE", route),
  };
}

export async function waitFor(predicate, description, {timeoutMs = 60_000, intervalMs = 500, watch = []} = {}) {
  const deadline = Date.now() + timeoutMs;
  let lastError = null;
  while (Date.now() < deadline) {
    const dead = watch.find((state) => state.child.exitCode !== null || state.child.signalCode !== null);
    if (dead) {
      throw new FactoryError(`${dead.name} exited before ${description}; see ${dead.logPath}`);
    }
    try {
      const value = await predicate();
      if (value) return value;
      lastError = null;
    } catch (error) {
      lastError = error;
    }
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
  throw new FactoryError(
    `${description} did not happen within ${Math.round(timeoutMs / 1000)}s` +
      (lastError ? ` (${lastError.message})` : ""),
  );
}

export async function waitForHttp(url, {timeoutMs = 120_000, watch = []} = {}) {
  return waitFor(async () => {
    try {
      const response = await fetch(url, {signal: AbortSignal.timeout(2_000)});
      return response.ok;
    } catch {
      return false;
    }
  }, `${url} to answer 200`, {timeoutMs, watch});
}

function logged({name, command, args, cwd, env, logPath, detached = true}) {
  const stream = createWriteStream(logPath, {flags: "a"});
  const child = spawn(command, args, {
    cwd,
    env,
    detached,
    stdio: ["ignore", "pipe", "pipe"],
  });
  child.stdout.pipe(stream, {end: false});
  child.stderr.pipe(stream, {end: false});
  child.on("exit", () => stream.end());
  child.on("error", (error) => stream.write(`${name} could not start: ${error.message}\n`));
  return {name, child, logPath};
}

export function backendEnvironment({repoRoot, dataDir, env, auth}) {
  return {
    ...env,
    PATH: `${path.join(repoRoot, ".venv", "bin")}${path.delimiter}${env.PATH ?? ""}`,
    VIRTUAL_ENV: path.join(repoRoot, ".venv"),
    PYTHONUNBUFFERED: "1",
    FACTORY_BACKEND_LOCAL: "1",
    FACTORY_LOCAL_FACTORY: "1",
    FACTORY_DATA_DIR: dataDir,
    FACTORY_STATE_DIR: dataDir,
    FACTORY_STATE_DB_PATH: path.join(dataDir, "factory.db"),
    FACTORY_AUTOMATION_HOST_STATE_DIR: dataDir,
    WEB_UI_USERNAME: auth.username,
    WEB_UI_PASSWORD: auth.password,
  };
}

export function startBackend({repoRoot, port, dataDir, env, auth, logsDir}) {
  const logPath = path.join(logsDir, "backend.log");
  const python = path.join(repoRoot, ".venv", "bin", "python");
  return logged({
    name: "Factory Backend",
    command: python,
    args: [
      "-m", "uvicorn", "sandbox.server:app",
      "--app-dir", "sandboxes",
      "--host", "127.0.0.1",
      "--port", String(port),
      "--workers", "1",
    ],
    cwd: repoRoot,
    env: backendEnvironment({repoRoot, dataDir, env, auth}),
    logPath,
  });
}

export function startWorker({repoRoot, dataDir, env, auth, logsDir}) {
  const logPath = path.join(logsDir, "worker.log");
  const python = path.join(repoRoot, ".venv", "bin", "python");
  return logged({
    name: "Automation worker",
    command: python,
    args: ["-m", "sandbox.automation_runtime._worker"],
    cwd: repoRoot,
    env: backendEnvironment({repoRoot, dataDir, env, auth}),
    logPath,
  });
}

export function startDashboard({repoRoot, port, backendPort, dataDir, env, auth, logsDir}) {
  const logPath = path.join(logsDir, "dashboard.log");
  const next = path.join(repoRoot, "dashboard", "apps", "web", "node_modules", "next", "dist", "bin", "next");
  return logged({
    name: "Factory Dashboard",
    command: process.execPath,
    args: [next, "dev", "--hostname", "127.0.0.1", "--port", String(port)],
    cwd: path.join(repoRoot, "dashboard", "apps", "web"),
    env: {
      ...env,
      NODE_ENV: "development",
      NEXT_TELEMETRY_DISABLED: "1",
      SANDBOX_CONTROL_PLANE_URL: `http://127.0.0.1:${backendPort}`,
      FACTORY_DATA_DIR: dataDir,
      WEB_UI_USERNAME: auth.username,
      WEB_UI_PASSWORD: auth.password,
    },
    logPath,
  });
}

export async function stopProcess(state, {timeoutMs = 15_000} = {}) {
  if (!state || state.child.exitCode !== null || state.child.signalCode !== null) return;
  const ended = once(state.child, "exit");
  try {
    process.kill(-state.child.pid, "SIGTERM");
  } catch {
    state.child.kill("SIGTERM");
  }
  const timer = setTimeout(() => {
    try {
      process.kill(-state.child.pid, "SIGKILL");
    } catch {
      state.child.kill("SIGKILL");
    }
  }, timeoutMs);
  await ended;
  clearTimeout(timer);
}

export async function ensureLogsDirectory(directory) {
  await mkdir(directory, {recursive: true, mode: 0o700});
  return directory;
}
