"""Codex's credential home layout inside a sandbox.

The Sign-in itself lives in the Factory Host store (sandbox/sign_ins). These constants name the
provider and its default home for staging and snapshot restore scrubbing.
"""

from sandbox.providers import get

PROVIDER = "codex"
TITLE = get(PROVIDER).title
HOME = "/root/.codex-profile"
HOME_ENV = "CODEX_HOME"
