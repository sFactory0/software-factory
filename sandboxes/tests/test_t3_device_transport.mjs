import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import {
  discover,
  exchange,
  identity,
  instanceList,
  main,
  operate,
  request,
  responseBody,
  rpcSession,
  safeAuth,
  safeError,
  signer,
  ticketAndSocket,
} from "../sandbox/t3_device_client/transport.mjs";
import {
  pairingTarget,
  parseProbe,
  probe,
  probeCommand,
  run as runAccess,
} from "../sandbox/t3_device_client/access.mjs";

const decodeJwt = (proof) => JSON.parse(Buffer.from(proof.split(".")[1], "base64url").toString());
const NATIVE_T3 = fs.existsSync("/opt/t3/t3") ? "/opt/t3/t3" : null;

async function freePort() {
  return await new Promise((resolve, reject) => {
    const server = net.createServer();
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      server.close((err) => (err ? reject(err) : resolve(port)));
    });
  });
}

async function readBody(req) {
  let body = "";
  for await (const chunk of req) body += chunk;
  return body;
}

function cleanEnv(extraHome) {
  const env = { ...process.env, HOME: extraHome };
  for (const key of Object.keys(env)) {
    if (/TOKEN|SECRET|PASSWORD|CREDENTIAL|API_KEY|PRIVATE_KEY/i.test(key) || ["T3CODE_HOME", "T3_HOME", "NODE_OPTIONS"].includes(key)) {
      delete env[key];
    }
  }
  return env;
}

function processStat(pid) {
  try {
    const raw = fs.readFileSync(`/proc/${pid}/stat`, "utf8");
    const tail = raw.slice(raw.lastIndexOf(")") + 1).trim().split(/\s+/);
    return { state: tail[0], ppid: Number(tail[1]) };
  } catch {
    return null;
  }
}

function processAlive(pid) {
  const stat = processStat(pid);
  return stat !== null && stat.state !== "Z" && stat.state !== "X";
}

function descendantPids(root) {
  if (!fs.existsSync("/proc")) return new Set();
  const children = new Map();
  for (const name of fs.readdirSync("/proc")) {
    if (!/^\d+$/.test(name)) continue;
    const stat = processStat(Number(name));
    if (!stat || !Number.isFinite(stat.ppid)) continue;
    if (!children.has(stat.ppid)) children.set(stat.ppid, []);
    children.get(stat.ppid).push(Number(name));
  }
  const found = new Set();
  const stack = [...(children.get(root) ?? [])];
  while (stack.length) {
    const pid = stack.pop();
    if (found.has(pid)) continue;
    found.add(pid);
    stack.push(...(children.get(pid) ?? []));
  }
  return found;
}

function signalPid(pid, signal) {
  if (!processAlive(pid)) return;
  try {
    process.kill(pid, signal);
  } catch {}
}

