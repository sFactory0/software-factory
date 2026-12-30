"""Stage, save back, and settle Modal Sign-ins inside the sandbox (ADR 0214).

Exclusive Codex and Claude Sign-ins are written directly into the sandbox at their
primary or numbered account homes and read back before a controlled termination.
No Modal working Volume is created or mounted. Shared Sign-ins reach the sandbox
only as a launch-time Modal Secret and are never written back.
"""

from __future__ import annotations

import base64
import json
import posixpath
import secrets
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import modal

from sandbox import _launcher_secrets
from sandbox.config import TIMEOUT_SECS
from sandbox.profiles import get_client_for_profile
from sandbox.providers import sign_in_blob_names, titles
from sandbox.sign_in_consumers import AccountLease, live_leases, settle_removed
from sandbox.sign_ins import (
    Lease,
    ProviderLeases,
    Selection,
    SignIns,
    account_home,
    acquire_for_launch,
    instance_ids,
    sign_ins,
)

from sandbox import claude_profiles, codex_profiles

HOME = "/root"
T3_BASE = "/root/.t3"
CODEX_HOME = codex_profiles.HOME
CLAUDE_HOME = claude_profiles.HOME
OPENCODE_ENV = "/root/.config/opencode/opencode.env"
READY_MARKER = "/root/.factory-providers-ready"
SNAPSHOT_SCRUB_MARKER = "/root/.factory-snapshot-scrubbed"
PROVIDER_IDS = ("codex", "claude", "antigravity", "opencode")
EXCLUSIVE = ("codex", "claude")
SHARED = ("antigravity", "opencode")
CONSUMER_KIND = "modal_sandbox"
# A sandbox ends at its timeout, so its lease outlives it and expiry holds rather than reuses.
LEASE_SECONDS = TIMEOUT_SECS + 1800
_CREDENTIAL_HOMES = {"codex": CODEX_HOME, "claude": CLAUDE_HOME}

__all__ = [
    "CLAUDE_HOME",
    "CODEX_HOME",
    "CONSUMER_KIND",
    "EXCLUSIVE",
    "HOME",
    "LEASE_SECONDS",
    "OPENCODE_ENV",
    "PROVIDER_IDS",
    "ProviderPlan",
    "READY_MARKER",
    "SHARED",
    "SNAPSHOT_SCRUB_MARKER",
    "T3_BASE",
    "acquire",
    "attachment_records",
    "build_plan",
    "confirm_removed",
    "credential_path",
    "indexed",
    "live_leases_for_sandbox",
    "plan_env",
    "provider_shared_secret",
    "read_blob",
    "reattach",
    "settle_modal_termination",
    "settle_sandbox",
    "signs_for",
    "stage_credentials",
    "stage_signins",
    "terminate_and_confirm",
    "touch_ready",
    "wait_for_snapshot_scrub",
    "write_file",
]


@dataclass
class ProviderPlan:
    """One launch's Provider attachments and the secret-free plan the Modal startup applies."""

    env: dict[str, str]
    attachments: dict[str, str]
    plan: dict[str, Any]
    accounts: list[AccountLease] = field(default_factory=list)
    secrets: list[Any] = field(default_factory=list)

    @property
    def staged(self) -> list[AccountLease]:
        """The exclusive Sign-ins, each with its account index, whose files are staged inside the sandbox."""
        return [(index, lease) for index, lease in self.accounts if lease.sharing == "exclusive"]

    @property
    def waits_for_staging(self) -> bool:
        return bool(self.staged) or bool(self.plan.get("files"))

    def access(self) -> dict[str, str]:
        return dict(self.attachments)


def signs_for(store=None) -> SignIns:
    """The Sign-in service over a store's database, or the process service when there is no store."""
    database = getattr(store, "database", None)
    return SignIns(database) if database is not None else sign_ins()


def _providers_plan(leases: ProviderLeases) -> dict[str, Any]:
    primary = {provider: leases.primary(provider) is not None for provider in EXCLUSIVE}
    codex: dict[str, Any] = {
        "driver": "codex", "enabled": True, "setup": "existing" if primary["codex"] else "managed",
    }
    claude: dict[str, Any] = {
        "driver": "claudeAgent", "enabled": True, "setup": "existing" if primary["claude"] else "managed",
    }
    if primary["codex"]:
        codex["home"] = CODEX_HOME
    if primary["claude"]:
        claude["home"] = CLAUDE_HOME
    return {
        "home": HOME,
        "t3_base": T3_BASE,
        "opencode_env": OPENCODE_ENV,
        "t3_defaults_path": "/run/factory/t3-defaults.json",
        "providers": {
            "antigravity": {"driver": "antigravity"},
            "opencode": {
                "driver": "opencode",
                "binary": f"{HOME}/.opencode/bin/opencode",
                "enabled": leases.primary("opencode") is not None,
            },
            "claude": claude,
            "codex": codex,
        },
    }


