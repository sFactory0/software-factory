"""Ensure a filesystem clone cannot reconnect as its source T3 environment."""

from __future__ import annotations

# Executed before even an older snapshot's startup.sh, so no inherited Connect
# credential can start a connector before the new environment identity exists.
RESET_CONNECT_IDENTITY = r"""
from pathlib import Path
import sys

base = Path(sys.argv[1])
temp = Path(sys.argv[2]) if len(sys.argv) > 2 else Path('/tmp')
state = base / 'userdata'
for name in ('environment-id', 'environment-id.recovery', 'server-runtime.json'):
    (state / name).unlink(missing_ok=True)
for secret in (state / 'secrets').glob('cloud-*.bin'):
    secret.unlink()
(base / 'public_url').unlink(missing_ok=True)
for name in ('t3-pairing.json', 't3-pairing-links.json'):
    (temp / name).unlink(missing_ok=True)
""".strip()

# A restored image may contain the credentials staged into its Source Sandbox. Strip only the
# Codex and Claude credential files from primary and numbered account homes, preserving transcripts,
# settings and every other file; the image itself still holds the raw bytes until it is deleted.
RESET_PROVIDER_CREDENTIALS = r"""
from pathlib import Path
import re
import sys

root = Path(sys.argv[1] if len(sys.argv) > 1 else '/root')
targets = (
    ('.codex-profile', ('auth.json',)),
    ('.codex', ('auth.json',)),
    ('.claude-profile', ('.credentials.json', '.claude.json')),
    ('.claude', ('.credentials.json', '.claude.json')),
)
for base, names in targets:
    numbered = re.compile(rf'^{re.escape(base)}-\d+$')
    homes = []
    exact = root / base
    if exact.is_dir():
        homes.append(exact)
    if base.endswith('-profile') and root.is_dir():
        homes.extend(path for path in root.iterdir() if path.is_dir() and numbered.match(path.name))
    for home in homes:
        for name in names:
            candidate = home / name
            if candidate.is_file() or candidate.is_symlink():
                candidate.unlink()
root_claude = root / '.claude.json'
if root_claude.is_file() or root_claude.is_symlink():
    root_claude.unlink()
""".strip()


def snapshot_startup_args(
    branch: str, startup_script: str, legacy_startup_script: str,
) -> tuple[str, ...]:
    """Build a command that strips cloned Connect state before starting services.

    Copied Provider credentials are scrubbed earlier, by ``INSTALL_DEFAULTS``, before a restored snapshot
    waits for fresh staging; running that scrub here would remove the freshly staged credentials again.
    A Filesystem Snapshot captured before the startup scripts moved into `/root/.startup` holds the visible
    `startup_script` instead, so the command runs whichever script its image contains."""
    return (
        "bash", "-c",
        'python3 -c "$1" /root/.t3 && for candidate in "$2" "$3"; do '
        'if [ -f "$candidate" ]; then exec bash "$candidate" "$4"; fi; done; '
        'echo "ERROR: no startup script at $2 or $3." >&2; exit 1',
        "factory-snapshot-startup", RESET_CONNECT_IDENTITY,
        startup_script, legacy_startup_script, branch,
    )
