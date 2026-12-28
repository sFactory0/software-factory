"""Provider errors shared by the Vercel credential, dashboard, and documentation modules."""

from __future__ import annotations


class VercelError(RuntimeError):
    """A Vercel action failed; the message is safe to show and never holds a token."""

    def __init__(self, message: str, *, status: int = 502, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


class VercelPreCliError(VercelError):
    """A release failed before the Vercel CLI was contacted, so no deployment can exist."""