def indexed(leases: ProviderLeases) -> list[AccountLease]:
    """Every lease a launch holds with its account index, primary first within each Provider."""
    counts: dict[str, int] = {}
    pairs: list[AccountLease] = []
    for lease in leases.all_leases():
        index = counts.get(lease.provider, 0)
        counts[lease.provider] = index + 1
        pairs.append((index, lease))
    return pairs


def attachment_records(leases: ProviderLeases) -> list[dict[str, Any]]:
    """Secret-free rows in launch order: one per selected account (primary first), or the reason none was leased."""
    records: list[dict[str, Any]] = []
    for provider in leases.order:
        held = leases.leases.get(provider) or []
        if not held:
            records.append(_unused_row(provider, leases.reasons.get(provider, "none_configured")))
            continue
        ids = instance_ids(provider, [lease.account_name for lease in held])
        for index, lease in enumerate(held):
            records.append({
                "provider": provider, "sign_in_id": lease.sign_in_id, "name": lease.sign_in_name, "reason": None,
                "account_id": lease.account_id, "account_name": lease.account_name,
                "primary": index == 0, "instance_id": ids[index],
            })
    return records


def _unused_row(provider: str, reason: str | None) -> dict[str, Any]:
    return {"provider": provider, "sign_in_id": None, "name": None, "reason": reason, "account_id": None,
            "account_name": None, "primary": False, "instance_id": None}


def provider_shared_secret(leases: ProviderLeases) -> list[Any]:
    """One Modal Secret built from every leased shared account, primary first; none for exclusive launches."""
    if not any(lease.sharing == "shared" for lease in leases.all_leases()):
        return []
    values = _launcher_secrets.provider_env_from_leases(leases)
    return [modal.Secret.from_dict(values)] if values else []


def _extra_accounts(leases: ProviderLeases) -> dict[str, list[dict[str, str]]]:
    extra: dict[str, list[dict[str, str]]] = {}
    for provider in PROVIDER_IDS:
        held = leases.leases.get(provider) or []
        if len(held) < 2:
            continue
        ids = instance_ids(provider, [lease.account_name for lease in held])
        entries: list[dict[str, str]] = []
        for index in range(1, len(held)):
            entry: dict[str, str] = {"instance_id": ids[index], "display_name": held[index].account_name or ""}
            if provider in _CREDENTIAL_HOMES:
                entry["home"] = account_home(_CREDENTIAL_HOMES[provider], index)
            entries.append(entry)
        extra[provider] = entries
    return extra


def plan_env(leases: ProviderLeases, plan: ProviderPlan, *, stage_token: str | None = None) -> dict[str, str]:
    """The secret-free launch environment entries the Modal sandbox needs for its Provider Plan."""
    env = {
        "FACTORY_PROVIDER_PLAN_B64": base64.b64encode(
            json.dumps(plan.plan, separators=(",", ":")).encode("utf-8")
        ).decode("ascii"),
    }
    if leases.primary("codex") is not None:
        env["CODEX_HOME"] = CODEX_HOME
    if leases.primary("claude") is not None:
        env["CLAUDE_CONFIG_DIR"] = CLAUDE_HOME
    if plan.waits_for_staging:
        env["FACTORY_PROVIDER_STAGE"] = "1"
        if stage_token:
            env["FACTORY_PROVIDER_STAGE_TOKEN"] = stage_token
    return env


def build_plan(leases: ProviderLeases, *, stage_token: str | None = None) -> ProviderPlan:
    """Build the secret-free Provider Plan and its launch environment for one Modal launch."""
    accounts = indexed(leases)
    plan: dict[str, Any] = _providers_plan(leases)
    extra = _extra_accounts(leases)
    if extra:
        plan["accounts"] = extra
    attachments = {
        "antigravity": "host-accounts" if leases.primary("antigravity") is not None else "manual",
        "opencode": "host-key" if leases.primary("opencode") is not None else "manual",
        "codex": "host-sign-in" if leases.primary("codex") is not None else "manual",
        "claude": "host-sign-in" if leases.primary("claude") is not None else "manual",
    }
    result = ProviderPlan(env={}, attachments=attachments, plan=plan, accounts=accounts)
    result.env = plan_env(leases, result, stage_token=stage_token)
    result.secrets = provider_shared_secret(leases)
    return result