async function stopProcessTree(child, { graceMs = 5000 } = {}) {
  const root = child.pid;
  if (!root || !processAlive(root)) return;
  const known = descendantPids(root);
  signalPid(root, "SIGTERM");
  for (const pid of known) signalPid(pid, "SIGTERM");
  const deadline = Date.now() + graceMs;
  while (Date.now() < deadline) {
    if (processAlive(root)) {
      for (const pid of descendantPids(root)) {
        if (known.has(pid)) continue;
        known.add(pid);
        signalPid(pid, "SIGTERM");
      }
    }
    if (!processAlive(root) && ![...known].some(processAlive)) break;
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  if (processAlive(root)) {
    for (const pid of descendantPids(root)) known.add(pid);
    signalPid(root, "SIGKILL");
  }
  for (const pid of known) signalPid(pid, "SIGKILL");
  if (child.exitCode === null && child.signalCode === null) {
    await Promise.race([
      new Promise((resolve) => child.once("exit", resolve)),
      new Promise((resolve) => setTimeout(resolve, 2000)),
    ]);
  }
}

test("DPoP nonce challenge creates a fresh proof with htu, htm and ath", async () => {
  const originalFetch = globalThis.fetch;
  const proofs = [];
  globalThis.fetch = async (_url, init) => {
    proofs.push(init.headers.get("dpop"));
    if (proofs.length === 1) return new Response("{}", { status: 401, headers: { "dpop-nonce": "nonce-1" } });
    return new Response('{"ok":true}', { status: 200 });
  };
  try {
    const key = signer(identity());
    const response = await request(
      "https://example.test/oauth/token?discard=1",
      { method: "POST", headers: { authorization: "Bearer access" } },
      (nonce) => key.proof("POST", "https://example.test/oauth/token", "access", nonce),
    );
    assert.deepEqual(await responseBody(response), { ok: true });
    assert.equal(proofs.length, 2);
    assert.notEqual(proofs[0], proofs[1]);
    const claims = decodeJwt(proofs[1]);
    assert.equal(claims.nonce, "nonce-1");
    assert.equal(claims.htm, "POST");
    assert.equal(claims.htu, "https://example.test/oauth/token");
    assert.equal(typeof claims.ath, "string");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("ticketAndSocket sets orchestrationProtocol=2 and falls back on 404 ticket route", async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), dpop: decodeJwt(init.headers.get("dpop")) });
    if (String(url).endsWith("/api/auth/websocket-ticket/rpc")) return new Response("{}", { status: 404 });
    return new Response(JSON.stringify({ ticket: "ws-ticket-1", expiresAt: "2030-01-01T00:00:00Z" }), { status: 200 });
  };
  try {
    const key = signer(identity());
    const wsUrl = new URL(await ticketAndSocket({ httpBaseUrl: "https://host.test", wsBaseUrl: "wss://host.test" }, "access-1", key));
    assert.equal(calls.length, 2);
    assert.equal(calls[0].dpop.htu, "https://host.test/api/auth/websocket-ticket/rpc");
    assert.equal(calls[1].dpop.htu, "https://host.test/api/auth/websocket-ticket");
    assert.equal(wsUrl.pathname, "/ws");
    assert.equal(wsUrl.searchParams.get("wsTicket"), "ws-ticket-1");
    assert.equal(wsUrl.searchParams.get("orchestrationProtocol"), "2");
    const wsProof = decodeJwt(wsUrl.searchParams.get("dpop"));
    assert.equal(wsProof.htm, "GET");
    assert.equal(wsProof.htu, "https://host.test/ws");
    assert.equal(typeof wsProof.ath, "string");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("Effect RPC WebSocket uses string ids, headers:[], batched Exit, Chunk+Interrupt, and Defect", async () => {
  const original = globalThis.WebSocket;
  const sent = [];
  class ScriptedSocket {
    static OPEN = 1;
    readyState = 1;
    listeners = new Map();
    constructor(url) { this.url = url; queueMicrotask(() => this.emit("open", {})); }
    addEventListener(name, callback) {
      const list = this.listeners.get(name) || [];
      list.push(callback);
      this.listeners.set(name, list);
    }
    emit(name, event) { for (const cb of this.listeners.get(name) || []) cb(event); }
    send(text) {
      const frame = JSON.parse(text);
      sent.push(frame);
      if (frame._tag === "Request" && frame.tag === "server.getConfig") {
        assert.equal(typeof frame.id, "string");
        assert.deepEqual(frame.headers, []);
        queueMicrotask(() => this.emit("message", {
          data: JSON.stringify([{ _tag: "Exit", requestId: frame.id, exit: { _tag: "Success", value: { ok: true } } }]),
        }));
      } else if (frame._tag === "Request" && frame.tag === "provider.auth.subscribe") {
        queueMicrotask(() => this.emit("message", {
          data: JSON.stringify([{ _tag: "Chunk", requestId: frame.id, values: [{ instanceId: "codex", phase: "idle", flowId: null }] }]),
        }));
      } else if (frame._tag === "Request" && frame.tag === "trigger.defect") {
        queueMicrotask(() => this.emit("message", { data: JSON.stringify({ _tag: "Defect", defect: "boom" }) }));
      }
    }
    close() { this.readyState = 3; this.emit("close", {}); }
  }
  globalThis.WebSocket = ScriptedSocket;
  try {
    const client = await rpcSession("wss://host.test/ws?wsTicket=short-lived&orchestrationProtocol=2");
    assert.deepEqual(await client.call("server.getConfig", {}), { ok: true });
    assert.deepEqual(await client.call("provider.auth.subscribe", { instanceId: "codex" }, true), { instanceId: "codex", phase: "idle", flowId: null });
    assert.ok(sent.some((frame) => frame._tag === "Interrupt" && frame.requestId === "2"));
    await assert.rejects(() => client.call("trigger.defect", {}), (error) => error.code === "protocol");
    client.close();
  } finally {
    globalThis.WebSocket = original;
  }
});

test("auth response sanitizer binds attempts while preserving safe idle snapshots", () => {
  const auth = safeAuth({
    instanceId: "codex", phase: "waiting", flowId: "flow-1", expiresAt: "2030-01-01T00:00:00Z",
    authorizationUrl: "https://auth.openai.com/authorize?client_id=client&token=secret&state=opaque",
    message: "provider returned a raw credential: secret",
  });
  assert.equal(auth.message, "Sign-in is waiting for the operator.");
  assert.match(auth.authorizationUrl, /client_id=client/);
  assert.match(auth.authorizationUrl, /state=opaque/);
  assert.doesNotMatch(auth.authorizationUrl, /secret/);
  assert.throws(() => safeAuth({ instanceId: "codex", phase: "succeeded", flowId: null }, { instanceId: "codex", flowId: "old" }), /different sign-in attempt/);
  assert.throws(() => safeAuth({ instanceId: "codex", phase: "succeeded", flowId: "other" }, { instanceId: "codex", flowId: "old" }), /different sign-in attempt/);
  assert.throws(() => safeAuth({ instanceId: "other", phase: "idle", flowId: null }, { instanceId: "codex", flowId: "old" }), /different sign-in attempt/);
  assert.throws(() => safeAuth({ instanceId: "codex", phase: "idle", flowId: "other" }, { instanceId: "codex", flowId: "old" }), /different sign-in attempt/);
  const idle = safeAuth({ instanceId: "codex", phase: "idle", flowId: null }, { instanceId: "codex", flowId: "old" });
  assert.deepEqual(idle, { instanceId: "codex", phase: "idle", flowId: null, authorizationUrl: null, expiresAt: null, message: null });
});

test("instance discovery retains native Codex providers and respects setup defaults", () => {
  const instances = instanceList({
    settings: {
      providerInstances: {
        codex_managed: { config: { setupMode: "managed" } },
        codex_default: { config: {} },
        unrelated: { config: { setupMode: "managed" } },
      },
    },
    providers: [
      { instanceId: "codex_managed", driver: "codex", setup: { canAuthenticate: true } },
      { instanceId: "codex_default", driver: "codex", setup: { canAuthenticate: true } },
      { instanceId: "codex_builtin", driver: "codex", setup: { canAuthenticate: true } },
      { instanceId: "unrelated", driver: "claudeAgent", setup: { canAuthenticate: true } },
    ],
  });
  assert.deepEqual(instances.map(({ instanceId, managed }) => [instanceId, managed]), [
    ["codex_managed", true], ["codex_default", false], ["codex_builtin", false],
  ]);
});

test("safeError classifies nested connect_approval_pending with verification code", () => {
  const key = signer(identity());
  const err = safeError(403, { _tag: "EnvironmentConnectApprovalPendingError", error: { code: "connect_approval_pending" } }, key.thumbprint);
  assert.equal(err.code, "approval_required");
  assert.match(err.approval_code, /^[2-9A-HJ-NP-Z]{4}-[2-9A-HJ-NP-Z]{4}$/);
});

test("malformed RPC auth state and untrusted public CLI sessions are rejected safely", async () => {
  assert.throws(() => safeAuth({ phase: "unknown", secret: "upstream-token" }), (error) => {
    assert.equal(error.code, "protocol");
    assert.doesNotMatch(error.message, /upstream-token/);
    return true;
  });
  await assert.rejects(
    () => main({
      operation: "operate", accessToken: "tok", environmentId: "env-1", identity: identity(),
      action: "inspect", session: { environmentId: "env-1", httpBaseUrl: "http://127.0.0.1:9999", wsBaseUrl: "ws://127.0.0.1:9999" },
      localEndpoint: { httpBaseUrl: "http://127.0.0.1:9999", wsBaseUrl: "ws://127.0.0.1:9999" },
    }),
    (error) => error.code === "protocol",
  );
});

test("relay bootstrap uses /v1/client/dpop-token, environment-bootstrap type, rebootstrap on expiry, and read-only retry", async () => {
  const requests = [];
  let hostPort = 0;
  let ticketStatus = 200;
  let hostWsCount = 0;
  const hostServer = http.createServer(async (req, res) => {
    const body = await readBody(req);
    requests.push({ target: "host", method: req.method, url: req.url, body });
    if (req.url === "/.well-known/t3/environment") {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({ environmentId: "env-1", label: "Host", serverVersion: "0.1.11" }));
      return;
    }
    if (req.url === "/oauth/token") {
      const form = new URLSearchParams(body);
      assert.equal(form.get("subject_token_type"), "urn:t3:params:oauth:token-type:environment-bootstrap");
      assert.equal(form.get("scope"), "providers:manage orchestration:read");
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({ access_token: "host-access-2", issued_token_type: "urn:ietf:params:oauth:token-type:access_token", token_type: "DPoP", expires_in: 3600, scope: "providers:manage orchestration:read" }));
      return;
    }
    if (req.url === "/api/auth/websocket-ticket/rpc") {
      if (ticketStatus !== 200) {
        ticketStatus = 200;
        res.writeHead(401, { "content-type": "application/json" });
        res.end(JSON.stringify({ code: "auth_invalid" }));
        return;
      }
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({ ticket: "ticket-1", expiresAt: "2030-01-01T00:00:00Z" }));
      return;
    }
    res.writeHead(404).end();
  });
  await new Promise((resolve) => hostServer.listen(0, "127.0.0.1", resolve));
  hostPort = hostServer.address().port;

  const relayServer = http.createServer(async (req, res) => {
    const body = await readBody(req);
    requests.push({ target: "relay", method: req.method, url: req.url, body });
    if (req.url === "/v1/environments") {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({
        environments: [{
          environmentId: "env-1", label: "Host", linkedAt: "2026-01-01T00:00:00Z",
          endpoint: { providerKind: "t3_relay", httpBaseUrl: `http://127.0.0.1:${hostPort}`, wsBaseUrl: `ws://127.0.0.1:${hostPort}/ws` },
        }],
      }));
      return;
    }
    if (req.url === "/v1/client/dpop-token") {
      const form = new URLSearchParams(body);
      assert.equal(form.get("scope"), "environment:connect");
      assert.equal(form.get("client_id"), "t3-web");
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({ access_token: "relay-dpop-1", issued_token_type: "urn:ietf:params:oauth:token-type:access_token", token_type: "DPoP", expires_in: 300, scope: "environment:connect" }));
      return;
    }
    if (req.url === "/v1/environments/env-1/connect") {
      const payload = JSON.parse(body);
      assert.equal(typeof payload.clientProofKeyThumbprint, "string");
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({
        environmentId: "env-1", credential: "bootstrap-cred-1", expiresAt: "2030-01-01T00:00:00Z",
        endpoint: { providerKind: "t3_relay", httpBaseUrl: `http://127.0.0.1:${hostPort}`, wsBaseUrl: `ws://127.0.0.1:${hostPort}/ws` },
      }));
      return;
    }
    res.writeHead(404).end();
  });
  await new Promise((resolve) => relayServer.listen(0, "127.0.0.1", resolve));
  const relayPort = relayServer.address().port;
  const relayBaseUrl = `http://127.0.0.1:${relayPort}`;

  const originalWs = globalThis.WebSocket;
  class FakeWs {
    static OPEN = 1;
    readyState = 1;
    listeners = new Map();
    constructor() { hostWsCount += 1; queueMicrotask(() => this.emit("open", {})); }
    addEventListener(name, cb) { const l = this.listeners.get(name) || []; l.push(cb); this.listeners.set(name, l); }
    emit(name, ev) { for (const cb of this.listeners.get(name) || []) cb(ev); }
    send(text) {
      const frame = JSON.parse(text);
      if (frame._tag !== "Request") return;
      if (frame.tag === "server.getConfig") {
        queueMicrotask(() => this.emit("message", {
          data: JSON.stringify([{
            _tag: "Exit", requestId: frame.id,
            exit: { _tag: "Success", value: { settings: { providerInstances: { codex: { config: { setupMode: "managed" } } } }, providers: [{ instanceId: "codex", driver: "codex", setup: { canAuthenticate: true }, auth: { status: "unauthenticated" } }] } },
          }]),
        }));
      } else if (frame.tag === "provider.auth.start") {
        queueMicrotask(() => this.emit("close", {}));
      }
    }
    close() { this.readyState = 3; this.emit("close", {}); }
  }
  globalThis.WebSocket = FakeWs;
  try {
    const id = identity();
    const hosts = await discover("acct-jwt", { relayBaseUrl });
    assert.deepEqual(hosts, [{ environment_id: "env-1", name: "Host" }]);

    // Expired saved session must rebootstrap via relay, never access_token renewal.
    const expiredSession = {
      environmentId: "env-1", httpBaseUrl: `http://127.0.0.1:${hostPort}`,
      wsBaseUrl: `ws://127.0.0.1:${hostPort}/ws`, accessToken: "old-token", expiresAt: Date.now() - 1000,
    };
    const inspected = await operate(
      { operation: "operate", accessToken: "acct-jwt", environmentId: "env-1", identity: id, session: expiredSession, action: "inspect", payload: {} },
      { relayBaseUrl },
    );
    assert.equal(inspected.instances[0].managed, true);
    assert.equal(inspected.session.accessToken, "host-access-2");
    assert.ok(requests.some((r) => r.target === "relay" && r.url === "/v1/client/dpop-token"));

    // 401 unauthorized on read-only inspect triggers one rebootstrap retry.
    ticketStatus = 401;
    const beforeBootstrap = requests.filter((r) => r.url === "/v1/client/dpop-token").length;
    await operate(
      { operation: "operate", accessToken: "acct-jwt", environmentId: "env-1", identity: id, session: inspected.session, action: "inspect", payload: {} },
      { relayBaseUrl },
    );
    assert.equal(requests.filter((r) => r.url === "/v1/client/dpop-token").length, beforeBootstrap + 1);

    // Mutating start must never replay after socket failure.
    const wsBeforeStart = hostWsCount;
    await assert.rejects(
      () => operate(
        { operation: "operate", accessToken: "acct-jwt", environmentId: "env-1", identity: id, session: inspected.session, action: "start", payload: { instanceId: "codex" } },
        { relayBaseUrl },
      ),
      (err) => err.code === "offline",
    );
    assert.equal(hostWsCount, wsBeforeStart + 1);
  } finally {
    globalThis.WebSocket = originalWs;
    relayServer.close();
    hostServer.close();
  }
});

