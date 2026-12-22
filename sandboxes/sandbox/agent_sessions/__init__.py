"""Short-lived, revocable browser sessions for factory-repository agents (ADR 0232).

A workflow is started on the Factory Host with a deadline of at most eight hours. A one-time login code
exchanges for a browser session whose lifetime is 30 minutes and can be refreshed only until that deadline.
Only SHA-256 digests of login codes and session tokens are stored in factory.db.
"""

from ._routes import router

__all__ = ["router"]
