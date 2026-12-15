"""Composition root for dashboard Automation APIs and the host worker."""

from __future__ import annotations

from pathlib import Path
import threading

from sandbox.apps._store import get_default_store
from sandbox.automations import AutomationService, AutomationStore
from sandbox.automations._github import AutomationGitHub
from sandbox.issue_workspace import IssueWorkspaceService, IssueWorkspaceStore
from sandbox.sign_ins import SignIns
from ._checks import RuntimeCheckQueue


def _service(
    factory_store,
    store: AutomationStore,
    signins: SignIns,
    checks: RuntimeCheckQueue,
) -> AutomationService:
    catalog = factory_store.get_repo_catalog(reload=False)

    def ready(provider: str, sign_in_id: str | None) -> bool:
        """A Sign-in a task may select: eligible now, or ready but in use by another run or sandbox."""
        try:
            rows = signins.eligibility(provider)
        except ValueError:
            return False
        return any(
            (sign_in_id is None or row["id"] == sign_in_id)
            and (row["eligible"] or row["reason"] == "all_in_use")
            for row in rows
        )

    return AutomationService(
        store,
        repo_catalog=catalog,
        allowed_org=catalog.org,
        checker=checks.enqueue,
        sign_in_ready=ready,
        model_catalog=lambda: factory_store.get_agent_config()[0]["t3"]["models"],
        github=AutomationGitHub(factory_store, store),
    )


class AutomationComposition:
    """The stores that share one FactoryDatabase; request-scoped services reuse them."""

    def __init__(self, factory_store):
        self.factory_store = factory_store
        self.database = factory_store.database
        self.store = AutomationStore(self.database)
        self.signins = SignIns(self.database)
        self.checks = RuntimeCheckQueue(self.database, automations=self.store)
        self.verification = IssueWorkspaceStore(self.database, automations=self.store)

    def service(self) -> AutomationService:
        return _service(self.factory_store, self.store, self.signins, self.checks)

    def verification_service(self) -> IssueWorkspaceService:
        automation = self.service()
        return IssueWorkspaceService(
            automation.repo_catalog,
            automation.allowed_org,
            automation.github,
            store=self.verification,
            model_catalog=automation.model_catalog,
            sign_in_ready=automation.sign_in_ready,
        )


_COMPOSITIONS: dict[Path, AutomationComposition] = {}
_COMPOSITIONS_LOCK = threading.Lock()


def _composition(factory_store) -> AutomationComposition:
    database = factory_store.database
    key = database.path.resolve()
    with _COMPOSITIONS_LOCK:
        composition = _COMPOSITIONS.get(key)
        if composition is None or composition.database is not database:
            composition = AutomationComposition(factory_store)
            _COMPOSITIONS[key] = composition
        return composition


def automation_store(factory_store) -> AutomationStore:
    return AutomationStore(factory_store.database)


def sign_in_service(factory_store=None) -> SignIns:
    return _composition(factory_store or get_default_store()).signins


def automation_service(factory_store=None) -> AutomationService:
    return _composition(factory_store or get_default_store()).service()


def issue_workspace_service(factory_store=None) -> IssueWorkspaceService:
    return _composition(factory_store or get_default_store()).verification_service()


def make_service(
    factory_store, store: AutomationStore | None = None
) -> AutomationService:
    if store is None:
        return _composition(factory_store).service()
    return _service(
        factory_store,
        store,
        SignIns(store.database),
        RuntimeCheckQueue(store.database, automations=store),
    )


def make_runtime_executor(factory_store, store):
    """Import Docker/T3 implementation only in the worker process."""
    from sandbox.automation_runtime._execute import RuntimeExecutor

    return RuntimeExecutor(factory_store, store)


def make_verification_executor(factory_store, store):
    """Compose Issue Verification execution without importing Docker in API tests."""
    from sandbox.issue_workspace._executor import VerificationExecutor

    return VerificationExecutor(factory_store, store)
