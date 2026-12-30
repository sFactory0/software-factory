"""Launch-time acquisition: a Provider with no eligible Sign-in is skipped and the reason recorded.

A launch selects one value per Provider (``Selection``): automatic, one Sign-in id, the Provider Accounts it checked,
or the explicit ``none`` selection that skips leasing for that Provider (``NONE``).
Selected accounts are leased in account order, and the first one that cannot be leased stops the launch.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from sandbox.providers import ids, titles

from ._lease import AUTOMATIC, Lease, NoSignInAvailable, SelectedAccountUnavailable
from ._selection import NOT_SELECTED
from ._service import SignIns, sign_ins


class LaunchSelection(Enum):
    """A launch selection that cannot be confused with a Sign-in id."""

    NONE = "none"


# The explicit launch selection ``"none"``: skip leasing for this Provider and record ``not_selected``.
NONE = LaunchSelection.NONE
# None is automatic, a str is one Sign-in id, NONE skips leasing, and a tuple is the ids of the Provider Accounts.
Selection = str | None | tuple[str, ...] | LaunchSelection


def validate_selections(raw: Mapping[str, Any] | None) -> dict[str, Selection]:
    """A launch's selections from request values, keyed by Provider.

    A value is automatic (``None`` or ``"automatic"``), ``"none"`` to skip leasing for the Provider, a Sign-in id,
    or a non-empty list of distinct account ids. Raises ``ValueError`` for an unknown Provider, an empty or repeated
    list, or a value that is not text.
    """
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ValueError("sign_ins must map each Provider to a selection")
    known = ids()
    selections: dict[str, Selection] = {}
    for provider, choice in raw.items():
        if provider not in known:
            raise ValueError(f"Unknown Provider in sign_ins: {provider}")
        selections[provider] = _selection_value(provider, choice)
    return selections


def _selection_value(provider: str, choice: Any) -> Selection:
    if choice is None or choice == AUTOMATIC:
        return None
    if isinstance(choice, str):
        if choice == NONE.value:
            return NONE
        if not choice.strip():
            raise ValueError(
                f"The {provider} Sign-in selection must be a Sign-in id, automatic, none, or a list of account ids"
            )
        return choice
    if isinstance(choice, (list, tuple)):
        if not choice:
            raise ValueError(f"The {provider} account selection must name at least one account")
        if not all(isinstance(account_id, str) and account_id.strip() for account_id in choice):
            raise ValueError(f"The {provider} account selection must list account ids as text")
        if len(set(choice)) != len(choice):
            raise ValueError(f"The {provider} account selection lists an account more than once")
        return tuple(choice)
    raise ValueError(
        f"The {provider} Sign-in selection must be a Sign-in id, automatic, none, or a list of account ids"
    )


@dataclass
class ProviderLeases:
    """The leases a launch holds, the reason for each Provider it could not lease, and the launch order.

    ``leases[provider]`` lists the Provider's leases with the primary Selected Account first. An automatic or named
    Provider has a one-element list.
    """

    order: tuple[str, ...] = ()
    leases: dict[str, list[Lease]] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)

    def primary(self, provider: str) -> Lease | None:
        """The Provider's first lease: its primary Selected Account, or its one automatic or named lease."""
        held = self.leases.get(provider)
        return held[0] if held else None

    def all_leases(self) -> list[Lease]:
        """Every lease: Providers in launch order, each Provider's primary first."""
        providers = [*self.order, *(provider for provider in self.leases if provider not in self.order)]
        return [lease for provider in providers for lease in self.leases.get(provider, [])]

    def bind(self, external_ref: str) -> None:
        for lease in self.all_leases():
            lease.bind(external_ref)

    def release_all(self) -> None:
        """Release every lease even when one fails; the first failure is raised afterwards."""
        first_error: Exception | None = None
        for lease in self.all_leases():
            try:
                lease.release()
            except Exception as exc:  # noqa: BLE001 - every lease gets its release attempt
                first_error = first_error or exc
        if first_error is not None:
            raise first_error

    def hold_all(self, reason: str) -> None:
        for lease in self.all_leases():
            lease.hold(reason)

    def lines(self) -> list[str]:
        """Launch-log lines: the Sign-in each Provider uses, one line per selected account, or why none is available."""
        names = titles()
        out: list[str] = []
        for provider in self.order:
            held = self.leases.get(provider, [])
            if len(held) == 1:
                out.append(f"{names[provider]} Sign-in: {held[0].sign_in_name}")
            elif held:
                out.extend(f"{names[provider]} Sign-in: {lease.account_name} · {lease.sign_in_name}" for lease in held)
            else:
                out.append(f"{names[provider]} Sign-in: none ({self.reasons.get(provider, 'none_configured')})")
        return out


def _lease_accounts(service: SignIns, result: ProviderLeases, provider: str, account_ids: Sequence[str], *,
                    consumer_kind: str, consumer_label: str, ttl_seconds: float,
                    external_ref: str | None = None) -> None:
    """One lease per selected account, in account order. Each lease joins ``result`` as soon as it is taken, so the
    caller's rollback releases the ones taken before a later account fails."""
    if not account_ids:
        raise ValueError(f"The {provider} account selection must name at least one account")
    views = service.accounts(provider)
    rank = {view["id"]: index for index, view in enumerate(views)}
    names = {view["id"]: view["name"] for view in views}
    for account_id in sorted(set(account_ids), key=lambda item: (rank.get(item, len(rank)), item)):
        try:
            lease = service.lease(provider, consumer_kind=consumer_kind, consumer_label=consumer_label,
                                  account_id=account_id, ttl_seconds=ttl_seconds, external_ref=external_ref)
        except NoSignInAvailable as exc:
            name = names.get(account_id, account_id)
            raise SelectedAccountUnavailable(provider, account_id, name, exc.reason) from exc
        result.leases.setdefault(provider, []).append(lease)


def acquire_for_launch(providers, *, consumer_kind: str, consumer_label: str, selections: Mapping[str, Selection],
                       ttl_seconds: float, signs: SignIns | None = None,
                       external_ref: str | None = None) -> ProviderLeases:
    """Lease each Provider's selection. An automatic or named Provider with none eligible is recorded and skipped.
    An explicit ``NONE`` selection skips leasing for its Provider and records ``not_selected``.

    An explicit account that cannot be leased stops the launch: every lease this call took is released, and
    ``SelectedAccountUnavailable`` names the account and its reason.
    """
    service = signs if signs is not None else sign_ins()
    result = ProviderLeases(order=tuple(providers))
    try:
        for provider in providers:
            choice = selections.get(provider)
            if choice is NONE:
                result.reasons[provider] = NOT_SELECTED
                continue
            if isinstance(choice, (list, tuple)):
                _lease_accounts(service, result, provider, choice, consumer_kind=consumer_kind,
                                consumer_label=consumer_label, ttl_seconds=ttl_seconds, external_ref=external_ref)
                continue
            try:
                lease = service.lease(provider, consumer_kind=consumer_kind, consumer_label=consumer_label,
                                      selection=choice, ttl_seconds=ttl_seconds, external_ref=external_ref)
            except NoSignInAvailable as exc:
                result.reasons[provider] = exc.reason
            else:
                result.leases[provider] = [lease]
    except BaseException:
        try:
            result.release_all()
        except Exception:  # noqa: BLE001 - the original failure is the one the caller needs
            pass
        raise
    return result
