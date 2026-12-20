"""Codex's working-copy layout: where a leased Sign-in is staged inside a sandbox and on its Modal Volume slot.

The Sign-in itself lives in the Factory Host store (sandbox/sign_ins). These constants only describe the copy.
"""

from sandbox.providers import get

PROVIDER = "codex"
TITLE = get(PROVIDER).title
PREFIX_ENV = "CODEX_PROFILE_VOLUME_PREFIX"
HOME = "/root/.codex-profile"
HOME_ENV = "CODEX_HOME"
PROFILE_ENV = "CODEX_PROFILE"
MOUNT_SUBPATH = "/codex-home"
AUTH_FILE = "/codex-home/auth.json"
