"""Controlled Modal Sign-in settlement for in-process and local CLI termination.

The Factory Backend owns the Sign-in leases and save-back state. A local CLI process delegates a
controlled termination to that backend when Sign-in coordination is configured; the backend checks
live leases for the sandbox, reads the latest provider files back, terminates under confirmation, and
releases or holds the leases. In-process backend calls and uncoordinated local launches use the local
store path.
"""

from __future__ import annotations

import os
from typing import Any, Callable

import modal

from ._providers import reattach, settle_sandbox, signs_for
from ._transport import FactoryBackendTransport


def _configured_transport() -> FactoryBackendTransport | None:
    if os.environ.get("FACTORY_BACKEND_LOCAL") == "1" or not modal.is_local():
        return None
    from sandbox.config import resolve_factory_credentials, resolve_factory_endpoint

    credentials = resolve_factory_credentials(mutate_environ=False)
    config = {**os.environ, **credentials.extra_env}
    if not config.get("MODAL_SANDBOX_ENDPOINT_URL"):
        endpoint = resolve_factory_endpoint(config)
        if not endpoint:
            return None
        config["MODAL_SANDBOX_ENDPOINT_URL"] = endpoint
    return FactoryBackendTransport(config)


def ensure_stopped(sandbox: Any) -> None:
    """Refuse to report a terminated sandbox while its handle still reports running."""
    try:
        code = sandbox.poll()
    except modal.exception.NotFoundError:
        return
    if code is None:
        raise RuntimeError("Sandbox is still running after controlled termination")


def settle_modal_termination(
    sandbox: Any,
    sandbox_id: str,
    *,
    store: Any = None,
    log: Callable[[str], None] | None = None,
    profile: str | None = None,
) -> dict[str, list[str]]:
    """Save a Modal sandbox's exclusive Sign-ins back, terminate it with confirmation, then release or hold.

    A local CLI with a configured Factory Backend endpoint delegates the controlled termination there, so
    backend-owned leases and staged files settle before the sandbox stops. Without a configured endpoint,
    or when called in-process, the local store is used. Every successful path confirms the local handle stopped.
    """
    if store is None:
        transport = _configured_transport()
        if transport is not None:
            reply = transport.terminate({"sandbox_id": sandbox_id, "modal_profile": profile})
            if reply.get("handled"):
                ensure_stopped(sandbox)
                providers = reply.get("providers") or {}
                return {
                    "saved": list(providers.get("saved") or []),
                    "held": list(providers.get("held") or []),
                }
        from sandbox.apps._store import get_default_store

        store = get_default_store()
    features = None
    try:
        features = store.get_sandbox_features(sandbox_id)
    except Exception:  # noqa: BLE001 - fall back to live lease order
        features = None
    accounts = reattach(
        signs_for(store), sandbox_id,
        getattr(features, "provider_leases", None) if features is not None else None,
    )
    outcome = settle_sandbox(sandbox, accounts, attempted=True, log=log)
    ensure_stopped(sandbox)
    return outcome
