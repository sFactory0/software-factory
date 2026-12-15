"""Claims for one launch. A slot, its lease and its working-copy row commit in one transaction; staging follows.

Occupancy is checked and set inside the transaction that takes the lease, so two launches never take the same slot.
A launch whose staging fails gives back every claim it made before the error is raised.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from sandbox.sign_ins import Lease, NoSignInAvailable

from . import _schema
from ._layout import EXCLUSIVE, LEASE_SECONDS, SHARED, SLOTS, layout_for, volume_name
from ._settle import reconstruct, settle_token
from ._staging import legacy_claim_busy, stage

PROVIDERS = EXCLUSIVE + SHARED


def validate_selections(raw: Mapping[str, str] | None) -> dict[str, str | None]:
    """A launch's Sign-in selections: known Providers only, each a Sign-in id or ``automatic`` (None)."""
    selections: dict[str, str | None] = {}
    for provider, choice in (raw or {}).items():
        if provider not in PROVIDERS:
            raise ValueError(f"Unknown Provider in sign_ins: {provider}")
        if not isinstance(choice, str) or not choice.strip():
            raise ValueError(f"The {provider} Sign-in selection must be a Sign-in id or automatic")
        selections[provider] = None if choice == "automatic" else choice
    return selections


@dataclass(frozen=True)
class ClaimPlan:
    """What one launch asks for: its Modal Profile and sandbox, the Sign-in selections and the slot prefixes."""

    modal_profile: str | None
    sandbox_name: str
    sandbox_app: str
    providers: tuple[str, ...]
    selections: Mapping[str, str | None] = field(default_factory=dict)
    prefixes: Mapping[str, str] = field(default_factory=dict)


@dataclass
class Claim:
    """One Provider's outcome: a granted lease (with its slot when the Sign-in is exclusive) or the reason for none."""

    provider: str
    token: str | None = None
    sign_in_id: str | None = None
    sign_in_name: str | None = None
    reason: str | None = None
    slot: str = ""
    volume_name: str = ""
    volume: Any = None
    lease: Lease | None = None


@dataclass
class ClaimSet:
    modal_profile: str | None
    environment: str
    client: Any
    claims: dict[str, Claim]


def claim(service: Any, plan: ClaimPlan) -> ClaimSet:
    """Grant what can be granted. Returns every Provider's outcome; raises only when nothing was left behind."""
    profile, environment, client = service.modal.scope(plan.modal_profile)
    claims = {provider: Claim(provider=provider) for provider in plan.providers}
    free = _free_slots(service, plan, environment, client)
    _commit(service, plan, claims, free, environment, profile)
    try:
        for provider in plan.providers:
            granted = claims[provider]
            if provider in EXCLUSIVE and granted.lease is not None:
                stage(granted.volume, layout_for(provider), granted.lease.files)
                granted.lease.files = {}  # The staged copy lives on the Volume; drop the in-memory one now.
    except BaseException:
        for granted in claims.values():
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


def _commit(service: Any, plan: ClaimPlan, claims: dict[str, Claim], free: dict, environment: str,
            profile: str | None) -> None:
    with service.database.transaction() as conn:
        for provider in plan.providers:
            granted = claims[provider]
            slot = None
            if provider in EXCLUSIVE:
                if not plan.prefixes.get(provider):
                    granted.reason = "volume_prefix_unset"
                    continue
                taken = _schema.occupied_slots(conn, environment, provider)
                options = free.get(provider, {})
                slot = next((letter for letter in SLOTS if letter in options and letter not in taken), None)
                if slot is None:
                    granted.reason = "all_slots_in_use"
                    continue
            try:
                lease = service.signs.lease(
                    provider, consumer_kind="modal_sandbox", consumer_label=plan.sandbox_name,
                    selection=plan.selections.get(provider), ttl_seconds=LEASE_SECONDS, external_ref=plan.sandbox_name,
                )
            except NoSignInAvailable as exc:
                granted.reason = exc.reason
                continue
            volume_label, volume = ("", None) if slot is None else (free[provider][slot][0], free[provider][slot][1])
            granted.lease, granted.token = lease, lease.token
            granted.sign_in_id, granted.sign_in_name = lease.sign_in_id, lease.sign_in_name
            granted.slot, granted.volume_name, granted.volume = slot or "", volume_label, volume
            _schema.insert(conn, {
                "lease_token": lease.token, "provider": provider, "environment": environment,
                "slot": slot or "", "modal_profile": profile, "volume": volume_label,
                "sign_in_id": lease.sign_in_id, "sandbox_name": plan.sandbox_name,
                "sandbox_app": plan.sandbox_app, "sandbox_id": None, "bound": 0, "held": 0,
                "created": service.now(),
            })
