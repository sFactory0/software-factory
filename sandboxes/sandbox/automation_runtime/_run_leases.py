"""Sign-in leases for one Automation Run (or one verification session's runtime).

A run leases one Sign-in per selection it uses, under its own reference. Every lease ends exactly once. An
exclusive lease is saved back and released after its runtime has stopped; an unconfirmed stop or save holds it.
Shared leases never write back, so they are only released.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from sandbox.factory_db import FactoryDatabase
from sandbox.providers import with_automation
from sandbox.sign_in_consumers import hold_all, release_all
from sandbox.sign_ins import Lease, NoSignInAvailable, SignIns

CONSUMER_KIND = "automation_run"
_AUTOMATION_PROVIDERS = frozenset(row.id for row in with_automation())
AUTOMATIC = "automatic"
# A required Provider with one of these reasons waits in the queue; the other reasons need an operator.
WAITABLE_REASONS = frozenset({"none_configured", "all_in_use", "login_in_progress", "unknown_held", "not_ready"})
UNAVAILABLE_TEXT = {
    "not_found": "Saved Sign-in is unavailable",
    "removal_pending": "Saved Sign-in is being removed",
}
EXIT_UNCONFIRMED = "The run ended without a confirmed stop or save; the Sign-in stays reserved until an operator recovers it"


class SignInWait(Exception):
    """A required Provider has no eligible Sign-in now. The run stays queued with this reason and is retried."""

    def __init__(self, provider: str, reason: str) -> None:
        super().__init__(f"No eligible {provider} Sign-in ({reason})")
        self.provider = provider
        self.reason = reason


def selection_key(sign_in_id: str | None) -> str:
    return sign_in_id or AUTOMATIC


def get_field(value, name, default=None):
    return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)


def signs_for(factory_store) -> SignIns | None:
    """The Sign-in service over the factory store's database or its path; None for a store that has neither."""
    database = getattr(factory_store, "database", None)
    if database is None:
        path = getattr(factory_store, "db_path", None)
        if path is None:
            return None
        database = FactoryDatabase.coerce(str(path))
    return SignIns(database)


def selections(task, run) -> list[tuple[Any, bool]]:
    """The selections a run uses, each marked required when the run cannot proceed without it.

    A run with an orchestrator uses only that selection; otherwise the task's models form a fallback chain whose
    first entry is required. A run-selected subagent is always required.
    """
    orchestrator = get_field(run, "orchestrator") if run is not None else None
    subagent = get_field(run, "subagent") if run is not None else None
    if orchestrator is not None:
        chain = [(orchestrator, True)]
    else:
        chain = [(entry, index == 0) for index, entry in enumerate(get_field(task, "models", []) or [])]
    if subagent is not None:
        chain.append((subagent, True))
    result: list[tuple[Any, bool]] = []
    seen: set[tuple[Any, Any]] = set()
    for entry, required in chain:
        key = (get_field(entry, "provider"), get_field(entry, "sign_in_id"))
        if key not in seen:
            seen.add(key)
            result.append((entry, required))
    return result


def required_waits(factory_store, task, run) -> tuple[str, str] | None:
    """A required selection with no eligible Sign-in now, as ``(provider, reason)``, checked before any preparation.

    A store with no Sign-in database cannot lease at all, so there is nothing to wait for here; the credentials
    step decides for such a store.
    """
    required = [
        (get_field(entry, "provider"), get_field(entry, "sign_in_id"))
        for entry, flag in selections(task, run)
        if flag and get_field(entry, "provider") in _AUTOMATION_PROVIDERS
    ]
    signs = signs_for(factory_store) if required else None
    return required_wait(signs, required) if signs is not None else None


@dataclass
class Selection:
    """One lease a run holds for one selection, and whether its rotations are saved."""

    provider: str
    key: str
    lease: Lease
    reattached: bool = False
    saved: bool = False
    settled: bool = False


def required_wait(signs: SignIns, required: Iterable[tuple[str, str | None]]) -> tuple[str, str] | None:
    """The first required selection that cannot lease now for a waitable reason, as ``(provider, reason)``."""
    for provider, sign_in_id in required:
        rows = signs.eligibility(provider)
        if sign_in_id is None:
            if any(row["eligible"] for row in rows):
                continue
            reason = rows[0]["reason"] if rows else "none_configured"
        else:
            row = next((item for item in rows if item["id"] == sign_in_id), None)
            if row is not None and row["eligible"]:
                continue
            reason = row["reason"] if row is not None else "not_found"
        if reason in WAITABLE_REASONS:
            return provider, reason
    return None


def acquire(
    signs: SignIns,
    *,
    run_id: str,
    provider: str,
    selection: str | None,
    ttl_seconds: float,
    live: list[tuple[str, Lease]],
) -> Selection:
    """Lease the selection, or reattach this run's own live lease for it. Raises ``NoSignInAvailable``."""
    for index, (state, lease) in enumerate(live):
        if lease.provider != provider or (selection is not None and lease.sign_in_id != selection):
            continue
        del live[index]
        if state == "held":
            raise NoSignInAvailable(provider, "unknown_held")
        return Selection(provider, selection_key(selection), lease, reattached=True)
    lease = signs.lease(
        provider,
        consumer_kind=CONSUMER_KIND,
        consumer_label=f"Automation run {run_id[:8]}",
        selection=selection,
        ttl_seconds=ttl_seconds,
        external_ref=run_id,
    )
    return Selection(provider, selection_key(selection), lease)


class RunLeases:
    """The leases one credential context holds. Nothing it holds is dropped while it is unsettled."""

    def __init__(self) -> None:
        self.items: list[Selection] = []

    def unsettled(self) -> list[Selection]:
        return [item for item in self.items if not item.settled]

    def abort(self) -> None:
        """A failed open before any runtime started: fresh leases are released; reattached ones stay for the retry."""
        for item in self.unsettled():
            if not item.reattached:
                release_all([item.lease])
                item.settled = True

    def hold(self, reason: str) -> None:
        for item in self.unsettled():
            hold_all([item.lease], reason)
            item.settled = True

    def release_settled(self) -> None:
        """Release what is saved or shared. An exclusive lease whose save has not been confirmed is kept."""
        for item in self.unsettled():
            if item.lease.sharing == "exclusive" and not item.saved:
                continue
            release_all([item.lease])
            item.settled = True

    def close(self) -> None:
        """The exit path: saved or shared leases are released, and any other unsettled exclusive lease is held."""
        for item in self.unsettled():
            if item.lease.sharing == "exclusive" and not item.saved:
                hold_all([item.lease], EXIT_UNCONFIRMED)
            else:
                release_all([item.lease])
            item.settled = True
