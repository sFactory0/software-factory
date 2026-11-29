"""CLI and hosted launches share the Factory Backend's serialized profile allocator."""

import os
from urllib.parse import urlsplit

import httpx
import modal

from sandbox.codex_profiles import pool_prefix

from ._models import Scope


def reserve_sandbox(config, request, tags):
    prefix = pool_prefix(config.get("CODEX_PROFILE_VOLUME_PREFIX", ""), request.testing)
    scope = Scope(profile=request.profile, testing=request.testing).model_dump()
    if os.environ.get("FACTORY_BACKEND_LOCAL") == "1" or not modal.is_local():
        from sandbox.apps._store import get_default_store
        return get_default_store().codex_profile_operation("reserve_sandbox", scope,
            name=tags["instance_name"], app=tags["app_name"], expected_prefix=prefix)
    endpoint = config.get("MODAL_SANDBOX_ENDPOINT_URL", "").rstrip("/")
    user, password = config.get("WEB_UI_USERNAME"), config.get("WEB_UI_PASSWORD")
    if not endpoint or not user or not password:
        raise RuntimeError("Saved Codex Profiles require MODAL_SANDBOX_ENDPOINT_URL and WEB_UI credentials for coordinated allocation")
    url = urlsplit(endpoint)
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}):
        raise RuntimeError("Codex profile coordination requires an HTTPS Factory Backend endpoint")
    try:
        response = httpx.post(endpoint + "/api/codex-admin/sandbox/reserve",
            json={**scope, "name": tags["instance_name"], "app": tags["app_name"], "expected_prefix": prefix},
            auth=(user, password), timeout=60)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        raise RuntimeError("Codex profile allocation could not be confirmed; refusing an uncoordinated attachment") from None
