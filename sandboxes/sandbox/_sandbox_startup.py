"""Apply factory-owned agent defaults, and a snapshot's usage-sync tools, before services start."""

import base64
import json
from typing import Any, Callable
import zlib

from sandbox._t3_snapshot import RESET_PROVIDER_CREDENTIALS, snapshot_startup_args
from sandbox.agent_config._compiler import CLAUDE_PATH, CODEX_PATH, compile_files
from sandbox.agent_config._core import load_default
from sandbox.ssh_connections._scrub import SSH_CONNECTIONS_SCRUB
from shared.image import (
    LEGACY_REMOTE_STARTUP_SCRIPT,
    restore_provider_plan_files,
    restore_refresh_files,
)


CODEX_SYSTEM_CONFIG = CODEX_PATH
CLAUDE_MANAGED_MEMORY = CLAUDE_PATH
STARTUP_PAYLOAD_PREFIX = "zlib+b64:"


def encode_startup_payload(files: dict[str, Any]) -> str:
    """Encode startup files compactly for Modal's 65,536-byte total argv limit."""
    raw = json.dumps(files, separators=(",", ":")).encode("utf-8")
    return STARTUP_PAYLOAD_PREFIX + base64.b64encode(zlib.compress(raw, 9)).decode("ascii")


def decode_startup_payload(payload: str) -> dict[str, Any]:
    """Decode an encoded startup payload; plain JSON stays accepted for older callers."""
    if payload.startswith(STARTUP_PAYLOAD_PREFIX):
        encoded = payload[len(STARTUP_PAYLOAD_PREFIX):]
        payload = zlib.decompress(base64.b64decode(encoded)).decode("utf-8")
    return json.loads(payload)


# startup.sh ends by replacing itself with `sleep infinity`, after repository
# dependencies and service startup. Modal's runtime agent is PID 1, so inspect
# the process table. No readiness file inherited from a snapshot is trusted.
STARTUP_READY_CHECK = """
from pathlib import Path
import sys

for path in Path('/proc').glob('[0-9]*/cmdline'):
    try:
        command = path.read_bytes().rstrip(b'\\0').split(b'\\0')
    except OSError:
        continue
    if command in ([b'sleep', b'infinity'], [b'/usr/bin/sleep', b'infinity'], [b'/bin/sleep', b'infinity']):
        sys.exit(0)
sys.exit(1)
""".strip()


def wait_for_startup(
    sandbox: Any, log: Callable[[str], None], *, timeout: int = 600, terminate_on_failure: bool = True,
) -> None:
    """Reject stopped or unfinished containers before publishing launch success."""
    def check_running() -> None:
        code = sandbox.poll()
        if isinstance(code, int):
            detail = (sandbox.stderr.read() or "").strip()[-4000:]
            raise RuntimeError(f"Container terminated with exit code {code}: {detail}")

    check_running()
    log("⏳ Waiting for repository dependencies and sandbox startup to finish...")
    try:
        try:
            sandbox.wait_until_ready(timeout=timeout)
        except Exception as exc:
            check_running()
            raise RuntimeError(f"Sandbox startup did not complete within {timeout} seconds: {exc}") from exc
        check_running()
    except Exception:
        # Only this newly created sandbox is owned by the failed launch.
        if terminate_on_failure:
            try:
                sandbox.terminate(wait=True)
            except Exception:
                pass
        raise
    log("✓ Sandbox startup completed.")


def _sandbox_has_t3(sandbox: Any) -> bool | None:
    """Checks a restored image for T3; returns None when the probe cannot run."""
    try:
        process = sandbox.exec("sh", "-c", "test -x /opt/t3/t3 || command -v t3 >/dev/null", timeout=10)
        return process.wait() == 0
    except Exception:
        return None

