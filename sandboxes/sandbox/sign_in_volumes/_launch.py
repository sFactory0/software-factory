"""Working copies for one launch: claimed before the sandbox exists, mounted into it, bound once it does, and given back
when the launch fails before that.

A Factory Backend launch claims and stages here. A CLI launch asks the Factory Backend to do that over HTTP and gets
back only a slot and a lease token: the CLI never receives a blob.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Any, Callable, Iterator

import modal

from sandbox.providers import titles
from sandbox.sign_ins import ProviderLeases

from ._claim import PROVIDERS, Claim, ClaimPlan, validate_selections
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
        self.claims: dict[str, Claim] = {}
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
        """The slot label (A or C) an exclusive Sign-in was granted, or None."""
        claim = self.claims.get(provider)
        if claim is None or claim.token is None:
            return None
        return claim.slot or None

    def report(self) -> list[dict[str, Any]]:
        """Per Provider: the Sign-in granted, or the reason none was (the launch response's sign_ins)."""
        rows = []
        for provider in PROVIDERS:
            claim = self.claims.get(provider)
            if claim is None:
                rows.append({"provider": provider, "sign_in_id": None, "name": None, "reason": "not_used"})
            else:
                rows.append({"provider": provider, "sign_in_id": claim.sign_in_id,
                             "name": claim.sign_in_name, "reason": claim.reason})
        return rows

    def bind(self, sandbox_id: str) -> None:
        """The sandbox exists: record its id and bind each lease to the sandbox name. Failures are logged, not raised."""
        self.committed = True
        for claim in self.claims.values():
            if claim.token is None:
                continue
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
        for claim in self.claims.values():
            if claim.token is None:
                continue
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

    def _claim_here(self, selections: dict[str, str | None]) -> None:
        self._service = self._service or _default_service()
        plan = ClaimPlan(
            modal_profile=self.request.profile, sandbox_name=self.sandbox_name, sandbox_app=self.sandbox_app,
            providers=PROVIDERS, selections=selections, prefixes=slot_prefixes(self.config),
        )
        claim_set = self._service.claim(plan)
        self.claims = dict(claim_set.claims)
        for provider in EXCLUSIVE:
            claim = self.claims[provider]
            if claim.token is not None:
                self._mount(claim)
        self._shared_env()

    def _claim_remotely(self, selections: dict[str, str | None]) -> None:
        self._remote = FactoryBackendTransport(self.config)
        reply = self._remote.launch({
            "modal_profile": self.request.profile, "sandbox_name": self.sandbox_name,
            "app_name": self.sandbox_app, "sign_ins": selections,
        })
        for item in reply.get("providers", []):
            provider = item["provider"]
            claim = Claim(provider=provider, reason=item.get("reason"), sign_in_id=item.get("sign_in_id"),
                          sign_in_name=item.get("name"))
            if item.get("lease_token"):
                claim.token, claim.slot, claim.volume_name = item["lease_token"], item["slot"], item["volume"]
                self.claims[provider] = claim
                claim.volume = ModalAdapter().volume(item["volume"], client=self.client,
                                                     environment=item["environment"], create=False)
                claim.volume.hydrate()
                if claim.volume.object_id != item.get("volume_id"):
                    raise RuntimeError("Sign-in working copy is on a different Modal workspace than this launch")
                self._mount(claim)
            else:
                self.claims[provider] = claim
        for provider in SHARED:
            self.claims.setdefault(provider, Claim(provider=provider, reason=REMOTE_SHARED_REASON))

    def _mount(self, claim: Claim) -> None:
        """Name the slot for the sandbox and mount its Volume at the provider home, owner-only copies inside."""
        layout = layout_for(claim.provider)
        self.env[layout.profile_env] = claim.slot
        self.env[layout.home_env] = layout.home
        self.volumes[layout.home] = claim.volume.with_mount_options(sub_path=layout.mount_subpath)
        self.tags[sandbox_tag(claim.provider)] = self.sandbox_name

    def _shared_env(self) -> None:
        """Shared Sign-ins reach the sandbox as a Modal Secret built from the leased blobs (ACCOUNTS owns the mapping)."""
        leases = {p: c.lease for p, c in self.claims.items() if p in SHARED and c.lease is not None}
        if not leases:
            return
        from sandbox._launcher_secrets import provider_env_from_leases

        values = provider_env_from_leases(ProviderLeases(
            order=SHARED, leases=leases, reasons={p: c.reason or "" for p, c in self.claims.items() if p in SHARED}))
        if values:
            self.secrets.append(modal.Secret.from_dict(values))

    # Outcomes --------------------------------------------------------------------------------------

    def _log_outcomes(self) -> None:
        names = titles()
        for provider in PROVIDERS:
            claim = self.claims.get(provider)
            if claim is None:
                continue
            if claim.token is not None:
                self.log(f"{names[provider]} Sign-in: {claim.sign_in_name}")
            else:
                self.log(f"{names[provider]} Sign-in: none ({claim.reason or 'none_configured'})")

    def _bind_one(self, token: str, sandbox_id: str) -> bool:
        if self._remote is not None:
            return bool(self._remote.bind(token, {"sandbox_name": self.sandbox_name, "sandbox_id": sandbox_id}).get("bound"))
        return self._service.bind(token, self.sandbox_name, sandbox_id)

    def _release_one(self, token: str) -> str:
        if self._remote is not None:
            return self._remote.release(token, {"sandbox_name": self.sandbox_name})
        return self._service.release(token)


def _default_service() -> Any:
    from ._service import default_service

    return default_service()
