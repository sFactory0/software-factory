"""Working copies for one launch: claimed before the sandbox exists, mounted into it, bound once it does, and given back
when the launch fails before that.

A Factory Backend launch claims and stages here. A CLI launch asks the Factory Backend to do that over HTTP and gets
back only the slots and lease tokens: the CLI never receives a blob. Each selected account of a Provider is one claim,
primary first: the primary mounts at the Provider's home and every other account at a home of its own.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Mapping

import modal

from sandbox.providers import titles
from sandbox.sign_ins import ProviderLeases, Selection, account_home, instance_ids, validate_selections

from ._claim import PROVIDERS, Claim, ClaimPlan
from ._layout import EXCLUSIVE, SHARED, layout_for, sandbox_tag, slot_prefixes
from ._modal import ModalAdapter
from ._transport import FactoryBackendTransport

logger = logging.getLogger(__name__)
# Shared Sign-ins reach a sandbox only from the Factory Host, as before; a CLI launch gets this reason for them.
REMOTE_SHARED_REASON = "factory_host_only"


def is_in_process() -> bool:
    return os.environ.get("FACTORY_BACKEND_LOCAL") == "1" or not modal.is_local()


@contextmanager
def working_copies_for_launch(config: dict, request: Any, client: Any, env: dict, volumes: dict, tags: dict,
                              log: Callable[[str], None], *, enabled: bool = True, service: Any = None,
                              in_process: bool | None = None) -> Iterator["LaunchCopies"]:
    """Claim and mount the launch's Sign-ins on enter, give them back if the block fails, and keep them once bound."""
    launch = LaunchCopies(config, request, client, env, volumes, tags, log, service=service,
                          in_process=is_in_process() if in_process is None else in_process)
    try:
        if enabled:
            launch.acquire()
        yield launch
    except BaseException:
        launch.rollback()
        raise


