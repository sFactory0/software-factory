"""Vercel Hosting: one host sign-in and on-request deployments for linked Factory Projects."""

from __future__ import annotations

from ._models import HOSTING_SCHEMA_VERSION, VercelRecordError, parse_hosting, serialize_hosting
from ._routes import create_router
from ._service import VercelError, VercelService
from ._store import VercelHostingStore, VercelStore

__all__ = [
    "HOSTING_SCHEMA_VERSION",
    "VercelError",
    "VercelHostingStore",
    "VercelRecordError",
    "VercelService",
    "VercelStore",
    "create_router",
    "parse_hosting",
    "serialize_hosting",
]
