"""Composition root for dashboard Automation APIs and the host worker."""
from __future__ import annotations

import os

from sandbox.automations import AutomationService, AutomationStore
from sandbox.automations._github import AutomationGitHub
from sandbox.host_signins import HostSignInStore, HostSignIns
from sandbox.providers import pool_ids
from ._checks import RuntimeCheckQueue


def automation_store(factory_store) -> AutomationStore:
    return AutomationStore(factory_store.db_path)


def host_signin_store(factory_store) -> HostSignInStore:
    return HostSignInStore(str(factory_store.db_path))


def make_service(factory_store, store: AutomationStore | None = None) -> AutomationService:
    store = store or automation_store(factory_store)
    catalog = factory_store.get_repo_catalog(reload=False)
    signins = HostSignIns(host_signin_store(factory_store))
    queue = RuntimeCheckQueue(factory_store.db_path)

    def ready(provider: str, sign_in_id: str) -> bool:
        if provider in pool_ids():
            entry = signins.get(sign_in_id)
            return bool(entry and entry["provider"] == provider and entry["ready"])
        if provider == "antigravity":
            from sandbox.antigravity import host_profiles
            try:
                profiles = host_profiles(factory_store)
                return any(item.account_id == sign_in_id and item.signed_in for _, item in profiles)
            except Exception:
                return False
        return False

    return AutomationService(
        store,
        repo_catalog=catalog,
        allowed_org=catalog.org,
        checker=queue.enqueue,
        sign_in_ready=ready,
        model_catalog=lambda: factory_store.get_agent_config()[0]["t3"]["models"],
        github=AutomationGitHub(factory_store, store),
    )


def make_runtime_executor(factory_store, store):
    """Import Docker/T3 implementation only in the worker process."""
    from sandbox.automation_runtime._execute import RuntimeExecutor
    return RuntimeExecutor(factory_store, store)
