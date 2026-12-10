// Local T3 control client. Credentials never cross the container's control channel.
import fs from "node:fs";
import { execFileSync } from "node:child_process";
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const rpcTransport = Boolean(input.rpc) || input.action === "threads";
const tokenPath = rpcTransport ? "/state/rpc-client-token" : "/state/mcp-client-token";

// The `t3 auth` CLI runs locally (and takes the server ownership lock) when no live server is
// published. Calling it while `t3 serve` is still starting makes the two race: the CLI can hold
// the lock when the server asks for it, and the server exits 78 with ServerAlreadyRunningError.
// Wait for the server to publish its runtime state and answer before issuing a token.
function serverPublished() {
  try {
    const state = JSON.parse(fs.readFileSync("/state/t3/userdata/server-runtime.json", "utf8"));
    return Number.isInteger(state.pid) && state.pid > 0;
  } catch {
    return false;
  }
}

async function waitForServer() {
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    if (serverPublished()) {
      try {
        const response = await fetch("http://127.0.0.1:3775/", {signal: AbortSignal.timeout(1_000)});
        if (response.ok) return;
      } catch {}
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("The T3 server did not publish a ready runtime state");
}

await waitForServer();
// MCP request idempotency is scoped to its session, so reuse that token. RPC and
// the shell snapshot use a short-lived session token and never the MCP subject.
const token = input.action === "threads"
  ? execFileSync("t3", ["auth", "session", "issue", "--base-dir", "/state/t3",
    "--ttl", "2m", "--token-only"], { encoding: "utf8" }).trim()
  : fs.existsSync(tokenPath) ? fs.readFileSync(tokenPath, "utf8") :
    execFileSync("t3", ["auth", "session", "issue", "--base-dir", "/state/t3",
      "--ttl", "24h", "--token-only", ...(rpcTransport ? [] : ["--subject", "mcp-client"])],
      { encoding: "utf8" }).trim();
if (input.action !== "threads" && !fs.existsSync(tokenPath)) fs.writeFileSync(tokenPath, token, { mode: 0o600 });
const origin = "http://127.0.0.1:3775";
const headers = { authorization: `Bearer ${token}`, "content-type": "application/json",
  accept: "application/json, text/event-stream" };

async function rpc(tag, payload, stream = false) {
  const response = await fetch(`${origin}/api/auth/websocket-ticket/rpc`, { method: "POST", headers });
  if (!response.ok) throw new Error(`Ticket request failed: ${response.status}`);
  const { ticket } = await response.json();
  return await new Promise((resolve, reject) => {
    const ws = new WebSocket(`ws://127.0.0.1:3775/ws?orchestrationProtocol=2&wsTicket=${encodeURIComponent(ticket)}`);
    const timer = setTimeout(() => { ws.close(); reject(new Error("RPC timed out")); }, 15000);
    ws.addEventListener("open", () => ws.send(JSON.stringify({
      _tag: "Request", id: "1", tag, payload, headers: [],
    })));
    ws.addEventListener("message", ({ data }) => {
      const value = JSON.parse(String(data));
      for (const frame of Array.isArray(value) ? value : [value]) {
        if (String(frame.requestId) !== "1") continue;
        if (stream && frame._tag === "Chunk") {
          clearTimeout(timer); ws.close(); resolve(frame.values?.[0]); return;
        }
        if (frame._tag !== "Exit") continue;
        clearTimeout(timer); ws.close();
        if (frame.exit._tag === "Success") resolve(frame.exit.value);
        else reject(new Error(JSON.stringify(frame.exit)));
      }
    });
    ws.addEventListener("error", () => { clearTimeout(timer); reject(new Error("WebSocket failed")); });
  });
}

let sequence = 0;
async function mcp(method, params) {
  const response = await fetch(`${origin}/mcp`, {
    method: "POST", headers, body: JSON.stringify({ jsonrpc: "2.0", id: ++sequence, method, params }),
  });
  if (!response.ok) throw new Error(`MCP request failed: ${response.status}`);
  const session = response.headers.get("mcp-session-id");
  if (session) headers["mcp-session-id"] = session;
  const body = await response.text();
  for (const line of body.split("\n")) {
    const text = line.startsWith("data:") ? line.slice(5).trim() : line.trim();
    if (!text.startsWith("{")) continue;
    const value = JSON.parse(text);
    if (value.error) throw new Error(JSON.stringify(value.error));
    if (value.result?.isError) throw new Error(JSON.stringify(value.result));
    if (value.result) return value.result.structuredContent ?? value.result;
  }
  throw new Error("MCP returned no result");
}

let result;
if (input.action === "threads") {
  const shell = await rpc("orchestration.subscribeShell", {}, true);
  const snapshot = shell?.snapshot;
  if (!snapshot?.threads) throw new Error("T3 shell snapshot is unavailable");
  const fields = ["id", "title", "status", "providerInstanceId", "modelSelection", "lineage",
    "latestRunId", "activeRunId", "branch", "worktreePath", "lastErrorClass", "createdAt",
    "updatedAt", "pendingRuntimeRequest"];
  result = { threads: snapshot.threads.map(thread => Object.fromEntries(fields.map(key => [key, thread[key]]))) };
} else if (input.rpc) result = await rpc(input.rpc, input.payload);
else {
  await mcp("initialize", { protocolVersion: "2024-11-05", capabilities: {},
    clientInfo: { name: "factory-automation-verification", version: "1" } });
  const initialized = await fetch(`${origin}/mcp`, { method: "POST", headers,
    body: JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" }) });
  if (!initialized.ok) throw new Error(`MCP initialization failed: ${initialized.status}`);
  result = input.tool ? await mcp("tools/call", { name: input.tool, arguments: input.arguments ?? {} })
    : await mcp("tools/list", {});
}
process.stdout.write(JSON.stringify(result));
