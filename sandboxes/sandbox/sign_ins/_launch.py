"""Launch-time acquisition: a Provider with no eligible Sign-in is skipped and the reason recorded."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from sandbox.providers import titles

from ._lease import Lease, NoSignInAvailable
from ._service import SignIns, sign_ins


@dataclass
class ProviderLeases:
    """The leases a launch holds, the reason for each Provider it could not lease, and the launch order."""

    order: tuple[str, ...] = ()
    leases: dict[str, Lease] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)

    def bind(self, external_ref: str) -> None:
        for lease in self.leases.values():
            lease.bind(external_ref)

    def release_all(self) -> None:
        """Release every lease even when one fails; the first failure is raised afterwards."""
        first_error: Exception | None = None
        for lease in self.leases.values():
            try:
                lease.release()
            except Exception as exc:  # noqa: BLE001 - every lease gets its release attempt
                first_error = first_error or exc
        if first_error is not None:
            raise first_error

    def hold_all(self, reason: str) -> None:
        for lease in self.leases.values():
            lease.hold(reason)

    def lines(self) -> list[str]:
        """Launch-log lines: the Sign-in each Provider uses, or why none is available."""
        names = titles()
        out: list[str] = []
        for provider in self.order:
            if provider in self.leases:
                out.append(f"{names[provider]} Sign-in: {self.leases[provider].sign_in_name}")
            else:
                out.append(f"{names[provider]} Sign-in: none ({self.reasons.get(provider, 'none_configured')})")
        return out


def acquire_for_launch(providers, *, consumer_kind: str, consumer_label: str,
                       selections: Mapping[str, str | None], ttl_seconds: float,
                       signs: SignIns | None = None) -> ProviderLeases:
    """Lease one Sign-in per Provider. A Provider with none eligible is recorded and skipped, never raised."""
    service = signs if signs is not None else sign_ins()
    result = ProviderLeases(order=tuple(providers))
    try:
        for provider in providers:
            try:
                result.leases[provider] = service.lease(
                    provider, consumer_kind=consumer_kind, consumer_label=consumer_label,
                    selection=selections.get(provider), ttl_seconds=ttl_seconds,
                )
            except NoSignInAvailable as exc:
                result.reasons[provider] = exc.reason
    except BaseException:
        try:
            result.release_all()
        except Exception:  # noqa: BLE001 - the original failure is the one the caller needs
            pass
        raise
    return result
