"""Claims for one launch. A slot, its lease and its working-copy row commit in one transaction; staging follows.

Occupancy is checked and set inside the transaction that takes the lease, so two launches never take the same slot.
An explicit account selection is all or nothing: an account that cannot be granted raises
``SelectedAccountUnavailable`` from inside that transaction, so every lease and row the launch took rolls back with it.
A launch whose staging fails gives back every claim it made before the error is raised.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from sandbox.sign_ins import Lease, NoSignInAvailable, Selection, SelectedAccountUnavailable, validate_selections

from . import _schema
from ._layout import EXCLUSIVE, LEASE_SECONDS, SHARED, SLOTS, layout_for, volume_name
from ._settle import reconstruct, settle_token
from ._staging import legacy_claim_busy, stage

# validate_selections moved to sandbox.sign_ins; it stays importable from here.
__all__ = ["PROVIDERS", "Claim", "ClaimPlan", "ClaimSet", "bind", "claim", "validate_selections"]

PROVIDERS = EXCLUSIVE + SHARED


@dataclass(frozen=True)
class ClaimPlan:
    """What one launch asks for: its Modal Profile and sandbox, the Sign-in selections and the slot prefixes."""

    modal_profile: str | None
    sandbox_name: str
    sandbox_app: str
    providers: tuple[str, ...]
    selections: Mapping[str, Selection] = field(default_factory=dict)
    prefixes: Mapping[str, str] = field(default_factory=dict)


@dataclass
class Claim:
    """One granted lease of a Provider (with its slot when the Sign-in is exclusive), or the reason for none.

    ``primary`` marks the first granted lease of its Provider: the account that takes the default instance and home.
    """

    provider: str
    token: str | None = None
    sign_in_id: str | None = None
    sign_in_name: str | None = None
    reason: str | None = None
    slot: str = ""
    volume_name: str = ""
    volume: Any = None
    lease: Lease | None = None
    account_id: str | None = None
    account_name: str | None = None
    primary: bool = False


@dataclass
class ClaimSet:
    modal_profile: str | None
    environment: str
    client: Any
    claims: dict[str, list[Claim]]


def claim(service: Any, plan: ClaimPlan) -> ClaimSet:
    """Grant each Provider's leases, primary first. Raises ``SelectedAccountUnavailable`` when a selected account is refused,
    and leaves nothing behind when it does."""
    profile, environment, client = service.modal.scope(plan.modal_profile)
    free = _free_slots(service, plan, environment, client)
    accounts = {
        provider: _accounts_in_order(service, provider, choice)
        for provider, choice in plan.selections.items()
        if provider in plan.providers and isinstance(choice, tuple)
    }
    claims: dict[str, list[Claim]] = {}
    _commit(service, plan, claims, free, accounts, environment, profile)
    try:
        for granted in _all(claims):
            if granted.provider in EXCLUSIVE and granted.lease is not None:
                stage(granted.volume, layout_for(granted.provider), granted.lease.files)
                granted.lease.files = {}  # The staged copy lives on the Volume; drop the in-memory one now.
    except BaseException:
        for granted in _all(claims):
            if granted.token is not None:
                settle_token(service, granted.token)
        raise
    return ClaimSet(modal_profile=profile, environment=environment, client=client, claims=claims)


def bind(service: Any, token: str, sandbox_name: str, sandbox_id: str) -> bool:
    """The sandbox exists: record its id on the working copy and bind the lease to the sandbox's name."""
    with service.database.transaction() as conn:
        row = _schema.get(conn, token)
        if row is None:
            return False
        _schema.update(conn, token, bound=1, sandbox_id=sandbox_id, sandbox_name=sandbox_name)
    resolved = reconstruct(service, row)
    if resolved is None:
        return False
    resolved[0].bind(sandbox_name)
    return True


def _all(claims: Mapping[str, list[Claim]]) -> list[Claim]:
    return [granted for entries in claims.values() for granted in entries]