# Passed by the launcher, rather than baked into startup.sh, so historical
# snapshots receive current defaults too. No profile volume is modified, and a
# failed write exits before any service starts. argv: encoded or plain JSON
# {path: text or [text, mode]} (a bare text is written 0644), command...
_INSTALL_DEFAULTS_TEMPLATE = """
import base64
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import time
import zlib

def _load_files(payload):
    if payload.startswith(__PAYLOAD_PREFIX__):
        payload = zlib.decompress(base64.b64decode(payload[len(__PAYLOAD_PREFIX__):])).decode('utf-8')
    return json.loads(payload)

_PROVIDER_CREDENTIALS_SCRUB = __PROVIDER_CREDENTIALS_SCRUB__
_SSH_CONNECTIONS_SCRUB = __SSH_CONNECTIONS_SCRUB__
SNAPSHOT_RESTORE = __SNAPSHOT_RESTORE__
if SNAPSHOT_RESTORE:
    original_argv = sys.argv
    try:
        sys.argv = ['factory-provider-scrub', '/root']
        exec(compile(_PROVIDER_CREDENTIALS_SCRUB, 'factory-provider-scrub', 'exec'), {'__name__': '__main__'})
    finally:
        sys.argv = original_argv
    original_argv = sys.argv
    try:
        sys.argv = ['factory-ssh-connections-scrub', '/']
        exec(compile(_SSH_CONNECTIONS_SCRUB, 'factory-ssh-connections-scrub', 'exec'), {'__name__': '__main__'})
    finally:
        sys.argv = original_argv
    scrub_marker = Path('/root/.factory-snapshot-scrubbed')
    scrub_marker.parent.mkdir(parents=True, exist_ok=True)
    scrub_temp = scrub_marker.with_name(scrub_marker.name + '.tmp')
    scrub_temp.write_text(os.environ.get('FACTORY_PROVIDER_STAGE_TOKEN') or '', encoding='utf-8')
    scrub_temp.chmod(0o600)
    scrub_temp.replace(scrub_marker)

for name, value in _load_files(sys.argv[1]).items():
    if isinstance(value, dict):
        mode = int(value.get('mode', 0o644))
        content = base64.b64decode(value['base64'])
    else:
        text, mode = (value, 0o644) if isinstance(value, str) else value
        content = text.encode('utf-8')
    path = Path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_bytes(content)
    temporary.chmod(mode)
    temporary.replace(path)
opencode_env_path = os.environ.get('OPENCODE_ENV_PATH')
if opencode_env_path:
    opencode_env = Path(opencode_env_path)
    opencode_names = ('OPENCODE_GO_API_KEY', 'EXA_API_KEY', 'CONTEXT7_API_KEY')
    opencode_values = {}
    for opencode_name in opencode_names:
        opencode_value = os.environ.get(opencode_name, '').strip()
        if opencode_value and '\\n' not in opencode_value:
            opencode_values[opencode_name] = opencode_value
    if opencode_values:
        opencode_env.parent.mkdir(parents=True, exist_ok=True)
        opencode_env.write_text(''.join(f'{name}={shlex.quote(value)}\\n' for name, value in opencode_values.items()), encoding='utf-8')
        opencode_env.chmod(0o600)
    else:
        opencode_env.unlink(missing_ok=True)
if os.environ.get('RESUME_SNAPSHOT') == '1' and not (Path('/opt/t3/t3').is_file() or shutil.which('t3')):
    for name in (
        'ENABLE_T3', 'ENABLE_BROWSER', 'ENABLE_T3_PERSISTENCE', 'T3_PORT',
        'T3_USAGE_VOLUME', 'T3_USAGE_URL', 'T3_USAGE_TOKEN', 'T3_USAGE_WRITER_ID',
    ):
        os.environ.pop(name, None)
stage_token = os.environ.get('FACTORY_PROVIDER_STAGE_TOKEN')
if stage_token:
    marker = Path('/root/.factory-providers-ready')
    deadline = time.monotonic() + 600
    while True:
        try:
            if marker.read_text(encoding='utf-8').strip() == stage_token:
                break
        except OSError:
            pass
        if time.monotonic() >= deadline:
            print('factory: provider credential staging did not finish', file=sys.stderr)
            sys.exit(1)
        time.sleep(0.25)
os.execvp(sys.argv[2], sys.argv[2:])
""".strip()
# The Provider Plan interpreter refresh travels in its own argv payload after the agent-default and
# usage payload; both are compressed so the total argv stays below Modal's 65,536-byte limit (ADR 0206).
_RESTORE_PROVIDER_PLAN_TEMPLATE = """
import base64
import json
import os
from pathlib import Path
import sys
import zlib

def _load_files(payload):
    if payload.startswith(__PAYLOAD_PREFIX__):
        payload = zlib.decompress(base64.b64decode(payload[len(__PAYLOAD_PREFIX__):])).decode('utf-8')
    return json.loads(payload)

for name, value in _load_files(sys.argv[1]).items():
    if isinstance(value, dict):
        mode = int(value.get('mode', 0o644))
        content = base64.b64decode(value['base64'])
    else:
        text, mode = (value, 0o644) if isinstance(value, str) else value
        content = text.encode('utf-8')
    path = Path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_bytes(content)
    temporary.chmod(mode)
    temporary.replace(path)
os.execvp(sys.argv[2], sys.argv[2:])
""".strip()
RESTORE_PROVIDER_PLAN_FILES = _RESTORE_PROVIDER_PLAN_TEMPLATE.replace(
    "__PAYLOAD_PREFIX__", repr(STARTUP_PAYLOAD_PREFIX),
)


