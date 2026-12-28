import assert from "node:assert/strict";
import net from "node:net";
import test from "node:test";
import { backendCommand, backendEnv, dashboardCommand, dashboardEnv, HOST } from "./commands.mjs";
import { isPortFree, pickPort } from "./ports.mjs";
import { banner, parseArgs } from "./runner.mjs";

test("pickPort uses the preferred port, then scans upward", async () => {
  assert.equal(await pickPort({ name: "x", preferred: 8000, isFree: async () => true }), 8000);
  assert.equal(await pickPort({ name: "x", preferred: 8000, isFree: async (p) => p >= 8003 }), 8003);
  await assert.rejects(pickPort({ name: "x", preferred: 8000, isFree: async () => false, scan: 3 }), /No free port for x between 8000 and 8002/);
});

test("pickPort honors a configured port strictly", async () => {
  assert.equal(await pickPort({ name: "x", preferred: 8000, configured: "9100", isFree: async () => true }), 9100);
  await assert.rejects(pickPort({ name: "x", preferred: 8000, configured: "9100", isFree: async () => false }), /already in use/);
  await assert.rejects(pickPort({ name: "x", preferred: 8000, configured: "abc", isFree: async () => true }), /not a valid port/);
  await assert.rejects(pickPort({ name: "x", preferred: 8000, configured: "70000", isFree: async () => true }), /not a valid port/);
});

test("isPortFree sees a listening socket", async () => {
  const server = net.createServer();
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  assert.equal(await isPortFree(port), false);
  await new Promise((resolve) => server.close(resolve));
  assert.equal(await isPortFree(port), true);
});

const login = { username: "factory-ab12cd", password: "s3cret" };

test("the backend is local, loopback-bound, and keeps its state in the data directory", () => {
  const env = backendEnv({ env: { PATH: "/usr/bin", KEEP: "1" }, repoRoot: "/repo", dataDir: "/data", port: 8123, login, home: "/home/ada" });
  assert.equal(env.FACTORY_BACKEND_LOCAL, "1");
  assert.equal(env.FACTORY_LOCAL_FACTORY, "1");
  assert.equal(env.FACTORY_INSTANCE_ROLE, "live");
  assert.equal(env.FACTORY_BACKEND_HOST, "127.0.0.1");
  assert.equal(env.FACTORY_BACKEND_PORT, "8123");
  assert.equal(env.FACTORY_STATE_DB_PATH, "/data/factory.db");
  assert.equal(env.FACTORY_STATE_DIR, "/data");
  assert.equal(env.WEB_UI_USERNAME, login.username);
  assert.equal(env.WEB_UI_PASSWORD, login.password);
  assert.equal(env.KEEP, "1");
  const dirs = env.PATH.split(":");
  assert.deepEqual(dirs.slice(0, 4), ["/repo/.venv/bin", "/repo/node_modules/.bin", "/data/bin", "/home/ada/.opencode/bin"]);
  assert.equal(dirs.at(-1), "/usr/bin");
});

test("uvicorn runs one worker against sandboxes/ on loopback, with reload by default", () => {
  const cmd = backendCommand({ repoRoot: "/repo", port: 8123 });
  assert.equal(cmd.command, "/repo/.venv/bin/python");
  assert.equal(cmd.cwd, "/repo");
  const joined = cmd.args.join(" ");
  assert.match(joined, /-m uvicorn sandbox\.server:app --app-dir sandboxes --host 127\.0\.0\.1 --port 8123 --workers 1/);
  assert.match(joined, /--reload --reload-dir sandboxes\/sandbox/);
  assert.doesNotMatch(backendCommand({ repoRoot: "/repo", port: 1, reload: false }).args.join(" "), /--reload/);
  assert.ok(!cmd.args.includes("0.0.0.0"));
});

test("the dashboard points at the local backend and shares the login", () => {
  const env = dashboardEnv({ env: { SANDBOX_CONTROL_PLANE_URL: "https://elsewhere" }, backendPort: 8123, port: 3123, dataDir: "/data", login });
  assert.equal(env.SANDBOX_CONTROL_PLANE_URL, `http://${HOST}:8123`);
  assert.equal(env.WEB_UI_PASSWORD, login.password);
  assert.equal(env.PORT, "3123");
  assert.equal(env.FACTORY_INSTANCE_ROLE, "live");
  const cmd = dashboardCommand({ repoRoot: "/repo", port: 3123 });
  assert.deepEqual(cmd.args.slice(-4), ["--hostname", "127.0.0.1", "--port", "3123"]);
});

test("an ambient instance role cannot diverge the Local Factory backend and dashboard", () => {
  const shared = { FACTORY_INSTANCE_ROLE: "staging" };
  const backend = backendEnv({ env: shared, repoRoot: "/repo", dataDir: "/data", port: 8123, login, home: "/home/ada" });
  const dashboard = dashboardEnv({ env: shared, backendPort: 8123, port: 3123, dataDir: "/data", login });
  assert.equal(backend.FACTORY_INSTANCE_ROLE, "live");
  assert.equal(dashboard.FACTORY_INSTANCE_ROLE, "live");
});

test("parseArgs understands the flags and rejects unknown ones", () => {
  assert.deepEqual(parseArgs([]), { doctor: false, reload: true, help: false });
  assert.deepEqual(parseArgs(["--", "--doctor", "--no-reload"]), { doctor: true, reload: false, help: false });
  assert.equal(parseArgs(["--help"]).help, true);
  assert.throws(() => parseArgs(["--bogus"]), /Unknown option --bogus/);
});

test("the banner prints the URL and the login", () => {
  const text = banner({ dashboardUrl: "http://127.0.0.1:3000", backendUrl: "http://127.0.0.1:8000", login, dataDir: "/data", loginFile: "/data/login.json" });
  assert.match(text, /Dashboard {2}http:\/\/127\.0\.0\.1:3000/);
  assert.match(text, /factory-ab12cd \/ s3cret/);
  assert.match(text, /saved in \/data\/login\.json/);
});
