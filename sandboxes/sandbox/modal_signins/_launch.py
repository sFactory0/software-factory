"""Modal launch Sign-in claims: lease before create, stage inside the sandbox after create, settle on failure.

An in-process Factory Backend launch acquires leases and stages directly. A CLI launch asks the
Factory Backend to lease before create and to stage the created sandbox after bind; credential
blobs never travel to the CLI. No working Volume is created, mounted, or recorded.
"""

from __future__ import annotations

import logging
import os
import secrets
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Mapping

import modal

from sandbox.providers import titles
from sandbox.sign_in_consumers import release_all
from sandbox.sign_ins import NONE, ProviderLeases, Selection, validate_selections

from ._providers import (
    CONSUMER_KIND,
    EXCLUSIVE,
    LEASE_SECONDS,
    PROVIDER_IDS,
    SHARED,
    attachment_records,
    build_plan,
    indexed,
    settle_sandbox,
    stage_credentials,
    touch_ready,
    wait_for_snapshot_scrub,
)
from ._providers import acquire as acquire_providers
from ._transport import FactoryBackendTransport

logger = logging.getLogger(__name__)
REMOTE_SHARED_REASON = "factory_host_only"


def is_in_process() -> bool:
    return os.environ.get("FACTORY_BACKEND_LOCAL") == "1" or not modal.is_local()


@contextmanager
def modal_sign_ins_for_launch(
    config: Mapping[str, str] | None,
    request: Any,
    client: Any,
    log: Callable[[str], None],
    *,
    sandbox_name: str,
    app_name: str,
    enabled: bool = True,
    signs: Any = None,
    in_process: bool | None = None,
) -> Iterator["ModalSignIns"]:
    """Acquire a launch's Sign-ins on enter, stage after bind, and settle any failure before it exits."""
    claims = ModalSignIns(
        config, request, client, log, sandbox_name=sandbox_name, app_name=app_name,
        signs=signs, in_process=is_in_process() if in_process is None else in_process,
    )
    try:
        if enabled:
            claims.acquire()
        yield claims
    except BaseException:
        claims.rollback()
        raise