def acquire(
    store,
    *,
    label: str,
    selections: Mapping[str, Selection],
    ttl_seconds: float = LEASE_SECONDS,
    providers: Sequence[str] = PROVIDER_IDS,
    signs: SignIns | None = None,
    external_ref: str | None = None,
) -> ProviderLeases:
    """Lease each Provider's selection: automatic, one Sign-in, or Selected Accounts."""
    return acquire_for_launch(
        providers,
        consumer_kind=CONSUMER_KIND,
        consumer_label=label,
        selections=selections,
        ttl_seconds=ttl_seconds,
        signs=signs if signs is not None else signs_for(store),
        external_ref=external_ref,
    )


def credential_path(provider: str, filename: str, index: int = 0) -> str:
    """Where a Provider's credential file lives inside a Modal sandbox for the account at ``index``."""
    home = _CREDENTIAL_HOMES.get(provider)
    if home is None:
        raise ValueError(f"Provider {provider!r} has no credential home")
    return posixpath.join(account_home(home, index), filename)


# The in-sandbox filesystem helper. It runs the same way on a real Modal sandbox and a test double,
# reading and writing bytes as base64 on stdin/stdout so credentials never appear in argv.
FILE_SCRIPT = r"""
import base64
import os
import sys

action = sys.argv[1]
path = sys.argv[2]
if action == 'write':
    mode = int(sys.argv[3])
    data = base64.b64decode(sys.stdin.read().strip())
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, mode=0o700, exist_ok=True)
    temporary = path + '.factory-tmp'
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    os.write(descriptor, data)
    os.close(descriptor)
    os.chmod(temporary, mode)
    os.replace(temporary, path)
elif action == 'read':
    with open(path, 'rb') as handle:
        sys.stdout.write(base64.b64encode(handle.read()).decode('ascii'))
else:
    raise SystemExit(2)
""".strip()


def _exec_file(sandbox: Any, action: str, path: str, *args: str) -> Any:
    if _exec_accepts_timeout(sandbox.exec):
        return sandbox.exec("python3", "-c", FILE_SCRIPT, action, path, *args, timeout=30)
    return sandbox.exec("python3", "-c", FILE_SCRIPT, action, path, *args)


def _exec_accepts_timeout(exec_fn: Any) -> bool:
    import inspect

    try:
        params = inspect.signature(exec_fn).parameters
    except (TypeError, ValueError):
        return False
    return "timeout" in params or any(param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values())


def write_file(sandbox: Any, path: str, content: bytes, mode: int = 0o600) -> None:
    """Write one file in the sandbox atomically with its mode, through stdin only."""
    process = _exec_file(sandbox, "write", path, str(mode))
    process.stdin.write(base64.b64encode(content).decode("ascii"))
    process.stdin.write_eof()
    process.stdin.drain()
    if process.wait() != 0:
        detail = (process.stderr.read() or "").strip()[-400:]
        raise RuntimeError(f"Could not write {path} in the sandbox: {detail}")


def touch_ready(sandbox: Any, token: str | None = None) -> None:
    """Create the startup gate marker, writing the launch's staging token so stale markers never pass."""
    write_file(sandbox, READY_MARKER, (token or "").encode("utf-8"), 0o600)


def wait_for_snapshot_scrub(sandbox: Any, token: str | None, *, timeout: float = 600.0) -> None:
    """Wait for a restored snapshot's startup to scrub copied credentials before staging new files.

    The startup writes the per-launch token into the scrub marker only after the scrub, so staging never
    races with it and an inherited marker cannot pass."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            code = sandbox.poll()
        except modal.exception.NotFoundError as exc:
            raise RuntimeError("The Modal sandbox stopped before snapshot credential scrubbing completed") from exc
        if code is not None:
            raise RuntimeError("The Modal sandbox stopped before snapshot credential scrubbing completed")
        try:
            process = _exec_file(sandbox, "read", SNAPSHOT_SCRUB_MARKER)
            output = process.stdout.read() or ""
            status = process.wait()
            if status == 0 and base64.b64decode(output.strip(), validate=True).decode("utf-8").strip() == (token or ""):
                return
        except Exception:  # noqa: BLE001 - the startup prelude is still running or the marker is not written yet
            pass
        if time.monotonic() >= deadline:
            raise RuntimeError("Snapshot credential scrubbing did not complete before staging")
        time.sleep(0.1)


def stage_credentials(sandbox: Any, accounts: Iterable[AccountLease]) -> int:
    """Write each leased exclusive Sign-in into its own home (0600). Returns how many were staged."""
    staged = [(index, lease) for index, lease in accounts if lease.sharing == "exclusive"]
    for index, lease in staged:
        names = sign_in_blob_names(lease.provider)
        if set(lease.files) != set(names):
            raise RuntimeError(f"The {titles()[lease.provider]} Sign-in is incomplete and cannot be staged")
        for filename in names:
            content = bytes(lease.files[filename])
            if not content:
                raise RuntimeError(f"The {titles()[lease.provider]} Sign-in is incomplete and cannot be staged")
            write_file(sandbox, credential_path(lease.provider, filename, index), content, 0o600)
    return len(staged)


def stage_signins(sandbox: Any, accounts: Iterable[AccountLease], *, stage_token: str | None = None) -> int:
    """Write each leased exclusive Sign-in into its own home (0600), then release the startup gate."""
    staged = stage_credentials(sandbox, accounts)
    if staged:
        touch_ready(sandbox, stage_token)
    return staged


def read_blob(sandbox: Any) -> Callable[[str, str, int], bytes]:
    """Read one account's credential file back out of the running Modal sandbox."""

    def read(provider: str, filename: str, index: int) -> bytes:
        path = credential_path(provider, filename, index)
        process = _exec_file(sandbox, "read", path)
        output = process.stdout.read() or ""
        code = process.wait()
        if code != 0:
            raise RuntimeError(f"Could not read {path} from the sandbox ({code})")
        return base64.b64decode(output.strip(), validate=True)

    return read


