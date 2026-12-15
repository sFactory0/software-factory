"""Vercel Hosting: one host sign-in and on-request deployments for linked Factory Projects."""

from __future__ import annotations

from ._credentials import VercelCredentials, host_vercel_store
from ._docs import publish_docs_to_vercel, verify_docs_deployment
from ._errors import VercelError
from ._models import HOSTING_SCHEMA_VERSION, VercelRecordError, parse_hosting, serialize_hosting
from ._routes import create_router
from ._service import VercelService
from ._store import VercelHostingStore, VercelStore
from ._dashboards import VercelDashboardsService
from ._usage import VercelUsageService

__all__ = [
    "HOSTING_SCHEMA_VERSION",
    "VercelCredentials",
    "VercelDashboardsService",
    "VercelError",
    "VercelHostingStore",
    "VercelRecordError",
    "VercelService",
    "VercelStore",
    "VercelUsageService",
    "create_router",
    "host_vercel_store",
    "parse_hosting",
    "publish_docs_to_vercel",
    "serialize_hosting",
    "verify_docs_deployment",
]
