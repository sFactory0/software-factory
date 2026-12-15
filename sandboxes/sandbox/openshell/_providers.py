"""Provider Sign-ins for an OpenShell launch (ADR 0206, unified Sign-ins).

The Factory Host owns the Sign-ins; the Trusted Device only carries them into the sandbox. Codex and Claude are
exclusive: each leases one Sign-in, written into the sandbox over stdin and saved back before the sandbox is
removed. Antigravity and OpenCode are shared: their Sign-ins reach the sandbox only through the launch
environment and are never written back. The plan handed to the sandbox is secret-free and is applied by
``shared/provider_setup.py`` before T3 Code starts.
"""

from __future__ import annotations

import base64
import json
import posixpath
import shlex
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Callable

from sandbox import _launcher_secrets
from sandbox.providers import sign_in_blob_names
from sandbox.sign_in_consumers import live_leases
from sandbox.sign_ins import Lease, ProviderLeases, SignIns, acquire_for_launch, sign_ins
from sandbox.trusted_devices import _transport
from sandbox.trusted_devices._models import DeviceRecord

HOME = "/sandbox"
T3_BASE = f"{HOME}/.t3"
CODEX_HOME = f"{HOME}/.codex-profile"
CLAUDE_HOME = f"{HOME}/.claude-profile"
READY_MARKER = f"{HOME}/.factory-providers-ready"
OPENCODE_ENV = f"{HOME}/.config/opencode/opencode.env"
PROVIDER_IDS = ("antigravity", "opencode", "claude", "codex")
# Launch environment keys that only a shared Sign-in may supply; any other source is dropped.
SHARED_ENV_KEYS = ("ANTIGRAVITY_TOKENS", "OPENCODE_GO_API_KEY")
_CREDENTIAL_HOMES = {"codex": CODEX_HOME, "claude": CLAUDE_HOME}


@dataclass
class ProviderPlan:
    """One launch's Provider attachments and the secret-free plan the sandbox applies."""

    env: dict[str, str]
    attachments: dict[str, str]
    plan: dict[str, Any]
    leases: list[Lease] = field(default_factory=list)

    @property
    def staged(self) -> list[Lease]:
        """The exclusive Sign-ins whose files are written into the sandbox."""
        return [lease for lease in self.leases if lease.sharing == "exclusive"]

    @property
    def waits_for_staging(self) -> bool:
        return bool(self.staged) or bool(self.plan.get("files"))

    def access(self) -> dict[str, str]:
        """The Workstation Context view: attachment kind per Provider, never a credential."""
        return dict(self.attachments)


def signs_for(store) -> SignIns:
    """The Sign-in service over the store's database, or the process service when the store has none."""
    database = getattr(store, "database", None)
    return SignIns(database) if database is not None else sign_ins()


def acquire(
    store,
    *,
    consumer_kind: str,
    label: str,
    selections: Mapping[str, str | None],
    ttl_seconds: float,
) -> ProviderLeases:
    """Lease one Sign-in per Provider, recording the reason for any Provider with none eligible."""
    return acquire_for_launch(
        PROVIDER_IDS,
        consumer_kind=consumer_kind,
        consumer_label=label,
        selections=selections,
        ttl_seconds=ttl_seconds,
        signs=signs_for(store),
    )


def attachments_for(leases: ProviderLeases) -> dict[str, str]:
    """The attachment kind per Provider, for the Workstation Context and the response."""
    held = leases.leases
    return {
        "antigravity": "host-accounts" if "antigravity" in held else "manual",
        "opencode": "host-key" if "opencode" in held else "manual",
        "codex": "host-sign-in" if "codex" in held else "manual",
        "claude": "host-sign-in" if "claude" in held else "manual",
    }


def attachment_records(leases: ProviderLeases) -> list[dict[str, Any]]:
    """One secret-free record per Provider, in launch order: the Sign-in used, or the reason none was."""
    records: list[dict[str, Any]] = []
    for provider in leases.order:
        lease = leases.leases.get(provider)
        records.append({
            "provider": provider,
            "sign_in_id": lease.sign_in_id if lease is not None else None,
            "name": lease.sign_in_name if lease is not None else None,
            "reason": None if lease is not None else leases.reasons.get(provider, "none_configured"),
        })
    return records


def launch_environment(provider_env: Mapping[str, str], leases: ProviderLeases) -> dict[str, str]:
    """The launch environment with the shared Sign-ins' values, and no other source of those keys."""
    env = {key: value for key, value in provider_env.items() if key not in SHARED_ENV_KEYS}
    if any(lease.sharing == "shared" for lease in leases.leases.values()):
        env.update(_launcher_secrets.provider_env_from_leases(leases))
    return env