def terminate_and_confirm(sandbox: Any) -> None:
    """Terminate the sandbox and require Modal to confirm it stopped (poll/NotFoundError rule)."""
    try:
        sandbox.terminate(wait=True)
    except modal.exception.NotFoundError:
        return
    try:
        code = sandbox.poll()
    except modal.exception.NotFoundError:
        return
    except Exception as exc:
        raise RuntimeError("Modal could not confirm the sandbox stopped") from exc
    if code is None:
        raise RuntimeError("Modal did not confirm the sandbox stopped")


confirm_removed = terminate_and_confirm


def settle_sandbox(
    sandbox: Any,
    accounts: Iterable[AccountLease],
    *,
    attempted: bool,
    log: Callable[[str], None] | None = None,
) -> dict[str, list[str]]:
    """Save each exclusive Sign-in back, terminate the sandbox with confirmation, then release or hold."""
    return settle_removed(
        accounts,
        read_blob=read_blob(sandbox),
        remove=lambda: terminate_and_confirm(sandbox),
        attempted=attempted,
        log=log,
    )


def live_leases_for_sandbox(signs: SignIns, sandbox_id: str) -> list[tuple[str, Lease]]:
    """The live Modal leases bound to a sandbox id."""
    return live_leases(signs, consumer_kind=CONSUMER_KIND, external_ref=sandbox_id)


def settle_modal_termination(
    sandbox: Any,
    sandbox_id: str,
    *,
    store: Any = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, list[str]]:
    """Save a Modal sandbox's exclusive Sign-ins back, terminate it with confirmation, then release or hold."""
    if store is None:
        from sandbox.apps._store import get_default_store

        store = get_default_store()
    features = None
    try:
        features = store.get_sandbox_features(sandbox_id)
    except Exception:  # noqa: BLE001 - fall back to the live lease order
        features = None
    accounts = reattach(
        signs_for(store), sandbox_id,
        getattr(features, "provider_leases", None) if features is not None else None,
    )
    return settle_sandbox(sandbox, accounts, attempted=True, log=log)


def reattach(
    signs: SignIns,
    sandbox_id: str,
    provider_leases: Sequence[Mapping[str, Any]] | None = None,
) -> list[AccountLease]:
    """The live leases a Modal sandbox holds, each with its account index, for save-back and release.

    A Sign-in's index comes from the sandbox's recorded provider lease rows when present; otherwise
    live leases are numbered in creation order (the launch's account order).
    """
    indexes: dict[str, int] = {}
    counts: dict[str, int] = {}
    for entry in provider_leases or []:
        if not isinstance(entry, Mapping) or not entry.get("sign_in_id"):
            continue
        provider = str(entry.get("provider") or "")
        indexes.setdefault(str(entry["sign_in_id"]), counts.get(provider, 0))
        counts[provider] = counts.get(provider, 0) + 1
    rows = live_leases_for_sandbox(signs, sandbox_id)
    if indexes:
        return [(indexes[lease.sign_in_id], lease) for _, lease in rows if lease.sign_in_id in indexes]
    fallback: dict[str, int] = {}
    result: list[AccountLease] = []
    for _, lease in rows:
        index = fallback.get(lease.provider, 0)
        fallback[lease.provider] = index + 1
        result.append((index, lease))
    return result