class ModalSignIns:
    """The Sign-in claims one Modal launch holds, and the operations that stage or settle them."""

    def __init__(
        self,
        config: Mapping[str, str] | None,
        request: Any,
        client: Any,
        log: Callable[[str], None],
        *,
        sandbox_name: str,
        app_name: str,
        signs: Any = None,
        in_process: bool = True,
    ) -> None:
        self.config = dict(config or {})
        self.request = request
        self.client = client
        self.log = log
        self.sandbox_name = sandbox_name
        self.app_name = app_name
        self.in_process = in_process
        self._signs = signs
        self.leases: ProviderLeases | None = None
        self.plan: Any = None
        self.secrets: list[Any] = []
        self.accounts: list[tuple[int, Any]] = []
        self.sandbox: Any = None
        self.sandbox_id: str | None = None
        self.staged = False
        self.committed = False
        self._remote: FactoryBackendTransport | None = None
        self._tokens: list[str] = []
        self._remote_report: list[dict[str, Any]] = []
        self._remote_env: dict[str, str] = {}
        self._stage_token: str | None = None
        self._enabled = False
        self._rolled_back = False

    def acquire(self) -> None:
        self._enabled = True
        selections = validate_selections(getattr(self.request, "sign_ins", None))
        if self.in_process:
            self._acquire_here(selections)
        else:
            self._acquire_remotely(selections)
        self._log_outcomes()

    def apply_env(self, env: dict[str, str]) -> None:
        """Add the secret-free Provider Plan environment to the Modal sandbox environment."""
        if self.in_process:
            if self.plan is not None:
                env.update(self.plan.env)
        else:
            env.update(self._remote_env)

    def report(self) -> list[dict[str, Any]]:
        """Per Provider, primary first: one row per granted Sign-in, or the reason none was granted."""
        if not self._enabled:
            return [self._unused(provider, "not_used") for provider in PROVIDER_IDS]
        if self.in_process:
            return attachment_records(self.leases) if self.leases is not None else []
        return [dict(row) for row in self._remote_report]

    def attach(self, sandbox: Any) -> None:
        """The created sandbox exists: stage credentials inside it, record binding, release the startup gate."""
        self.sandbox = sandbox
        self.sandbox_id = str(sandbox.object_id)
        if self.in_process:
            self._attach_here(sandbox)
        else:
            self._attach_remotely()
        self.committed = True

    def rollback(self) -> None:
        """Settle a launch whose block raised: release unbound leases, remove the sandbox, hold on doubt."""
        if not self._enabled or self._rolled_back:
            return
        self._rolled_back = True
        if not self.in_process:
            self._rollback_remote()
            return
        if self.leases is None:
            return
        if self.sandbox is None:
            try:
                release_all(self.leases.all_leases())
            except Exception as exc:  # noqa: BLE001 - the original launch failure is the caller's error
                self.log(f"Could not release the launch Sign-ins ({type(exc).__name__})")
            return
        try:
            settle_sandbox(self.sandbox, self.accounts, attempted=self.staged, log=self.log)
        except Exception as exc:  # noqa: BLE001 - an unconfirmed stop holds the leases for recovery
            self.log(f"A Sign-in lease stays reserved after launch cleanup ({type(exc).__name__})")

    # In-process ---------------------------------------------------------------------------------

    def _acquire_here(self, selections: Mapping[str, Selection]) -> None:
        self.leases = acquire_providers(
            None, label=self.sandbox_name, selections=selections, ttl_seconds=LEASE_SECONDS,
            providers=PROVIDER_IDS, signs=self._signs, external_ref=self.sandbox_name,
        )
        self.accounts = indexed(self.leases)
        plan = build_plan(self.leases, stage_token=secrets.token_hex(16))
        self.plan = plan
        self.secrets = list(plan.secrets)
        self._stage_token = plan.env.get("FACTORY_PROVIDER_STAGE_TOKEN")

    def _attach_here(self, sandbox: Any) -> None:
        if self.leases is None:
            return
        if getattr(self.request, "from_snapshot", None) and self._stage_token:
            wait_for_snapshot_scrub(sandbox, self._stage_token)
        staged = stage_credentials(sandbox, self.accounts)
        if self.sandbox_id:
            for lease in self.leases.all_leases():
                lease.bind(self.sandbox_id)
        if staged:
            touch_ready(sandbox, self._stage_token)
        self.staged = staged > 0

    # CLI transport ------------------------------------------------------------------------------

    def _acquire_remotely(self, selections: Mapping[str, Selection]) -> None:
        self._remote = FactoryBackendTransport(self.config)
        reply = self._remote.launch({
            "modal_profile": getattr(self.request, "profile", None),
            "sandbox_name": self.sandbox_name,
            "app_name": self.app_name,
            "sign_ins": _wire(selections),
        })
        self._remote_env = {str(key): str(value) for key, value in (reply.get("env") or {}).items()}
        self._stage_token = self._remote_env.get("FACTORY_PROVIDER_STAGE_TOKEN")
        by_provider: dict[str, list[dict[str, Any]]] = {}
        for entry in reply.get("providers", []):
            provider = str(entry.get("provider") or "")
            if provider not in PROVIDER_IDS:
                continue
            token = entry.get("lease_token")
            if token:
                self._tokens.append(str(token))
            row = {
                "provider": provider, "sign_in_id": entry.get("sign_in_id"), "name": entry.get("name"),
                "reason": entry.get("reason"), "account_id": entry.get("account_id"),
                "account_name": entry.get("account_name"), "primary": bool(entry.get("primary")),
                "instance_id": entry.get("instance_id"),
            }
            by_provider.setdefault(provider, []).append(row)
        rows: list[dict[str, Any]] = []
        for provider in PROVIDER_IDS:
            entries = by_provider.get(provider)
            if entries:
                rows.extend(entries)
            elif selections.get(provider) is NONE:
                rows.append(self._unused(provider, "not_selected"))
            elif provider in SHARED:
                rows.append(self._unused(provider, REMOTE_SHARED_REASON))
            else:
                rows.append(self._unused(provider, "none_configured"))
        self._remote_report = rows

    def _attach_remotely(self) -> None:
        if not self._tokens:
            return
        if self._remote is None:
            raise RuntimeError("Sign-in coordination is not available")
        body = {
            "sandbox_name": self.sandbox_name,
            "sandbox_id": self.sandbox_id,
            "stage_token": self._stage_token,
            "modal_profile": getattr(self.request, "profile", None),
            "from_snapshot": bool(getattr(self.request, "from_snapshot", None)),
            "provider_leases": self.report(),
        }
        for token in self._tokens:
            if not self._remote.bind(token, body).get("bound"):
                raise RuntimeError("The Factory Backend did not confirm Sign-in staging")
        self.staged = bool(self._tokens)

    def _rollback_remote(self) -> None:
        if not self._tokens or self._remote is None:
            return
        body = {
            "sandbox_name": self.sandbox_name,
            "sandbox_id": self.sandbox_id,
            "modal_profile": getattr(self.request, "profile", None),
        }
        for token in self._tokens:
            try:
                self._remote.release(token, body)
            except Exception as exc:  # noqa: BLE001 - the original launch failure is the caller's error
                self.log(f"A Sign-in lease could not be settled after the failed launch ({type(exc).__name__})")
                return

    # Outcomes -----------------------------------------------------------------------------------

    def _log_outcomes(self) -> None:
        names = titles()
        rows = self.report()
        for provider in PROVIDER_IDS:
            entries = [row for row in rows if row["provider"] == provider]
            if not entries:
                continue
            granted = [row for row in entries if row.get("sign_in_id")]
            if not granted:
                self.log(f"{names[provider]} Sign-in: none ({entries[0].get('reason') or 'none_configured'})")
                continue
            for row in granted:
                if len(granted) == 1:
                    self.log(f"{names[provider]} Sign-in: {row['name']}")
                else:
                    self.log(f"{names[provider]} Sign-in: {row['account_name']} · {row['name']}")

    @staticmethod
    def _unused(provider: str, reason: str | None) -> dict[str, Any]:
        return {"provider": provider, "sign_in_id": None, "name": None, "reason": reason, "account_id": None,
                "account_name": None, "primary": False, "instance_id": None}


def _wire(selections: Mapping[str, Selection]) -> dict[str, str | list[str]]:
    """The selections as JSON: ``automatic``, ``none``, a Sign-in id, or the account ids in launch order."""
    wire: dict[str, str | list[str]] = {}
    for provider, choice in selections.items():
        if choice is None:
            wire[provider] = "automatic"
        elif choice is NONE:
            wire[provider] = "none"
        elif isinstance(choice, tuple):
            wire[provider] = list(choice)
        else:
            wire[provider] = choice
    return wire