class LaunchCopies:
    """The working copies a launch holds. ``bind`` commits them to the sandbox; leaving early gives them back."""

    def __init__(self, config: dict, request: Any, client: Any, env: dict, volumes: dict, tags: dict,
                 log: Callable[[str], None], *, service: Any, in_process: bool) -> None:
        self.config, self.request, self.client = config, request, client
        self.env, self.volumes, self.tags, self.log = env, volumes, tags, log
        self.sandbox_name, self.sandbox_app = tags["instance_name"], tags["app_name"]
        self.in_process = in_process
        self._service = service
        self._remote: FactoryBackendTransport | None = None
        self.claims: dict[str, list[Claim]] = {}
        self.secrets: list[Any] = []
        self.committed = False

    def acquire(self) -> None:
        selections = validate_selections(getattr(self.request, "sign_ins", None))
        if self.in_process:
            self._claim_here(selections)
        else:
            self._claim_remotely(selections)
        self._log_outcomes()

    def label(self, provider: str) -> str | None:
        """The slot label (A or C) of the primary account's exclusive working copy, or None."""
        granted = self._granted(provider)
        return (granted[0].slot or None) if granted else None

    def report(self) -> list[dict[str, Any]]:
        """Per Provider, primary first: one row per Sign-in granted, or the reason none was (the launch response's sign_ins)."""
        rows: list[dict[str, Any]] = []
        for provider in PROVIDERS:
            entries = self.claims.get(provider)
            if not entries:
                rows.append(_row(provider, "not_used"))
                continue
            granted = self._granted(provider)
            if not granted:
                rows.append(_row(provider, entries[0].reason))
                continue
            instances = self._instance_ids(provider)
            for index, claim in enumerate(granted):
                rows.append({
                    "provider": provider, "sign_in_id": claim.sign_in_id, "name": claim.sign_in_name, "reason": None,
                    "account_id": claim.account_id, "account_name": claim.account_name, "primary": claim.primary,
                    "instance_id": instances[index],
                })
        return rows

    def instance_plan(self) -> dict[str, list[dict[str, Any]]]:
        """The accounts after each Provider's primary: the instance each gets and, for exclusive Providers, its home.

        Only Providers with such an account appear. The primary stays on the default instance and home.
        """
        plan: dict[str, list[dict[str, Any]]] = {}
        for provider in PROVIDERS:
            granted = self._granted(provider)
            instances = self._instance_ids(provider)
            extras = []
            for index in range(1, len(granted)):
                entry: dict[str, Any] = {"instance_id": instances[index], "display_name": granted[index].account_name or ""}
                if provider in EXCLUSIVE:
                    entry["home"] = account_home(layout_for(provider).home, index)
                extras.append(entry)
            if extras:
                plan[provider] = extras
        return plan

    def bind(self, sandbox_id: str) -> None:
        """The sandbox exists: record its id and bind each lease to the sandbox name. Failures are logged, not raised."""
        self.committed = True
        for claim in self._all_granted():
            try:
                bound = self._bind_one(claim.token, sandbox_id)
            except Exception:  # noqa: BLE001 - a launch that exists must not fail on bookkeeping
                bound = False
            if not bound:
                self.log(f"Could not record the {titles()[claim.provider]} Sign-in working copy. "
                         "It is reconciled by sandbox name.")

    def rollback(self) -> None:
        """Give back every claim of a launch whose sandbox was never bound. Never raises."""
        if self.committed:
            return
        for claim in self._all_granted():
            try:
                result = self._release_one(claim.token)
            except Exception:  # noqa: BLE001 - the original failure is the one the caller needs
                result = "unknown"
            title = titles()[claim.provider]
            if result == "collected":
                self.log(f"Released the {title} Sign-in: the sandbox was never created.")
            else:
                self.log(f"Kept the {title} Sign-in working copy ({result}). It is reconciled later.")

    # Acquisition ---------------------------------------------------------------------------------

    def _claim_here(self, selections: Mapping[str, Selection]) -> None:
        self._service = self._service or _default_service()
        plan = ClaimPlan(
            modal_profile=self.request.profile, sandbox_name=self.sandbox_name, sandbox_app=self.sandbox_app,
            providers=PROVIDERS, selections=selections, prefixes=slot_prefixes(self.config),
        )
        self.claims = dict(self._service.claim(plan).claims)
        self._mount_all()
        self._shared_env()

    def _claim_remotely(self, selections: Mapping[str, Selection]) -> None:
        self._remote = FactoryBackendTransport(self.config)
        reply = self._remote.launch({
            "modal_profile": self.request.profile, "sandbox_name": self.sandbox_name,
            "app_name": self.sandbox_app, "sign_ins": _wire(selections),
        })
        for item in reply.get("providers", []):
            provider = item["provider"]
            claim = Claim(provider=provider, reason=item.get("reason"), sign_in_id=item.get("sign_in_id"),
                          sign_in_name=item.get("name"), account_id=item.get("account_id"),
                          account_name=item.get("account_name"))
            if item.get("lease_token"):
                claim.token, claim.slot, claim.volume_name = item["lease_token"], item["slot"], item["volume"]
                claim.primary = not self._granted(provider)
            # Recorded before the Volume is checked, so a rollback gives this lease back too.
            self.claims.setdefault(provider, []).append(claim)
            if claim.token is not None:
                claim.volume = ModalAdapter().volume(item["volume"], client=self.client,
                                                     environment=item["environment"], create=False)
                claim.volume.hydrate()
                if claim.volume.object_id != item.get("volume_id"):
                    raise RuntimeError("Sign-in working copy is on a different Modal workspace than this launch")
        for provider in SHARED:
            self.claims.setdefault(provider, [Claim(provider=provider, reason=REMOTE_SHARED_REASON)])
        self._mount_all()

    def _mount_all(self) -> None:
        """Mount every exclusive working copy: the primary at the Provider's home, each other account at its own home."""
        for provider in EXCLUSIVE:
            for index, claim in enumerate(self._granted(provider)):
                self._mount(claim, index)

    def _mount(self, claim: Claim, index: int) -> None:
        """Mount one working copy's Volume with owner-only copies inside. Only the primary names its slot for the sandbox."""
        layout = layout_for(claim.provider)
        if index == 0:
            self.env[layout.profile_env] = claim.slot
            self.env[layout.home_env] = layout.home
        self.volumes[account_home(layout.home, index)] = claim.volume.with_mount_options(sub_path=layout.mount_subpath)
        self.tags[sandbox_tag(claim.provider)] = self.sandbox_name

    def _shared_env(self) -> None:
        """Shared Sign-ins reach the sandbox as one Modal Secret built from every leased account, primary first."""
        leases = {p: [claim.lease for claim in self._granted(p) if claim.lease is not None] for p in SHARED}
        leases = {p: held for p, held in leases.items() if held}
        if not leases:
            return
        from sandbox._launcher_secrets import provider_env_from_leases

        reasons = {p: (entries[0].reason or "") for p, entries in self.claims.items() if p in SHARED and entries}
        values = provider_env_from_leases(ProviderLeases(order=SHARED, leases=leases, reasons=reasons))
        if values:
            self.secrets.append(modal.Secret.from_dict(values))

    # Outcomes --------------------------------------------------------------------------------------

    def _log_outcomes(self) -> None:
        names = titles()
        for provider in PROVIDERS:
            entries = self.claims.get(provider)
            if not entries:
                continue
            granted = self._granted(provider)
            if not granted:
                self.log(f"{names[provider]} Sign-in: none ({entries[0].reason or 'none_configured'})")
            for claim in granted:
                if len(granted) == 1:
                    self.log(f"{names[provider]} Sign-in: {claim.sign_in_name}")
                else:
                    self.log(f"{names[provider]} Sign-in: {claim.account_name} · {claim.sign_in_name}")

    def _granted(self, provider: str) -> list[Claim]:
        """The Provider's granted leases, primary first."""
        return [claim for claim in self.claims.get(provider, []) if claim.token is not None]

    def _all_granted(self) -> list[Claim]:
        return [claim for entries in self.claims.values() for claim in entries if claim.token is not None]

    def _instance_ids(self, provider: str) -> list[str]:
        """The provider instance id of each granted account, primary first (the names come from the accounts)."""
        return instance_ids(provider, [claim.account_name or "" for claim in self._granted(provider)])

    def _bind_one(self, token: str, sandbox_id: str) -> bool:
        if self._remote is not None:
            return bool(self._remote.bind(token, {"sandbox_name": self.sandbox_name, "sandbox_id": sandbox_id}).get("bound"))
        return self._service.bind(token, self.sandbox_name, sandbox_id)

    def _release_one(self, token: str) -> str:
        if self._remote is not None:
            return self._remote.release(token, {"sandbox_name": self.sandbox_name})
        return self._service.release(token)


def _row(provider: str, reason: str | None) -> dict[str, Any]:
    """The report row of a Provider with no Sign-in granted: it names the reason and no account."""
    return {"provider": provider, "sign_in_id": None, "name": None, "reason": reason, "account_id": None,
            "account_name": None, "primary": False, "instance_id": None}


def _wire(selections: Mapping[str, Selection]) -> dict[str, str | list[str]]:
    """The selections as JSON: ``automatic``, a Sign-in id, or the account ids in the order the launch selected them."""
    wire: dict[str, str | list[str]] = {}
    for provider, choice in selections.items():
        if choice is None:
            wire[provider] = "automatic"
        elif isinstance(choice, tuple):
            wire[provider] = list(choice)
        else:
            wire[provider] = choice
    return wire


def _default_service() -> Any:
    from ._service import default_service

    return default_service()