def _accounts_in_order(service: Any, provider: str, account_ids: tuple[str, ...]) -> list[tuple[str, str]]:
    """The selected accounts as (id, name), in account order: card primary rank, then creation. Unknown ids sort last."""
    views = service.signs.accounts(provider)
    position = {view["id"]: index for index, view in enumerate(views)}
    names = {view["id"]: view["name"] for view in views}
    ordered = sorted(account_ids, key=lambda account: position.get(account, len(position)))
    return [(account, names.get(account, account)) for account in ordered]


def _free_slots(service: Any, plan: ClaimPlan, environment: str, client: Any) -> dict[str, dict[str, tuple[str, Any]]]:
    """Per exclusive Provider, the slots no retired claim still holds. Modal is read here, before the transaction."""
    free: dict[str, dict[str, tuple[str, Any]]] = {}
    for provider in plan.providers:
        prefix = plan.prefixes.get(provider, "")
        if provider not in EXCLUSIVE or not prefix:
            continue
        layout = layout_for(provider)
        free[provider] = {}
        for slot in SLOTS:
            name = volume_name(prefix, slot)
            volume = service.modal.volume(name, client=client, environment=environment, create=True)
            if not legacy_claim_busy(volume, layout, service.modal, client=client, environment=environment):
                free[provider][slot] = (name, volume)
    return free


def _commit(service: Any, plan: ClaimPlan, claims: dict[str, list[Claim]], free: dict,
            accounts: dict[str, list[tuple[str, str]]], environment: str, profile: str | None) -> None:
    """Grant every Provider's leases in one transaction. A refused explicit account raises, and the whole transaction
    rolls back: the leases and rows this launch already took are removed with it."""
    with service.database.transaction() as conn:
        for provider in plan.providers:
            choice = plan.selections.get(provider)
            explicit = isinstance(choice, tuple)
            granted: list[Claim] = []
            reason = None
            for account_id, account_name in (accounts[provider] if explicit else [(None, None)]):
                outcome = _grant(service, plan, conn, free, environment, profile, provider,
                                 selection=None if explicit else choice, account_id=account_id)
                if isinstance(outcome, str):
                    if explicit:
                        raise SelectedAccountUnavailable(provider=provider, account_id=account_id,
                                                         account_name=account_name, reason=outcome)
                    reason = outcome
                    break
                granted.append(outcome)
            for index, row in enumerate(granted):
                row.primary = index == 0
            claims[provider] = granted or [Claim(provider=provider, reason=reason)]


def _grant(service: Any, plan: ClaimPlan, conn: Any, free: dict, environment: str, profile: str | None, provider: str,
           *, selection: str | None, account_id: str | None) -> Claim | str:
    """One lease and its working-copy row, inside the caller's transaction. Returns the claim, or the reason it was refused.

    A slot is checked before the lease is taken, and the slots this transaction has already granted count as taken.
    """
    slot = None
    if provider in EXCLUSIVE:
        if not plan.prefixes.get(provider):
            return "volume_prefix_unset"
        taken = _schema.occupied_slots(conn, environment, provider)
        options = free.get(provider, {})
        slot = next((letter for letter in SLOTS if letter in options and letter not in taken), None)
        if slot is None:
            return "all_slots_in_use"
    try:
        lease = service.signs.lease(
            provider, consumer_kind="modal_sandbox", consumer_label=plan.sandbox_name, selection=selection,
            account_id=account_id, ttl_seconds=LEASE_SECONDS, external_ref=plan.sandbox_name,
        )
    except NoSignInAvailable as exc:
        return exc.reason
    volume_label, volume = ("", None) if slot is None else free[provider][slot]
    _schema.insert(conn, {
        "lease_token": lease.token, "provider": provider, "environment": environment,
        "slot": slot or "", "modal_profile": profile, "volume": volume_label,
        "sign_in_id": lease.sign_in_id, "sandbox_name": plan.sandbox_name,
        "sandbox_app": plan.sandbox_app, "sandbox_id": None, "bound": 0, "held": 0,
        "created": service.now(),
    })
    return Claim(
        provider=provider, token=lease.token, sign_in_id=lease.sign_in_id, sign_in_name=lease.sign_in_name,
        slot=slot or "", volume_name=volume_label, volume=volume, lease=lease,
        account_id=lease.account_id, account_name=lease.account_name,
    )
