"""Provider attachments for an OpenShell launch (ADR 0206).

The Factory Host owns the credentials; the Trusted Device only carries them into the
sandbox. Codex and Claude use leased Factory Host Sign-ins, while Antigravity, OpenCode,
Exa, and Context7 arrive in the launch environment. The plan handed to the sandbox is
secret-free and is applied by ``shared/provider_setup.py`` before T3 Code starts.
"""

from __future__ import annotations

import base64
import json
import posixpath
import shlex
from dataclasses import dataclass, field
from typing import Any, Callable

from sandbox.host_signins import HostSignInStore, HostSignIns
from sandbox.providers import get as get_provider, host_signin_files
from sandbox.trusted_devices import _transport
from sandbox.trusted_devices._models import DeviceRecord

HOME = "/sandbox"
T3_BASE = f"{HOME}/.t3"
CODEX_HOME = f"{HOME}/.codex-profile"
CLAUDE_HOME = f"{HOME}/.claude-profile"
READY_MARKER = f"{HOME}/.factory-providers-ready"
OPENCODE_ENV = f"{HOME}/.config/opencode/opencode.env"
PROVIDER_IDS = ("antigravity", "opencode", "claude", "codex")


@dataclass
class ProviderPlan:
    """One launch's Provider attachments and the secret-free plan the sandbox applies."""

    env: dict[str, str]
    attachments: dict[str, str]
    plan: dict[str, Any]
    leases: list[Any] = field(default_factory=list)

    @property
    def waits_for_staging(self) -> bool:
        return bool(self.leases) or bool(self.plan.get("files"))

    def access(self) -> dict[str, str]:
        """The Workstation Context view: attachment kind per Provider, never a credential."""
        return dict(self.attachments)


def _database(store):
    return getattr(store, "database", None)


def host_signin_service(store) -> HostSignIns | None:
    database = _database(store)
    if database is None:
        return None
    return HostSignIns(HostSignInStore(database))


def claim_host_signins(
    store,
    owner: str,
    ttl_seconds: int,
    *,
    log: Callable[[str], None] | None = None,
) -> list[Any]:
    """Lease the first ready Codex and Claude Factory Host Sign-in, or leave that Provider manual."""
    service = host_signin_service(store)
    if service is None:
        return []
    leases: list[Any] = []
    for provider in ("codex", "claude"):
        try:
            rows = [
                row for row in service.list()
                if row.get("provider") == provider and row.get("ready") and not row.get("busy")
            ]
        except Exception as exc:  # noqa: BLE001 - a broken store must not stop the launch
            if log:
                log(f"factory: {provider} Sign-in availability could not be read: {exc}")
            continue
        if not rows:
            continue
        try:
            leases.append(service.claim(rows[0]["id"], owner, ttl_seconds))
            if log:
                log(f"factory: {provider} attached to Factory Host Sign-in {rows[0].get('name') or rows[0]['id']}")
        except Exception as exc:  # noqa: BLE001 - fall back to manual sign-in
            if log:
                log(f"factory: {provider} Sign-in could not be reserved; manual sign-in is available ({exc})")
    return leases


def release_host_signins(leases: list[Any]) -> None:
    for lease in leases:
        try:
            lease.release()
        except Exception:  # noqa: BLE001, S110 - cleanup must not hide the launch error
            pass


def _antigravity_count(provider_env: dict[str, str]) -> int:
    try:
        accounts = json.loads(provider_env.get("ANTIGRAVITY_TOKENS", "[]"))
    except ValueError:
        return 0
    return len(accounts) if isinstance(accounts, list) else 0


def attachments_for(provider_env: dict[str, str], leases: list[Any]) -> dict[str, str]:
    """The attachment kind per Provider, for the Workstation Context and the response."""
    leased = {lease.provider for lease in leases}
    return {
        "antigravity": "host-accounts" if _antigravity_count(provider_env) else "manual",
        "opencode": "host-key" if provider_env.get("OPENCODE_GO_API_KEY") else "manual",
        "codex": "host-sign-in" if "codex" in leased else "manual",
        "claude": "host-sign-in" if "claude" in leased else "manual",
    }


def attachment_records(leases: list[Any]) -> list[dict[str, str]]:
    """The durable, secret-free lease identity termination needs to reattach."""
    return [
        {
            "provider": lease.provider,
            "sign_in_id": lease.sign_in_id,
            **({"name": lease.sign_in_name} if getattr(lease, "sign_in_name", None) else {}),
        }
        for lease in leases
    ]


