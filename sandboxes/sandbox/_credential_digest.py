"""Digest stored launch credentials, binding each credential id to its secret.

The GitHub launch capability store and the sandbox credential store both
persist only this SHA-256 digest, never the secret itself.
"""

from __future__ import annotations

import hashlib


def credential_digest(credential_id: str, secret: str) -> str:
    """Return the SHA-256 digest stored at rest for one credential id and secret."""
    return hashlib.sha256(f"{credential_id}:{secret}".encode("utf-8")).hexdigest()
