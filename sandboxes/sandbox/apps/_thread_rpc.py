"""T3 thread state changes dispatched through the authenticated local WebSocket RPC."""

from __future__ import annotations

import json
from typing import Any
import uuid

from ._workspace import exec_in_sandbox

_DISPATCH_NODE_SCRIPT = r"""
const fs = require("fs");
const { execFileSync } = require("child_process");

const cfg = JSON.parse(fs.readFileSync(0, "utf8"));
const baseDir = cfg.baseDir || "/root/.t3";
const runtime = JSON.parse(fs.readFileSync(`${baseDir}/userdata/server-runtime.json`, "utf8"));
const origin = runtime.origin || `http://127.0.0.1:${runtime.port || 3775}`;

async function main() {
  const bearer = execFileSync(
    "t3",
    ["auth", "session", "issue", "--base-dir", baseDir, "--ttl", "2m", "--token-only"],
    { encoding: "utf8" },
  ).trim();
  const ticketRes = await fetch(new URL("/api/auth/websocket-ticket/rpc", origin).href, {
    method: "POST",
    headers: { authorization: `Bearer ${bearer}` },
  });
  if (!ticketRes.ok) throw new Error(`websocket-ticket failed: ${ticketRes.status}`);
  const { ticket } = await ticketRes.json();
  const wsUrl = new URL("/ws", origin);
  wsUrl.protocol = wsUrl.protocol === "https:" ? "wss:" : "ws:";
  wsUrl.searchParams.set("wsTicket", ticket);
  wsUrl.searchParams.set("orchestrationProtocol", "2");

  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      try { ws.close(); } catch (_) {}
      reject(new Error(`Timed out waiting for ${cfg.command.type} RPC response`));
    }, 15000);
    const ws = new WebSocket(wsUrl.href);
    ws.addEventListener("open", () => {
      ws.send(JSON.stringify({
        _tag: "Request",
        id: "1",
        tag: "orchestration.dispatchCommand",
        payload: cfg.command,
        headers: [],
      }));
    });
    ws.addEventListener("message", (evt) => {
      let decoded;
      try {
        decoded = JSON.parse(typeof evt.data === "string" ? evt.data : Buffer.from(evt.data).toString("utf8"));
      } catch (_) {
        return;
      }
      for (const frame of Array.isArray(decoded) ? decoded : [decoded]) {
        if (frame && frame._tag === "Exit" && String(frame.requestId) === "1") {
          clearTimeout(timer);
          try { ws.close(); } catch (_) {}
          if (frame.exit && frame.exit._tag === "Success") resolve();
          else reject(new Error(`${cfg.command.type} failed: ${JSON.stringify(frame.exit)}`));
          return;
        }
      }
    });
    ws.addEventListener("error", (err) => {
      clearTimeout(timer);
      reject(new Error(err?.message || "WebSocket error"));
    });
  });
}

main().catch((err) => {
  process.stderr.write((err && err.stack ? err.stack : String(err)) + "\n");
  process.exit(1);
});
"""


def dispatch_thread_command(sb: Any, command: dict[str, Any]) -> None:
    """Sends one orchestration command to the sandbox's T3 server; raises when it is refused."""
    payload = json.dumps({"baseDir": "/root/.t3", "command": {"commandId": str(uuid.uuid4()), **command}})
    rc, out, err = exec_in_sandbox(sb, "node", "-e", _DISPATCH_NODE_SCRIPT, stdin_text=payload, timeout=30)
    if rc != 0:
        raise RuntimeError(err.strip() or out.strip() or f"{command.get('type')} RPC failed")


def settle_thread(sb: Any, thread_id: str) -> None:
    """Marks a T3 thread settled: its conversation, worktree, and project all stay as they were."""
    dispatch_thread_command(sb, {"type": "thread.settle", "threadId": thread_id})
