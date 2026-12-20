"""The Provider Registry: one row per Factory Provider, in dashboard order (ADR 0149, principle 12).

A row declares the facts that were once copied into the title maps, credential-file maps, driver maps and loops.
Small interpreters read it through `__init__.py`.
"""

from __future__ import annotations

from dataclasses import dataclass

# Order in which the Quota Refresher opens accounts: each kind in turn, registry order within a kind.
QUOTA_KINDS = ("accounts", "pool", "signin")


@dataclass(frozen=True)
class Automation:
    """The T3 driver name and the image binary an Automation Task uses for a Provider."""

    driver: str
    binary: str


SHARING_MODES = ("exclusive", "shared")


@dataclass(frozen=True)
class Provider:
    id: str
    title: str
    quota: str | None = None
    automation: Automation | None = None
    host_signin_files: tuple[str, ...] | None = None
    device_signin: bool = False
    # "exclusive": one consumer at a time per Sign-in; "shared": any number at once (the unified Sign-in store).
    sharing: str = "exclusive"
    # Blob names a Sign-in's credentials are keyed by in the unified Sign-in store (sign_ins/).
    sign_in_files: tuple[str, ...] = ()


PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="codex",
        title="Codex",
        quota="pool",
        automation=Automation(driver="codex", binary="codex"),
        host_signin_files=("auth.json",),
        device_signin=True,
        sharing="exclusive",
        sign_in_files=("auth.json",),
    ),
    Provider(
        id="claude",
        title="Claude",
        quota="pool",
        automation=Automation(driver="claudeAgent", binary="claude"),
        host_signin_files=(".credentials.json", ".claude.json"),
        sharing="exclusive",
        sign_in_files=(".credentials.json", ".claude.json"),
    ),
    Provider(
        id="antigravity",
        title="Antigravity",
        quota="accounts",
        automation=Automation(driver="antigravity", binary="antigravity"),
        sharing="shared",
        sign_in_files=("credentials.json",),
    ),
    Provider(
        id="opencode",
        title="OpenCode",
        quota="signin",
        automation=Automation(driver="opencode", binary="opencode"),
        sharing="shared",
        sign_in_files=("key",),
    ),
)


def validate(rows: tuple[Provider, ...]) -> None:
    """Refuse a registry with an empty, repeated or dangling identifier, or a malformed row."""
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row.id, str) or not row.id:
            raise ValueError("Provider id must be non-empty text")
        if row.id in seen:
            raise ValueError(f"Provider id {row.id!r} is declared more than once")
        seen.add(row.id)
        if not row.title:
            raise ValueError(f"Provider {row.id!r} needs a title")
        if row.quota not in (None, *QUOTA_KINDS):
            raise ValueError(
                f"Provider {row.id!r} has unknown quota kind {row.quota!r}"
            )
        if row.automation is not None and not (
            row.automation.driver and row.automation.binary
        ):
            raise ValueError(
                f"Provider {row.id!r} needs an automation driver and binary"
            )
        if row.host_signin_files is not None and not row.host_signin_files:
            raise ValueError(f"Provider {row.id!r} lists no host sign-in files")
        if row.sharing not in SHARING_MODES:
            raise ValueError(f"Provider {row.id!r} has unknown sharing mode {row.sharing!r}")
        if len(set(row.sign_in_files)) != len(row.sign_in_files) or not all(row.sign_in_files):
            raise ValueError(f"Provider {row.id!r} lists a blank or repeated sign-in file")


validate(PROVIDERS)
_BY_ID = {row.id: row for row in PROVIDERS}


def get(provider_id: str) -> Provider:
    return _BY_ID[provider_id]


def sharing_of(provider_id: str) -> str:
    """The sharing mode of a Provider's Sign-ins: "exclusive" (one consumer at a time) or "shared" (any number)."""
    return get(provider_id).sharing


def ids() -> tuple[str, ...]:
    return tuple(row.id for row in PROVIDERS)


def titles() -> dict[str, str]:
    return {row.id: row.title for row in PROVIDERS}


def with_sharing(mode: str) -> tuple[Provider, ...]:
    """The Providers with the given Sign-in sharing mode, in registry order."""
    if mode not in SHARING_MODES:
        raise ValueError(f"unknown sharing mode {mode!r}")
    return tuple(row for row in PROVIDERS if row.sharing == mode)


def with_automation() -> tuple[Provider, ...]:
    return tuple(row for row in PROVIDERS if row.automation is not None)


def with_quota(kind: str | None = None) -> tuple[Provider, ...]:
    return tuple(
        row for row in PROVIDERS if row.quota is not None and kind in (None, row.quota)
    )


def host_signin_files() -> dict[str, set[str]]:
    return {
        row.id: set(row.host_signin_files)
        for row in PROVIDERS
        if row.host_signin_files is not None
    }
