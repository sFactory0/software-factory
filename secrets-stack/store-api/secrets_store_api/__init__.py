"""Secrets Store API: the host-side owner of the Secrets Store and the age key (ADR 0241).

The Secrets Dashboard (a Vercel-hosted Next.js app) and the Factory Backend call this service. It is the
only process that holds the private key, and it runs as one worker so the in-process keyring lock holds.
Run it with `uvicorn secrets_store_api._app:create_app --factory` from a checkout with `sandboxes/` on
PYTHONPATH, so the shared SQLite policy from `sandbox.factory_db` is available.
"""

from secrets_store_api._app import create_app

__all__ = ["create_app"]