test("isolated native T3 v0.1.11 server handles pairing exchange, minimal scopes, RPC frames, and setup errors", { skip: !NATIVE_T3 }, async () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "t3-transport-native-"));
  const homeDir = path.join(tmpDir, "home");
  const baseDir = path.join(tmpDir, "t3");
  const workspaceDir = path.join(tmpDir, "workspace");
  fs.mkdirSync(path.join(baseDir, "userdata"), { recursive: true });
  fs.mkdirSync(homeDir, { recursive: true });
  fs.mkdirSync(workspaceDir, { recursive: true });

  const instances = Object.fromEntries(
    ["claudeAgent", "antigravity", "opencode", "cursor", "grok", "fx", "kiro", "muse", "pi"].map((name) => [
      name, { driver: name, enabled: false, binaryPath: "/bin/false" },
    ]),
  );
  instances.codex = { driver: "codex", enabled: true, binaryPath: "/bin/false", homePath: path.join(tmpDir, "managed"), config: { setupMode: "managed" } };
  instances["codex-manual"] = { driver: "codex", enabled: true, binaryPath: "/bin/false", homePath: path.join(tmpDir, "manual"), config: { setupMode: "existing" } };
  fs.writeFileSync(path.join(baseDir, "userdata/settings.json"), JSON.stringify({
    providerInstances: instances, enableProviderUpdateChecks: false, autoResumeLimitedThreads: false, snoozeLimitedThreads: false,
  }));

  const env = cleanEnv(homeDir);
  const version = execFileSync(NATIVE_T3, ["--version"], { env, encoding: "utf8" });
  if (!version.includes("0.1.11")) return;

  const port = await freePort();
  const server = spawn(NATIVE_T3, ["serve", "--base-dir", baseDir, "--port", String(port), "--host", "127.0.0.1", "--no-browser"], {
    cwd: workspaceDir, env, stdio: "ignore",
  });
  try {
    const deadline = Date.now() + 30000;
    while (!fs.existsSync(path.join(baseDir, "userdata/server-runtime.json"))) {
      assert.equal(server.exitCode, null, "native T3 exited during startup");
      assert.ok(Date.now() < deadline, "native T3 startup timed out");
      await new Promise((r) => setTimeout(r, 100));
    }
    const httpBaseUrl = `http://127.0.0.1:${port}`;
    const wsBaseUrl = `ws://127.0.0.1:${port}/ws`;
    const descriptorBody = await (await fetch(`${httpBaseUrl}/.well-known/t3/environment`)).json();
    const environmentId = descriptorBody.environmentId;
    const localEndpoint = { httpBaseUrl, wsBaseUrl };

    const fullPairing = JSON.parse(execFileSync(NATIVE_T3, [
      "auth", "pairing", "create", "--base-dir", baseDir, "--scope", "providers:manage", "--scope", "orchestration:read", "--json",
    ], { env, encoding: "utf8" }));
    const id = identity();

    // Real /oauth/token bootstrap exchange -> websocket ticket -> server.getConfig + provider.auth.subscribe
    const inspected = await operate(
      { operation: "operate", accessToken: fullPairing.credential, environmentId, identity: id, session: null, action: "inspect", payload: { instanceId: "codex" } },
      { localEndpoint },
    );
    assert.deepEqual(inspected.instances.map((i) => [i.instanceId, i.managed]), [["codex", true], ["codex-manual", false]]);
    assert.deepEqual(inspected.auth, { instanceId: "codex", phase: "idle", flowId: null, authorizationUrl: null, expiresAt: null, message: null });

    // Stale flowId poll preserves safe idle snapshot; stale cancel surfaces ProviderSetupError safely.
    const polled = await operate(
      { operation: "operate", accessToken: fullPairing.credential, environmentId, identity: id, session: inspected.session, action: "poll", payload: { instanceId: "codex", flowId: "stale-flow" } },
      { localEndpoint },
    );
    assert.equal(polled.auth.phase, "idle");
    assert.equal(polled.auth.flowId, null);

    await assert.rejects(
      () => operate(
        { operation: "operate", accessToken: fullPairing.credential, environmentId, identity: id, session: inspected.session, action: "cancel", payload: { instanceId: "codex", flowId: "stale-flow" } },
        { localEndpoint },
      ),
      (err) => err.code === "protocol",
    );

    const loggedOut = await operate(
      { operation: "operate", accessToken: fullPairing.credential, environmentId, identity: id, session: inspected.session, action: "logout", payload: { instanceId: "codex" } },
      { localEndpoint },
    );
    assert.equal(loggedOut.auth.phase, "idle");

    await assert.rejects(
      () => operate(
        { operation: "operate", accessToken: fullPairing.credential, environmentId, identity: id, session: inspected.session, action: "logout", payload: { instanceId: "codex-manual" } },
        { localEndpoint },
      ),
      (err) => err.code === "unsupported",
    );

    // Minimal scope check: pairing with only orchestration:read is rejected at exchange for operate,
    // and an orchestration:read-only session may call server.getConfig but is rejected on provider.auth.subscribe.
    const readOnlyPairing = JSON.parse(execFileSync(NATIVE_T3, [
      "auth", "pairing", "create", "--base-dir", baseDir, "--scope", "orchestration:read", "--json",
    ], { env, encoding: "utf8" }));
    const idReadOnly = identity();
    await assert.rejects(
      () => operate(
        { operation: "operate", accessToken: readOnlyPairing.credential, environmentId, identity: idReadOnly, session: null, action: "inspect", payload: {} },
        { localEndpoint },
      ),
      (err) => err.code === "unauthorized",
    );
    const readOnlyPairing2 = JSON.parse(execFileSync(NATIVE_T3, [
      "auth", "pairing", "create", "--base-dir", baseDir, "--scope", "orchestration:read", "--json",
    ], { env, encoding: "utf8" }));
    const readProof = signer(idReadOnly);
    const readAccess = await exchange(httpBaseUrl, readOnlyPairing2.credential, "urn:t3:params:oauth:token-type:environment-bootstrap", readProof, "orchestration:read", true);
    const readWsUrl = await ticketAndSocket({ httpBaseUrl, wsBaseUrl }, readAccess.access_token, readProof, true);
    const readRpc = await rpcSession(readWsUrl);
    try {
      const cfg = await readRpc.call("server.getConfig", {});
      assert.equal(instanceList(cfg).length, 2);
      await assert.rejects(
        () => readRpc.call("provider.auth.subscribe", { instanceId: "codex" }, true),
        (err) => err.code === "unauthorized",
      );
    } finally {
      readRpc.close();
    }

    const accessPairing = JSON.parse(execFileSync(NATIVE_T3, [
      "auth", "pairing", "create", "--base-dir", baseDir,
      "--scope", "terminal:read", "--scope", "terminal:operate", "--scope", "orchestration:read", "--json",
    ], { env, encoding: "utf8" }));
    const probed = await probe({
      pairingUrl: `${httpBaseUrl}/pair#token=${encodeURIComponent(accessPairing.credential)}`,
      allowLoopback: true,
    });
    assert.equal(probed.environment.environmentId, environmentId);
    assert.equal(probed.device.os, "Linux");
    assert.equal(probed.device.tools.curl, true);
    const accessRun = await runAccess({
      origin: probed.session.httpBaseUrl,
      identity: probed.identity,
      session: probed.session,
      command: "printf 'ACCESS-OK\\n'",
      timeout: 30000,
      allowLoopback: true,
    });
    assert.match(accessRun.output, /ACCESS-OK/);
    assert.equal(accessRun.exit_code, 0);
    // A command that reads stdin, as the device's ssh-based status check does, must not swallow the done marker.
    const stdinRun = await runAccess({
      origin: probed.session.httpBaseUrl,
      identity: probed.identity,
      session: probed.session,
      command: "cat; printf 'STDIN-OK\\n'",
      timeout: 30000,
      allowLoopback: true,
    });
    assert.match(stdinRun.output, /STDIN-OK/);
    assert.equal(stdinRun.exit_code, 0);
  } finally {
    await stopProcessTree(server);
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});