def reattach(
    store,
    record,
    *,
    consumer_kind: str,
    log: Callable[[str], None] | None = None,
) -> list[Lease]:
    """The live leases a launch recorded for this sandbox, reattached by its id for save-back and release."""
    owner = str(getattr(record, "sandbox_id", "") or "")
    wanted = {
        str(entry["sign_in_id"])
        for entry in getattr(record, "provider_leases", None) or []
        if isinstance(entry, dict) and entry.get("sign_in_id")
    }
    if not owner or not wanted:
        return []
    try:
        rows = live_leases(signs_for(store), consumer_kind=consumer_kind, external_ref=owner)
    except Exception as exc:  # noqa: BLE001 - termination must still remove the sandbox
        if log is not None:
            log(f"factory: Sign-ins could not be reattached for save-back ({type(exc).__name__})")
        return []
    return [lease for _, lease in rows if lease.sign_in_id in wanted]


def preview(store, provider_env: Mapping[str, str] | None = None) -> dict[str, dict[str, Any]]:
    """The attachment each Provider would get now, read from eligibility without leasing anything."""
    try:
        signs = signs_for(store)
        eligible = {provider: [row for row in signs.eligibility(provider) if row["eligible"]] for provider in PROVIDER_IDS}
    except Exception:  # noqa: BLE001 - a preview failure must not block the form
        eligible = {provider: [] for provider in PROVIDER_IDS}
    result: dict[str, dict[str, Any]] = {}
    for provider in PROVIDER_IDS:
        rows = eligible[provider]
        if provider == "antigravity":
            result[provider] = {"attachment": "host-accounts" if rows else "manual", "accounts": len(rows)}
        elif provider == "opencode":
            result[provider] = {"attachment": "host-key" if rows else "manual"}
        else:
            result[provider] = {
                "attachment": "host-sign-in" if rows else "manual",
                **({"name": rows[0]["name"]} if rows else {}),
            }
    return result


def credential_path(provider: str, filename: str) -> str:
    """Where a Provider's credential file lives inside the sandbox."""
    home = _CREDENTIAL_HOMES.get(provider)
    if home is None:
        raise ValueError(f"Provider {provider!r} has no credential home")
    return posixpath.join(home, filename)


def _provider_plan_files(workstation) -> tuple[dict[str, str], dict[str, Any]]:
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


def build_plan(*, env_base: Mapping[str, str], workstation, leases: ProviderLeases) -> ProviderPlan:
    """Build the attachments, the launch environment, and the secret-free Provider Plan."""
    held = leases.leases
    attachments = attachments_for(leases)
    files, defaults = _provider_plan_files(workstation)
    plan: dict[str, Any] = {
        "home": HOME,
        "t3_base": T3_BASE,
        "opencode_env": OPENCODE_ENV,
        "providers": {
            "antigravity": {"driver": "antigravity"},
            "opencode": {
                "driver": "opencode",
                "binary": f"{HOME}/.opencode/bin/opencode",
                "enabled": "opencode" in held,
            },
            "claude": {
                "driver": "claudeAgent",
                "home": CLAUDE_HOME,
                "enabled": True,
                "setup": "existing" if "claude" in held else "managed",
            },
            "codex": {
                "driver": "codex",
                "home": CODEX_HOME,
                "enabled": True,
                "setup": "existing" if "codex" in held else "managed",
            },
        },
        "files": files,
        "t3_defaults": defaults,
    }
    env = dict(env_base)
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
    exclusive = any(lease.sharing == "exclusive" for lease in held.values())
    if plan.get("files") or exclusive:
        env["FACTORY_PROVIDER_STAGE"] = "1"
    return ProviderPlan(env=env, attachments=attachments, plan=plan, leases=list(held.values()))


def _exec(device: DeviceRecord, name: str, script: str, *, client=None, stdin: str | None = None, timeout: int = 120) -> str:
    command = (
        f"openshell sandbox exec -n {shlex.quote(name)} --no-login-shell -- "
        f"bash -c {shlex.quote(script)}"
    )
    result = _transport.run(device, command, client=client, timeout=timeout, stdin=stdin)
    return str(result.get("output") or "")


def stage_signins(device: DeviceRecord, name: str, plan: ProviderPlan, *, client=None) -> None:
    """Write each leased credential into the sandbox, then release the startup to begin T3."""
    for lease in plan.staged:
        expected = sign_in_blob_names(lease.provider)
        for filename, content in lease.files.items():
            if filename not in expected:
                raise ValueError(f"Unexpected {lease.provider} credential file")
            path = credential_path(lease.provider, filename)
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


def blob_reader(device: DeviceRecord, name: str, *, client=None) -> Callable[[str, str], bytes]:
    """Read one credential file back out of the sandbox over the Trusted Device."""

    def read(provider: str, filename: str) -> bytes:
        output = _exec(device, name, f"base64 -w0 {shlex.quote(credential_path(provider, filename))}", client=client)
        return base64.b64decode(output.strip(), validate=True)

    return read
