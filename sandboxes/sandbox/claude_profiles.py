"""Claude's credential home layout inside a sandbox.

The Sign-in itself lives in the Factory Host store (sandbox/sign_ins). These constants name the
provider and its default home for staging and snapshot restore scrubbing.
"""

from sandbox.providers import get

PROVIDER = "claude"
TITLE = get(PROVIDER).title
HOME = "/root/.claude-profile"
HOME_ENV = "CLAUDE_CONFIG_DIR"