def preview(store, provider_env: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Read the next attachment without reserving anything, for the Fresh Launch dialog."""
    service = host_signin_service(store)
    rows = []
    if service is not None:
        try:
            rows = service.list()
        except Exception:  # noqa: BLE001 - a preview failure must not block the form
            rows = []
    result: dict[str, dict[str, Any]] = {}
    for provider in PROVIDER_IDS:
        if provider == "antigravity":
            count = _antigravity_count(provider_env)
            result[provider] = {"attachment": "host-accounts" if count else "manual", "accounts": count}
        elif provider == "opencode":
            result[provider] = {
                "attachment": "host-key" if provider_env.get("OPENCODE_GO_API_KEY") else "manual"
            }
        else:
            ready = next(
                (row for row in rows if row.get("provider") == provider and row.get("ready") and not row.get("busy")),
                None,
            )
            result[provider] = {
                "attachment": "host-sign-in" if ready else "manual",
                **({"name": ready.get("name")} if ready else {}),
            }
    return result


def _provider_home(provider: str) -> str:
    row = get_provider(provider)
    if row.pool is None:
        raise ValueError(f"Provider {provider!r} has no credential home")
    return HOME + row.pool.home.removeprefix("/root")


def _credential_path(provider: str, filename: str) -> str:
    return posixpath.join(_provider_home(provider), filename)


def _opencode_files(workstation) -> tuple[dict[str, str], dict[str, Any]]:
    """Compile the OpenCode settings and T3 defaults the sandbox needs, with OpenShell paths."""
    try:
        from sandbox.agent_config._compiler import compile_files, resolve_effective_spec

        spec, _ = resolve_effective_spec()
        compiled = compile_files(spec, workstation=workstation)
    except Exception:  # noqa: BLE001 - provider access must not depend on the orchestration spec
        return {}, {}
    files: dict[str, str] = {}
    opencode = compiled.get("/root/.config/opencode/opencode.json")
    if isinstance(opencode, str) and opencode:
        opencode = opencode.replace("/etc/factory/workstation.md", f"{HOME}/.config/software-factory/workstation.md")
        files[".config/opencode/opencode.json"] = base64.b64encode(opencode.encode("utf-8")).decode("ascii")
    defaults: dict[str, Any] = {}
    try:
        raw = json.loads(compiled.get("/run/factory/t3-defaults.json") or "{}")
        if isinstance(raw, dict):
            defaults = raw
    except ValueError:
        defaults = {}
    return files, defaults


def build_plan(
    *,
    store,
    owner: str,
    ttl_seconds: int,
    provider_env: dict[str, str],
    workstation,
    leases: list[Any] | None = None,
    log: Callable[[str], None] | None = None,
) -> ProviderPlan:
    """Build the attachments, the launch environment, and the secret-free Provider Plan."""
    claimed = claim_host_signins(store, owner, ttl_seconds, log=log) if leases is None else list(leases)
    by_provider = {lease.provider: lease for lease in claimed}
    attachments = attachments_for(provider_env, claimed)
    files, defaults = _opencode_files(workstation)
    plan: dict[str, Any] = {
        "home": HOME,
        "t3_base": T3_BASE,
        "opencode_env": OPENCODE_ENV,
        "providers": {
            "antigravity": {"driver": "antigravity"},
            "opencode": {
                "driver": "opencode",
                "binary": f"{HOME}/.opencode/bin/opencode",
                "enabled": bool(provider_env.get("OPENCODE_GO_API_KEY")),
            },
            "claude": {
                "driver": "claudeAgent",
                "home": CLAUDE_HOME,
                "enabled": True,
                "setup": "existing" if "claude" in by_provider else "managed",
            },
            "codex": {
                "driver": "codex",
                "home": CODEX_HOME,
                "enabled": True,
                "setup": "existing" if "codex" in by_provider else "managed",
            },
        },
        "files": files,
        "t3_defaults": defaults,
    }
    env = dict(provider_env)
    # The env plan carries only the small provider declaration; larger agent files are
    # staged through stdin with the credential files.
    env_plan = {key: value for key, value in plan.items() if key not in {"files"}}
    env.update({
        "FACTORY_PROVIDER_PLAN_B64": base64.b64encode(
            json.dumps(env_plan, separators=(",", ":")).encode("utf-8")
        ).decode("ascii"),
        "OPENCODE_ENV_PATH": OPENCODE_ENV,
        "CODEX_HOME": CODEX_HOME,
        "CLAUDE_CONFIG_DIR": CLAUDE_HOME,
        "CODEX_RUNTIME_INSTALLED": "1",
        "CLAUDE_RUNTIME_INSTALLED": "1",
    })
    if plan.get("files") or claimed:
        env["FACTORY_PROVIDER_STAGE"] = "1"
    return ProviderPlan(env=env, attachments=attachments, plan=plan, leases=claimed)


def _exec(device: DeviceRecord, name: str, script: str, *, client=None, stdin: str | None = None, timeout: int = 120) -> str:
    command = (
        f"openshell sandbox exec -n {shlex.quote(name)} --no-login-shell -- "
        f"bash -c {shlex.quote(script)}"
    )
    result = _transport.run(device, command, client=client, timeout=timeout, stdin=stdin)
    return str(result.get("output") or "")


def stage_signins(device: DeviceRecord, name: str, plan: ProviderPlan, *, client=None) -> None:
    """Write each leased credential into the sandbox, then release the startup to begin T3."""
    for lease in plan.leases:
        expected = host_signin_files().get(lease.provider, set())
        for filename, content in lease.files.items():
            if filename not in expected:
                raise ValueError(f"Unexpected {lease.provider} credential file")
            path = _credential_path(lease.provider, filename)
            script = (
                f"umask 077; mkdir -p {shlex.quote(posixpath.dirname(path))}; "
                f"base64 -d > {shlex.quote(path)}; chmod 600 {shlex.quote(path)}"
            )
            _exec(device, name, script, client=client, stdin=base64.b64encode(content).decode("ascii"))
    for relative, content in (plan.plan.get("files") or {}).items():
        clean = posixpath.normpath(str(relative))
        if clean.startswith("/") or clean == ".." or clean.startswith("../"):
            raise ValueError("Provider Plan file must stay under the sandbox home")
        path = posixpath.join(HOME, clean)
        script = (
            f"umask 077; mkdir -p {shlex.quote(posixpath.dirname(path))}; "
            f"base64 -d > {shlex.quote(path)}; chmod 644 {shlex.quote(path)}"
        )
        _exec(device, name, script, client=client, stdin=str(content))
    if plan.waits_for_staging:
        _exec(device, name, f"touch {shlex.quote(READY_MARKER)}", client=client)


def save_signins(
    device: DeviceRecord,
    name: str,
    leases: list[Any],
    *,
    client=None,
    release: bool = True,
    log: Callable[[str], None] | None = None,
) -> dict[str, list[str]]:
    """Read rotated credentials back into their leases; an unreadable lease stays reserved.

    With ``release=False`` the caller keeps the lease until it has confirmed the sandbox is
    gone; otherwise a new launch could claim the Sign-in while this sandbox still runs.
    """
    saved: list[str] = []
    held: list[str] = []
    for lease in leases:
        files: dict[str, bytes] = {}
        try:
            for filename in sorted(host_signin_files().get(lease.provider, set())):
                path = _credential_path(lease.provider, filename)
                output = _exec(
                    device,
                    name,
                    f"base64 -w0 {shlex.quote(path)}",
                    client=client,
                ).strip()
                files[filename] = base64.b64decode(output, validate=True)
            lease.save(files)
            if release:
                lease.release()
            saved.append(lease.provider)
        except Exception as exc:  # noqa: BLE001 - keep the reservation rather than reuse a stale credential
            try:
                lease.hold()
            except Exception:  # noqa: BLE001, S110
                pass
            held.append(lease.provider)
            if log:
                log(f"factory: {lease.provider} credential changes could not be saved; the Sign-in stays reserved ({exc})")
    return {"saved": saved, "held": held}


def release_saved(leases: list[Any], saved: list[str], held: list[str]) -> None:
    """Release the leases whose credentials were saved and whose sandbox is confirmed gone."""
    held_set, saved_set = set(held), set(saved)
    for lease in leases:
        if lease.provider in saved_set and lease.provider not in held_set:
            try:
                lease.release()
            except Exception:  # noqa: BLE001, S110
                pass


def hold_all(leases: list[Any]) -> None:
    for lease in leases:
        try:
            lease.hold()
        except Exception:  # noqa: BLE001, S110
            pass