test("stopProcessTree kills a SIGTERM-ignoring child and its descendant", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "t3-stop-tree-"));
  const script = path.join(dir, "tree.mjs");
  const pidFile = path.join(dir, "pids.json");
  const childProgram = 'process.on("SIGTERM", () => {}); setInterval(() => {}, 1000);';
  fs.writeFileSync(script, [
    'import {spawn} from "node:child_process";',
    'import fs from "node:fs";',
    "const pidFile = process.argv[2];",
    'process.on("SIGTERM", () => {});',
    `const child = spawn(process.execPath, ["-e", ${JSON.stringify(childProgram)}], {stdio: "ignore"});`,
    "fs.writeFileSync(pidFile, JSON.stringify({parent: process.pid, child: child.pid}));",
    "setInterval(() => {}, 1000);",
  ].join("\n"));
  const tree = spawn(process.execPath, [script, pidFile], { stdio: "ignore" });
  let pids = null;
  try {
    const deadline = Date.now() + 5000;
    while (Date.now() < deadline) {
      try {
        const value = JSON.parse(fs.readFileSync(pidFile, "utf8"));
        if (value.parent && value.child) {
          pids = value;
          break;
        }
      } catch {}
      await new Promise((resolve) => setTimeout(resolve, 25));
    }
    assert.ok(pids, "the synthetic process tree must start");
    await stopProcessTree(tree, { graceMs: 100 });
    for (const pid of [pids.parent, pids.child]) {
      const end = Date.now() + 3000;
      while (processAlive(pid) && Date.now() < end) {
        await new Promise((resolve) => setTimeout(resolve, 25));
      }
      assert.equal(processAlive(pid), false, `process ${pid} survived cleanup`);
    }
  } finally {
    for (const pid of [pids?.parent, pids?.child, tree.pid]) {
      if (pid && processAlive(pid)) signalPid(pid, "SIGKILL");
    }
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("pairing target accepts direct, query, and hosted pairing URLs", () => {
  assert.deepEqual(pairingTarget("https://remote.example.com/pair#token=pairing-token"), {
    origin: "https://remote.example.com", token: "pairing-token", allowLoopback: false,
  });
  assert.deepEqual(pairingTarget("https://remote.example.com/pair?token=query-token"), {
    origin: "https://remote.example.com", token: "query-token", allowLoopback: false,
  });
  const hosted = pairingTarget("https://app.t3.codes/pair?host=https%3A%2F%2Fdesktop.example.com&token=hosted-token");
  assert.equal(hosted.origin, "https://desktop.example.com");
  assert.equal(hosted.token, "hosted-token");
  assert.throws(() => pairingTarget("ftp://remote.example.com/pair#token=x"), (error) => error.code === "protocol");
  assert.throws(() => pairingTarget("https://remote.example.com/pair"), (error) => error.code === "protocol");
});

test("plain HTTP pairing needs the exact verified Tailscale IPv4 origin", () => {
  const tailnet = "http://100.100.100.100:3773";
  assert.deepEqual(pairingTarget(`${tailnet}/pair#token=tailnet-token`, { tailnetOrigin: tailnet }), {
    origin: tailnet, token: "tailnet-token", allowLoopback: false,
  });
  const hosted = pairingTarget("https://app.t3.codes/pair?host=http%3A%2F%2F100.100.100.100%3A3773&token=hosted-token", { tailnetOrigin: tailnet });
  assert.equal(hosted.origin, tailnet);
  assert.equal(hosted.token, "hosted-token");
  // Without a verified origin the URL is refused before any request, as before this policy existed.
  assert.throws(() => pairingTarget(`${tailnet}/pair#token=t`), (error) => error.code === "protocol");
  // A different verified origin does not transfer trust to this one.
  assert.throws(() => pairingTarget(`${tailnet}/pair#token=t`, { tailnetOrigin: "http://100.100.100.101:3773" }), (error) => error.code === "protocol");
});

test("plain HTTP is refused outside the Tailscale range and for domain names, even when verified", () => {
  // The Tailscale range is 100.64.0.0/10, so its edges are the first and last accepted octets.
  const cases = [
    ["100.64.0.1", true],
    ["100.127.255.254", true],
    ["100.63.255.255", false],
    ["100.128.0.1", false],
    ["192.168.1.20", false],
    ["device.example.com", false],
  ];
  for (const [host, accepted] of cases) {
    const origin = `http://${host}:3773`;
    const attempt = () => pairingTarget(`${origin}/pair#token=t`, { tailnetOrigin: origin });
    if (accepted) assert.equal(attempt().origin, origin, host);
    else assert.throws(attempt, (error) => error.code === "protocol", host);
  }
});

test("plain HTTP session sockets refuse an unverified origin before any request", async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url) => {
    calls.push(String(url));
    return new Response(JSON.stringify({ ticket: "ws-ticket-1" }), { status: 200 });
  };
  try {
    const key = signer(identity());
    const session = { httpBaseUrl: "http://100.100.100.100:3773", wsBaseUrl: "ws://100.100.100.100:3773" };
    const socket = new URL(await ticketAndSocket(session, "access-1", key, false, "http://100.100.100.100:3773"));
    assert.equal(socket.protocol, "ws:");
    assert.equal(socket.host, "100.100.100.100:3773");
    assert.equal(calls.length, 1);
    await assert.rejects(() => ticketAndSocket(session, "access-1", key), (error) => error.code === "protocol");
    await assert.rejects(
      () => ticketAndSocket(session, "access-1", key, false, "http://100.100.100.101:3773"),
      (error) => error.code === "protocol",
    );
    assert.equal(calls.length, 1, "an unverified plain origin must not receive a ticket request");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("probe output parses the device details and never uses a literal begin marker in the command", () => {
  const command = probeCommand();
  assert.ok(command.includes("'__SF_PROBE_' 'BEGIN__'"));
  assert.ok(command.includes("'__SF_PROBE_' 'END__'"));
  assert.ok(!command.includes("__SF_PROBE_BEGIN__"));
  const output = [
    "root@box:/# printf '__SF_PROBE_' 'BEGIN__'",
    "__SF_PROBE_BEGIN__",
    "os=Linux",
    "arch=x86_64",
    "hostname=box",
    "user=owner",
    "home=/home/owner",
    "tool.curl=yes",
    "tool.openssl=yes",
    "tool.ssh-keygen=yes",
    "tool.ssh=yes",
    "tool.git=no",
    "tool.docker=yes",
    "tool.openshell=no",
    "tool.docker_running=yes",
    "tool.landlock=yes",
    "tool.tailscale_ssh=yes",
    "__SF_PROBE_END__",
  ].join("\n");
  assert.deepEqual(parseProbe(output), {
    os: "Linux", arch: "x86_64", hostname: "box", user: "owner", home: "/home/owner", t3Version: null,
    tools: { curl: true, openssl: true, sshKeygen: true, ssh: true, git: false, docker: true, dockerRunning: true, openshell: false, landlock: true, tailscaleSsh: true },
  });
  assert.throws(() => parseProbe("no markers"), (error) => error.code === "unsupported");
});
