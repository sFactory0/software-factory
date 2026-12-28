import { execFile, execFileSync, spawn, spawnSync, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";

export const APP_TEMPLATE = path.resolve(import.meta.dirname, "../..");

export function dockerAvailable(): boolean {
  const result = spawnSync("docker", ["info"], { stdio: "ignore" });
  return result.status === 0;
}

export function run(
  command: string,
  args: string[],
  options: { cwd?: string; env?: NodeJS.ProcessEnv; input?: string } = {},
): string {
  return execFileSync(command, args, {
    cwd: options.cwd,
    env: { ...process.env, ...options.env },
    input: options.input,
    encoding: "utf8",
    stdio: ["pipe", "pipe", "pipe"],
    maxBuffer: 64 * 1024 * 1024,
  });
}

/** Runs a command and returns its combined output, for assertions on failure. */
export function tryRun(
  command: string,
  args: string[],
  options: { cwd?: string; env?: NodeJS.ProcessEnv } = {},
): { status: number; output: string } {
  const result = spawnSync(command, args, {
    cwd: options.cwd,
    env: { ...process.env, ...options.env },
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
  });
  return {
    status: result.status ?? 1,
    output: `${result.stdout ?? ""}${result.stderr ?? ""}`,
  };
}

/**
 * Runs a command without blocking the event loop, for commands that talk to a
 * server running in this process. Resolves with the exit status and the
 * combined output instead of rejecting.
 */
export function tryRunAsync(
  command: string,
  args: string[],
  options: { cwd?: string; env?: NodeJS.ProcessEnv } = {},
): Promise<{ status: number; output: string }> {
  return new Promise((resolve) => {
    execFile(
      command,
      args,
      { cwd: options.cwd, env: { ...process.env, ...options.env }, encoding: "utf8", maxBuffer: 64 * 1024 * 1024 },
      (error, stdout, stderr) => {
        const status = error ? (typeof error.code === "number" ? error.code : 1) : 0;
        resolve({ status, output: `${stdout}${stderr}` });
      },
    );
  });
}

export function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address() as net.AddressInfo;
      server.close(() => resolve(port));
    });
  });
}

export async function waitFor<T>(
  description: string,
  probe: () => Promise<T | undefined> | T | undefined,
  timeoutMs = 60_000,
  intervalMs = 500,
): Promise<T> {
  const deadline = Date.now() + timeoutMs;
  let lastError: unknown;
  while (Date.now() < deadline) {
    try {
      const value = await probe();
      if (value !== undefined) return value;
    } catch (error) {
      lastError = error;
    }
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
  throw new Error(
    `Timed out waiting for ${description}${lastError ? `: ${String(lastError)}` : ""}`,
  );
}

export interface Health {
  status: number;
  body: {
    status: string;
    uptime: number;
    timestamp: string;
    environment: string;
    checks: Record<string, string>;
  };
}

export function getHealth(port: number): Promise<Health> {
  // A request on its own connection: fetch pools sockets, and the server closes
  // an idle keep-alive socket after 5 s, which a slow `docker stop` outlasts.
  return new Promise((resolve, reject) => {
    const request = http.get(
      { host: "127.0.0.1", port, path: "/api/health", agent: false },
      (response) => {
        const chunks: Buffer[] = [];
        response.on("data", (chunk) => chunks.push(chunk));
        response.on("error", reject);
        response.on("end", () => {
          try {
            resolve({
              status: response.statusCode ?? 0,
              body: JSON.parse(Buffer.concat(chunks).toString("utf8")),
            });
          } catch (error) {
            reject(error);
          }
        });
      },
    );
    request.on("error", reject);
  });
}

export interface RunningServer {
  port: number;
  stop(): Promise<void>;
  logs(): string;
}

/**
 * Starts the Next standalone server of a built consumer and waits for it to answer.
 * `entry` is the server file relative to `consumerDir`; a workspace app's is `apps/web/server.js`
 * inside its `.next/standalone` folder.
 */
export async function startStandalone(
  consumerDir: string,
  env: NodeJS.ProcessEnv,
  options: { port?: number; entry?: string } = {},
): Promise<RunningServer> {
  const port = options.port ?? (await freePort());
  const output: string[] = [];
  // Vitest's markers must not reach the server: Better Auth treats a test
  // environment as one where its origin (CSRF) check can be skipped.
  const inherited = Object.fromEntries(
    Object.entries(process.env).filter(([name]) => name !== "TEST" && !name.startsWith("VITEST")),
  );
  const child: ChildProcess = spawn("node", [options.entry ?? ".next/standalone/server.js"], {
    cwd: consumerDir,
    env: { ...inherited, ...env, PORT: String(port), HOSTNAME: "127.0.0.1", NODE_ENV: "production" },
    stdio: ["ignore", "pipe", "pipe"],
  });
  child.stdout?.on("data", (chunk) => output.push(String(chunk)));
  child.stderr?.on("data", (chunk) => output.push(String(chunk)));
  const exited = new Promise<void>((resolve) => child.once("exit", () => resolve()));
  const stop = async () => {
    if (child.exitCode === null) {
      child.kill("SIGTERM");
      await exited;
    }
  };
  try {
    await waitFor("the standalone server to answer", async () => {
      if (child.exitCode !== null) {
        throw new Error(`server exited with ${child.exitCode}: ${output.join("")}`);
      }
      return (await getHealth(port)).status === 200 ? true : undefined;
    });
  } catch (error) {
    await stop();
    throw error;
  }
  return { port, stop, logs: () => output.join("") };
}

export function removeDir(dir: string | undefined): void {
  if (dir) fs.rmSync(dir, { recursive: true, force: true });
}
