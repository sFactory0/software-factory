"""The Modal Sign-in service: CLI launch claims, after-bind staging, and settlement."""

from __future__ import annotations

import logging
import secrets
from typing import Any, Callable, Mapping

import modal

from sandbox.profiles import get_client_for_profile
from sandbox.sign_in_consumers import hold_all, live_leases, release_all
from sandbox.sign_ins import NONE, LeaseLost, SelectedAccountUnavailable, SignIns, validate_selections

from . import _providers
from ._providers import (
    CONSUMER_KIND,
    EXCLUSIVE,
    LEASE_SECONDS,
    PROVIDER_IDS,
    build_plan,
    reattach,
    settle_sandbox,
    stage_credentials,
    touch_ready,
    wait_for_snapshot_scrub,
)

logger = logging.getLogger(__name__)
RELEASE_UNCONFIRMED = "Sandbox state could not be confirmed; its Sign-ins stay reserved until an operator recovers them"


class ModalSignInsService:
    """Serve the CLI's lease, stage, and release endpoints over the Sign-in store."""

    def __init__(
        self,
        signs: SignIns | None = None,
        store: Any = None,
        *,
        client_factory: Callable[[str | None], Any] = get_client_for_profile,
        sandbox_factory: Callable[..., Any] = modal.Sandbox.from_id,
    ) -> None:
        self._signs = signs
        self._store = store
        self._client_factory = client_factory
        self._sandbox_factory = sandbox_factory

    @property
    def store(self) -> Any:
        if self._store is None:
            from sandbox.apps._store import get_default_store

            self._store = get_default_store()
        return self._store

    @property
    def signs(self) -> SignIns:
        if self._signs is None:
            self._signs = _providers.signs_for(self.store)
        return self._signs

    # CLI launch claims -------------------------------------------------------------------------

    def claim_for_cli(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Lease the exclusive accounts for one CLI launch; return names, tokens, and the secret-free plan env."""
        sandbox_name = str(body["sandbox_name"])
        selections = validate_selections(body.get("sign_ins"))
        leases = _providers.acquire(
            None, label=sandbox_name, selections=selections, ttl_seconds=LEASE_SECONDS,
            providers=EXCLUSIVE, signs=self.signs, external_ref=sandbox_name,
        )
        plan = build_plan(leases, stage_token=secrets.token_hex(16))
        providers = self._cli_provider_rows(leases, selections)
        return {"providers": providers, "env": plan.env}

    def _cli_provider_rows(self, leases: Any, selections: Mapping[str, Selection] | None = None) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for provider in EXCLUSIVE:
            held = leases.leases.get(provider) or []
            if not held:
                rows.append({
                    "provider": provider, "sign_in_id": None, "name": None,
                    "reason": leases.reasons.get(provider, "none_configured"), "lease_token": None,
                    "account_id": None, "account_name": None, "primary": False, "instance_id": None,
                })
                continue
            from sandbox.sign_ins import instance_ids

            ids = instance_ids(provider, [lease.account_name for lease in held])
            for index, lease in enumerate(held):
                rows.append({
                    "provider": provider, "sign_in_id": lease.sign_in_id, "name": lease.sign_in_name,
                    "reason": None, "lease_token": lease.token, "account_id": lease.account_id,
                    "account_name": lease.account_name, "primary": index == 0, "instance_id": ids[index],
                })
        for provider in PROVIDER_IDS:
            if provider in EXCLUSIVE or (selections or {}).get(provider) is not NONE:
                continue
            rows.append({
                "provider": provider, "sign_in_id": None, "name": None,
                "reason": leases.reasons.get(provider, "not_selected"), "lease_token": None,
                "account_id": None, "account_name": None, "primary": False, "instance_id": None,
            })
        return rows

    # After-bind staging ------------------------------------------------------------------------

    def bind(self, token: str, body: Mapping[str, Any]) -> bool:
        """Stage every unbound lease of a CLI launch into the created sandbox, then bind and release its startup."""
        try:
            lease = self.signs.reattach(token)
        except LeaseLost:
            return False
        sandbox_name = str(body["sandbox_name"])
        sandbox_id = str(body["sandbox_id"])
        if lease.external_ref == sandbox_id:
            return True
        if lease.external_ref not in (None, sandbox_name):
            raise RuntimeError("This Sign-in lease belongs to another sandbox")
        group = self._unbound_group(sandbox_name, token, lease)
        sandbox = self._attach(sandbox_id, body.get("modal_profile"))
        accounts = self._load_accounts(group)
        if body.get("from_snapshot") and body.get("stage_token"):
            wait_for_snapshot_scrub(sandbox, body.get("stage_token"))
        staged = stage_credentials(sandbox, accounts)
        for _, entry in accounts:
            entry.bind(sandbox_id)
        if staged:
            touch_ready(sandbox, body.get("stage_token"))
        self._record_provider_leases(sandbox_id, sandbox_name, body.get("modal_profile"), group)
        return True

    def _unbound_group(self, sandbox_name: str, token: str, lease: Any) -> list[Any]:
        ref = lease.external_ref if lease.external_ref not in (None, sandbox_name) else sandbox_name
        rows = [entry for _, entry in live_leases(
            self.signs, consumer_kind=CONSUMER_KIND, external_ref=ref,
        )]
        if not any(entry.token == token for entry in rows):
            rows = [lease, *[entry for entry in rows if entry.token != token]]
        return rows

    def _load_accounts(self, leases: list[Any]) -> list[tuple[int, Any]]:
        counts: dict[str, int] = {}
        accounts: list[tuple[int, Any]] = []
        for lease in leases:
            index = counts.get(lease.provider, 0)
            counts[lease.provider] = index + 1
            if lease.sharing == "exclusive":
                lease.files = self.signs.credential_files(lease.sign_in_id)
            accounts.append((index, lease))
        return accounts

    def _record_provider_leases(self, sandbox_id: str, sandbox_name: str, profile: str | None,
                                leases: list[Any]) -> None:
        try:
            from sandbox.apps._features import SandboxFeatures

            rows = self._provider_rows(leases)
            existing = self.store.get_sandbox_features(sandbox_id)
            if existing is None:
                self.store.record_sandbox_features(SandboxFeatures(
                    sandbox_id=sandbox_id, sandbox_name=sandbox_name, profile=profile,
                    provider_leases=rows,
                ))
            elif not existing.provider_leases:
                self.store.record_sandbox_features(existing.model_copy(update={"provider_leases": rows}))
        except Exception as exc:  # noqa: BLE001 - termination falls back to live lease order
            logger.warning("Could not record provider leases for %s (%s)", sandbox_id, type(exc).__name__)

    def _provider_rows(self, leases: list[Any]) -> list[dict[str, Any]]:
        from sandbox.sign_ins import instance_ids

        rows: list[dict[str, Any]] = []
        for provider in EXCLUSIVE:
            held = [lease for lease in leases if lease.provider == provider]
            if not held:
                continue
            ids = instance_ids(provider, [lease.account_name for lease in held])
            for index, lease in enumerate(held):
                rows.append({
                    "provider": provider, "sign_in_id": lease.sign_in_id, "name": lease.sign_in_name,
                    "reason": None, "account_id": lease.account_id, "account_name": lease.account_name,
                    "primary": index == 0, "instance_id": ids[index],
                })
        return rows

    # Release and failed-launch settlement -------------------------------------------------------

    def release(self, token: str, body: Mapping[str, Any]) -> str:
        """Settle a CLI launch's leases: unbound ones are given back, bound ones save back and terminate first."""
        try:
            lease = self.signs.reattach(token)
        except LeaseLost:
            return "unknown"
        sandbox_name = str(body.get("sandbox_name") or lease.consumer_label or "")
        bound = bool(lease.external_ref and lease.external_ref != sandbox_name)
        if bound:
            return self._release_bound(lease.external_ref, body.get("modal_profile"))
        group = self._unbound_group(sandbox_name, token, lease) if sandbox_name else [lease]
        sandbox_id = body.get("sandbox_id")
        if not sandbox_id:
            release_all(group)
            return "collected"
        try:
            sandbox = self._attach_optional(str(sandbox_id), body.get("modal_profile"))
        except Exception:
            hold_all(group, RELEASE_UNCONFIRMED)
            raise
        if sandbox is None:
            release_all(group)
            return "collected"
        accounts = list(enumerate(group))
        outcome = settle_sandbox(sandbox, accounts, attempted=False)
        return "held" if outcome["held"] else "collected"

    def _release_bound(self, sandbox_id: str, profile: str | None) -> str:
        sandbox_id = str(sandbox_id)
        accounts = reattach(self.signs, sandbox_id, self._provider_leases(sandbox_id))
        if not accounts:
            return "unknown"
        try:
            sandbox = self._attach_optional(sandbox_id, profile)
        except Exception:
            hold_all([lease for _, lease in accounts], RELEASE_UNCONFIRMED)
            raise
        if sandbox is None:
            hold_all([lease for _, lease in accounts], "Sandbox was not found while saving its Sign-ins back")
            return "held"
        outcome = settle_sandbox(sandbox, accounts, attempted=True)
        return "held" if outcome["held"] else "collected"

    def _provider_leases(self, sandbox_id: str) -> list[dict[str, Any]]:
        try:
            features = self.store.get_sandbox_features(sandbox_id)
            return list(getattr(features, "provider_leases", None) or []) if features is not None else []
        except Exception:  # noqa: BLE001 - fall back to lease order
            return []

    def terminate(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Settle the backend-owned leases of a sandbox and terminate it under confirmation.

        ``handled`` is False when the backend holds no live lease for the sandbox, so a local CLI can
        finish its local-only termination. Otherwise the backend reads provider files back, saves,
        terminates, and releases or holds the leases.
        """
        sandbox_id = str(body["sandbox_id"])
        features = None
        try:
            features = self.store.get_sandbox_features(sandbox_id)
        except Exception:  # noqa: BLE001 - live leases still identify the sandbox
            features = None
        accounts = reattach(
            self.signs, sandbox_id,
            getattr(features, "provider_leases", None) if features is not None else None,
        )
        if not accounts:
            return {"handled": False, "providers": {"saved": [], "held": []}}
        stored_profile = getattr(features, "profile", None) if features is not None else None
        try:
            sandbox = self._attach_for_termination(sandbox_id, body.get("modal_profile"), stored_profile)
        except Exception:
            hold_all([lease for _, lease in accounts], RELEASE_UNCONFIRMED)
            raise
        if sandbox is None:
            hold_all([lease for _, lease in accounts], "Sandbox was not found while saving its Sign-ins back")
            raise RuntimeError(
                "The Modal sandbox could not be found for termination; its Sign-ins stay reserved until an "
                "operator recovers them"
            )
        outcome = settle_sandbox(sandbox, accounts, attempted=True, log=logger.warning)
        return {"handled": True, "providers": outcome}

    def _attach_for_termination(self, sandbox_id: str, requested: Any, stored: str | None) -> Any:
        """Attach with the requested profile, then the stored profile and the active default, so a missing
        default-profile name never hides the sandbox in another workspace."""
        candidates: list[str | None] = []
        for candidate in (requested, stored, None):
            normalized = None if candidate == "all" else candidate
            if normalized not in candidates:
                candidates.append(normalized)
        last_error: Exception | None = None
        for candidate in candidates:
            try:
                sandbox = self._attach_optional(sandbox_id, candidate)
            except Exception as exc:  # noqa: BLE001 - try the next owner profile before failing closed
                last_error = exc
                continue
            if sandbox is not None:
                return sandbox
        if last_error is not None:
            raise last_error
        return None

    # Modal handles ------------------------------------------------------------------------------

    def _attach(self, sandbox_id: str, profile: str | None) -> Any:
        sandbox = self._attach_optional(sandbox_id, profile)
        if sandbox is None:
            raise RuntimeError("The Modal sandbox was not found")
        code = sandbox.poll()
        if code is not None:
            raise RuntimeError("The Modal sandbox is not running")
        return sandbox

    def _attach_optional(self, sandbox_id: str, profile: str | None) -> Any:
        """Return the sandbox handle, or None when Modal confirms it does not exist."""
        try:
            client = self._client_factory(profile)
            sandbox = self._sandbox_factory(sandbox_id, client=client)
        except modal.exception.NotFoundError:
            return None
        except Exception as exc:
            raise RuntimeError("Modal could not be reached for the sandbox") from exc
        try:
            sandbox.poll()
        except modal.exception.NotFoundError:
            return None
        except Exception as exc:
            raise RuntimeError("Modal could not confirm the sandbox state") from exc
        return sandbox


def unavailable_detail(exc: SelectedAccountUnavailable) -> dict[str, Any]:
    """The ``detail`` of the 409 for a selected account that cannot be leased."""
    return exc.detail()
