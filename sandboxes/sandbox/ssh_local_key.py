"""Local public-key resolution for direct contributor CLI launches."""

from __future__ import annotations

import os
from pathlib import Path


def load_ssh_pub_key() -> str:
    """Resolve the authorized public key from SSH_AUTHORIZED_KEY or ~/.ssh/modal-sandbox.pub."""
    from sandbox.host_config import _validators as validators

    configured = (os.environ.get("SSH_AUTHORIZED_KEY") or "").strip()
    if configured:
        return validators.ssh_public_key(configured)
    path = Path.home() / ".ssh" / "modal-sandbox.pub"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    if not text.strip():
        raise ValueError(
            "No sandbox SSH public key is available for this direct launch. Set SSH_AUTHORIZED_KEY "
            "or create ~/.ssh/modal-sandbox.pub (for example: ssh-keygen -t ed25519 -f ~/.ssh/modal-sandbox)."
        )
    return validators.ssh_public_key(text)
