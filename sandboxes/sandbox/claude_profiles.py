"""Claude's working-copy layout: where a leased Sign-in is staged inside a sandbox and on its Modal Volume slot.

The Sign-in itself lives in the Factory Host store (sandbox/sign_ins). These constants only describe the copy.
"""

from sandbox.providers import get

PROVIDER = "claude"
TITLE = get(PROVIDER).title
PREFIX_ENV = "CLAUDE_PROFILE_VOLUME_PREFIX"
HOME = "/root/.claude-profile"
HOME_ENV = "CLAUDE_CONFIG_DIR"
PROFILE_ENV = "CLAUDE_PROFILE"
MOUNT_SUBPATH = "/claude-home"
AUTH_FILE = "/claude-home/.credentials.json"
CONFIG_FILE = "/claude-home/.claude.json"