def _install_defaults_script(*, snapshot_restore: bool) -> str:
    return (
        _INSTALL_DEFAULTS_TEMPLATE
        .replace("__PROVIDER_CREDENTIALS_SCRUB__", repr(RESET_PROVIDER_CREDENTIALS))
        .replace("__SSH_CONNECTIONS_SCRUB__", repr(SSH_CONNECTIONS_SCRUB))
        .replace("__SNAPSHOT_RESTORE__", repr(snapshot_restore))
        .replace("__PAYLOAD_PREFIX__", repr(STARTUP_PAYLOAD_PREFIX))
    )


INSTALL_DEFAULTS = _install_defaults_script(snapshot_restore=False)
RESTORE_INSTALL_DEFAULTS = _install_defaults_script(snapshot_restore=True)


def sandbox_defaults(spec: dict[str, Any] | None = None) -> dict[str, str]:
    """Compile the effective spec into files installed before services on launch or restore."""
    return compile_files(spec or load_default())


def sandbox_startup_args(
    branch: str, startup_script: str, *, from_snapshot: bool = False, defaults: dict[str, str] | None = None,
) -> tuple[str, ...]:
    """Install system agent defaults, reset cloned identity, then start services.

    A snapshot launch also reinstalls the usage-sync tools (`restore_refresh_files`): the image holds
    the build the snapshot was captured from, whose sync may not know the volume's layout marker. The
    Provider Plan interpreter refresh travels in a second payload element; both payloads are compressed
    so the total argv stays below Modal's 65,536-byte limit (ADR 0156, ADR 0206)."""
    command = (
        snapshot_startup_args(branch, startup_script, LEGACY_REMOTE_STARTUP_SCRIPT)
        if from_snapshot else ("bash", startup_script, branch)
    )
    files: dict[str, Any] = dict(defaults or sandbox_defaults())
    if from_snapshot:
        plan_files = restore_provider_plan_files()
        refreshed = {path: value for path, value in restore_refresh_files().items() if path not in plan_files}
        files.update(refreshed)
        if plan_files:
            command = ("python3", "-c", RESTORE_PROVIDER_PLAN_FILES, encode_startup_payload(plan_files), *command)
    runner = RESTORE_INSTALL_DEFAULTS if from_snapshot else INSTALL_DEFAULTS
    return ("python3", "-c", runner, encode_startup_payload(files), *command)
