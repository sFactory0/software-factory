"""A fake Modal sandbox that hosts several Builder Workspaces, for coordinator tests."""

from __future__ import annotations

import json
import threading
from unittest.mock import MagicMock


class MultiAppFakeSandbox:
    """Fake Modal sandbox simulating multiple apps, T3 projects/threads, and port config."""

    def __init__(self, sandbox_id: str = "sb-1", *, running: bool = True, t3_alive: bool = True,
                 busy_ports: tuple[int, ...] = ()):
        self.object_id = sandbox_id
        self.running = running
        self.t3_alive = t3_alive
        self.busy_ports = busy_ports
        self.terminated = False
        self.calls: list[tuple[tuple[str, ...], str | None]] = []
        self._lock = threading.Lock()
        self._thread_seq = 0

    def poll(self):
        return None if self.running else 137

    def terminate(self):
        self.terminated = True
        self.running = False

    def exec(self, *cmd: str, **_kwargs):
        cmd_str = " ".join(cmd)
        proc = MagicMock()
        stdin_chunks: list[str] = []
        proc.stdin = MagicMock()
        proc.stdin.write.side_effect = lambda data: stdin_chunks.append(
            data.decode("utf-8") if isinstance(data, bytes) else str(data)
        )

        with self._lock:
            if cmd[:3] == ("t3", "thread", "start"):
                self._thread_seq += 1
                seq = self._thread_seq
                app_dir = cmd[3]
                stdout_val = json.dumps(
                    {"threadId": f"thread:{seq}", "projectId": f"proj:{app_dir}", "runId": f"run:{seq}"}
                )
            elif "server-runtime.json" in cmd_str and "environment-id" in cmd_str:
                stdout_val = json.dumps(
                    {
                        "environment_id": "env-1",
                        "settings": {"providerInstances": {"antigravity": {"driver": "antigravity", "enabled": True}}},
                        "caches": {
                            "antigravity": {
                                "auth": {"status": "authenticated"},
                                "models": [{"slug": "gemini-helium", "isDefault": True}],
                            }
                        },
                    }
                )
            elif cmd[:3] == ("t3", "thread", "list"):
                stdout_val = json.dumps({"threads": []})
            elif cmd[:2] == ("sh", "-c") and "ss -ltn" in cmd_str:
                stdout_val = "\n".join(f"LISTEN 0 511 0.0.0.0:{port} 0.0.0.0:*" for port in self.busy_ports)
            elif cmd[:3] == ("t3", "auth", "pairing"):
                stdout_val = json.dumps({"credential": "pair-tok"})
            else:
                stdout_val = ""

        def _wait():
            self.calls.append((cmd, "".join(stdin_chunks) or None))
            if "server-runtime.json" in cmd_str and not self.t3_alive:
                return 1
            return 0

        proc.wait.side_effect = _wait
        proc.stdout.read.return_value = stdout_val
        proc.stderr.read.return_value = "t3 offline" if ("server-runtime.json" in cmd_str and not self.t3_alive) else ""
        return proc
