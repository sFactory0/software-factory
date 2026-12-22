"""The two sandbox calls the settle command needs for an enrolled Model Fallback worker (ADR 0239 decision 7).

Removable after the upgrade. Once every Builder Workspace is settled, nothing reads the enrollment files that
earlier Development Sandboxes hold, nor the T3 snapshot read here, so delete this module with the settle command.
The worker module these scripts run lives inside each sandbox, not in this repository; the scripts only name it.
"""

from __future__ import annotations

import json
from typing import Any

from ._workspace import exec_in_sandbox

# Reads or pauses one thread's enrollment. Prints "null" when the sandbox never had the runtime installed.
_STATE_SCRIPT = r'''
import json,os,pathlib,subprocess,sys
cfg=json.load(sys.stdin)
if os.environ.get("MODAL_SANDBOX_ID") != cfg["owner"]: raise RuntimeError("Sandbox identity changed")
root=pathlib.Path.home()/".local/share/software-factory/fallback-runtime"
if not (root/"model_fallback/worker.py").exists():
    print("null")
else:
    r=subprocess.run([sys.executable,"-m","model_fallback.worker",cfg["action"],cfg["owner"]],
        input=json.dumps({"thread_id":cfg["thread_id"]}),text=True,capture_output=True,cwd=root,
        env={**os.environ,"PYTHONPATH":str(root)},timeout=30)
    if r.returncode: raise RuntimeError("Recovery runtime did not respond")
    print(r.stdout)
'''

# Reads each T3 thread's settled fields and each project's id from the shell snapshot, through the sandbox's local RPC.
_THREADS_SCRIPT = r"""
import fs from 'node:fs';
import { execFileSync } from 'node:child_process';

const request = JSON.parse(fs.readFileSync(0, 'utf8'));
const baseDir = request.baseDir || '/root/.t3';
const runtime = JSON.parse(fs.readFileSync(`${baseDir}/userdata/server-runtime.json`, 'utf8'));
const origin = runtime.origin || `http://127.0.0.1:${runtime.port || 3775}`;
const bearer = execFileSync('t3', ['auth', 'session', 'issue', '--base-dir', baseDir,
  '--ttl', '2m', '--token-only'], { encoding: 'utf8', timeout: 15000 }).trim();

async function subscribeShell() {
  const response = await fetch(new URL('/api/auth/websocket-ticket/rpc', origin), {
    method: 'POST', headers: { authorization: `Bearer ${bearer}` }, signal: AbortSignal.timeout(15000),
  });
  if (!response.ok) throw new Error(`T3 authentication failed (${response.status})`);
  const { ticket } = await response.json();
  const url = new URL('/ws', origin);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  url.searchParams.set('wsTicket', ticket);
  url.searchParams.set('orchestrationProtocol', '2');
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url);
    let settled = false;
    const finish = (error, value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      ws.close();
      error ? reject(error) : resolve(value);
    };
    const timer = setTimeout(() => finish(new Error('T3 subscribeShell timed out')), 20000);
    ws.addEventListener('open', () => ws.send(JSON.stringify({
      _tag: 'Request', id: '1', tag: 'orchestration.subscribeShell', payload: {}, headers: [],
    })));
    ws.addEventListener('message', event => {
      let frames;
      try { frames = JSON.parse(String(event.data)); } catch { return; }
      for (const frame of Array.isArray(frames) ? frames : [frames]) {
        if (String(frame.requestId) !== '1') continue;
        if (frame._tag === 'Chunk') finish(null, frame.values?.[0]);
        if (frame._tag === 'Exit') {
          if (frame.exit?._tag === 'Success') finish(null, frame.exit.value);
          else finish(new Error('T3 subscribeShell rejected the operation'));
        }
      }
    });
    ws.addEventListener('error', () => finish(new Error('T3 subscribeShell connection failed')));
    ws.addEventListener('close', () => {
      if (!settled) finish(new Error('T3 subscribeShell closed before its result'));
    });
  });
}

const shell = await subscribeShell();
const snapshot = shell?.snapshot;
if (shell?.kind !== 'snapshot' || !snapshot?.threads || !snapshot?.projects) {
  throw new Error('Unsupported T3 shell snapshot');
}
process.stdout.write(JSON.stringify({
  threads: snapshot.threads.map(thread => ({
    id: thread.id, settledAt: thread.settledAt, settledOverride: thread.settledOverride,
  })),
  projects: snapshot.projects.map(project => ({ id: project.id })),
}));
"""


def _execute(sb: Any, *command: str, payload: dict[str, Any]) -> Any:
    try:
        rc, out, _err = exec_in_sandbox(sb, *command, stdin_text=json.dumps(payload), timeout=65)
        if rc:
            raise RuntimeError("Sandbox operation was not acknowledged")
        return json.loads(out)
    except Exception:
        raise RuntimeError("Sandbox T3/recovery operation failed; refresh and review before retrying") from None


def read_shell(sb: Any, base_dir: str = "/root/.t3") -> dict[str, Any]:
    """The T3 shell snapshot: each thread's id and settled fields, and each project's id."""
    return _execute(sb, "node", "--input-type=module", "-e", _THREADS_SCRIPT, payload={"baseDir": base_dir})


def read_threads(sb: Any) -> list[dict[str, Any]]:
    """The sandbox's T3 threads, each with the id and the settled fields the settle test reads."""
    return read_shell(sb)["threads"]


def fallback_state(sb: Any, owner: str, thread_id: str, *, pause: bool = False) -> dict[str, Any] | None:
    """The thread's enrollment (None when there is none). With ``pause``, the worker is paused and its result returned."""
    return _execute(sb, "python3", "-c", _STATE_SCRIPT,
                    payload={"owner": owner, "thread_id": thread_id, "action": "pause" if pause else "status"})
