"""Scoped, short-lived management of a sandbox's running T3 Code Server."""

from __future__ import annotations

import json
from typing import Any

import modal

from sandbox.profiles import get_active_profile_name, get_client_for_profile, load_profiles_config

from ._profiles import resolve_link_profile


class SandboxAccessError(RuntimeError):
    """A sanitized sandbox error that never includes issued credentials."""


# The T3 data directory inside a Modal sandbox. Both scripts take the directory as their first argument, so a Docker
# Cloud sandbox, whose T3 lives under its own home, runs the same text with its directory (see _docker_sandbox.py).
MODAL_T3_BASE = "/root/.t3"

_DESCRIBE = r"""
import json, os, sys
from pathlib import Path
base = Path(sys.argv[1])
try:
    runtime = json.loads((base / 'userdata/server-runtime.json').read_text())
except FileNotFoundError:
    runtime = {}
port = int(runtime.get('port') or os.environ.get('T3_PORT', '0'))
if not isinstance(port, int) or not 1 <= port <= 65535:
    raise SystemExit(1)
environment_id = (base / 'userdata/environment-id').read_text().strip()
if not environment_id:
    raise SystemExit(1)
print(json.dumps({'environment_id': environment_id, 'port': port,
                  'name': os.environ.get('SANDBOX_NAME', '')}))
""".strip()

_MANAGE = r"""
import json, os, subprocess, sys, urllib.request
from pathlib import Path

base = sys.argv[1]
operation = sys.argv[2]
paths = {'proof': '/api/connect/link-proof',
         'config': '/api/connect/relay-config', 'unlink': '/api/connect/unlink'}
session = None
try:
    payload = json.load(sys.stdin)
    try:
        runtime = json.loads(Path(base, 'userdata/server-runtime.json').read_text())
    except FileNotFoundError:
        runtime = {}
    port = int(runtime.get('port') or os.environ.get('T3_PORT', '0'))
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError('invalid runtime port')
    issued = subprocess.run(
        ['t3', 'auth', 'session', 'issue', '--base-dir', base,
         '--scope', 'relay:write' if operation == 'unlink' else 'relay:configure',
         '--ttl', '2m', '--label', 'Factory Connect', '--json'],
        capture_output=True, text=True, timeout=20, check=True)
    session = json.loads(issued.stdout)
    request = urllib.request.Request(
        'http://127.0.0.1:' + str(port) + paths[operation],
        data=json.dumps(payload).encode() if operation != 'unlink' else b'',
        headers={'Authorization': 'Bearer ' + session['token'],
                 'Content-Type': 'application/json'}, method='POST')
    # This endpoint is always loopback; never inherit proxy settings or redirect
    # a scoped bearer token to a different host.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=30) as response:
        result = json.load(response)
    if operation == 'proof':
        if not isinstance(result, str) or not result:
            raise ValueError('invalid proof response')
        print(json.dumps(result))
    else:
        print(json.dumps({'ok': True}))
except Exception:
    # Upstream exceptions can contain request bodies or scoped bearer tokens.
    print('T3 Connect management request failed.', file=sys.stderr)
    raise SystemExit(1)
finally:
    if isinstance(session, dict) and session.get('sessionId'):
        try:
            subprocess.run(['t3', 'auth', 'session', 'revoke', session['sessionId'],
                            '--base-dir', base], capture_output=True, timeout=10)
        except Exception:
            pass  # The credential expires after two minutes even if revoke fails.
""".strip()


class SandboxAdapter:
    """Operate only on the requested profile and distinguish absence from outages."""

    @staticmethod
    def _lookup(sandbox_id: str, profile: str | None) -> tuple[Any, str | None]:
        if profile == "all":
            raise SandboxAccessError("Choose the sandbox's owning Modal Profile.")
        profiles = load_profiles_config()
        profile = resolve_link_profile(profile, configured=profiles)
        if profile and profile not in profiles and not (profile == "default" and not profiles):
            raise SandboxAccessError("Unknown Modal Profile for this sandbox.")
        target = profile or get_active_profile_name()
        try:
            client = get_client_for_profile(target)
            return modal.Sandbox.from_id(sandbox_id, client=client), target
        except modal.exception.NotFoundError:
            raise
        except Exception:
            raise SandboxAccessError("Cannot reach the sandbox's Modal Profile.") from None

    def is_running(self, sandbox_id: str, profile: str | None) -> bool:
        try:
            sandbox, _ = self._lookup(sandbox_id, profile)
            return sandbox.poll() is None
        except modal.exception.NotFoundError:
            return False
        except SandboxAccessError:
            raise
        except Exception:
            raise SandboxAccessError("Cannot determine whether the sandbox is running.") from None

    @staticmethod
    def _exec(sandbox: Any, script: str, operation: str | None = None,
              payload: dict | None = None) -> Any:
        try:
            args = ("python3", "-c", script, MODAL_T3_BASE) + ((operation,) if operation else ())
            proc = sandbox.exec(*args, timeout=70)
            if operation:
                proc.stdin.write(json.dumps(payload or {}))
                proc.stdin.write_eof()
                proc.stdin.drain()
            output = proc.stdout.read()
            if proc.wait() != 0:
                raise SandboxAccessError("T3 Code Server is unavailable or rejected the Connect request.")
            return json.loads(output)
        except SandboxAccessError:
            raise
        except Exception:
            raise SandboxAccessError("Could not complete the sandbox's T3 Connect request.") from None

    def describe(self, sandbox_id: str, profile: str | None) -> dict:
        sandbox, target = self._lookup(sandbox_id, profile)
        if sandbox.poll() is not None:
            raise SandboxAccessError("The sandbox has stopped.")
        description = self._exec(sandbox, _DESCRIBE)
        description["profile"] = target
        return description

    def link_proof(self, sandbox_id: str, profile: str | None, payload: dict) -> str:
        sandbox, _ = self._lookup(sandbox_id, profile)
        return self._exec(sandbox, _MANAGE, "proof", payload)

    def apply_config(self, sandbox_id: str, profile: str | None, config: dict) -> None:
        sandbox, _ = self._lookup(sandbox_id, profile)
        self._exec(sandbox, _MANAGE, "config", config)

    def clear_config(self, sandbox_id: str, profile: str | None) -> None:
        sandbox, _ = self._lookup(sandbox_id, profile)
        self._exec(sandbox, _MANAGE, "unlink")
