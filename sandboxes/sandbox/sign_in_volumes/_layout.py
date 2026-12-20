"""The working-copy layout: Modal Volume slots, provider homes and timing rules, declared once.

A working copy is a leased Sign-in staged onto one Modal Volume slot (``<prefix>-a`` or ``<prefix>-c``) and mounted
at the provider's home. Slot B is retired: no consumer uses it.
"""

from __future__ import annotations

from dataclasses import dataclass

from sandbox import claude_profiles, codex_profiles
from sandbox.config import TIMEOUT_SECS
from sandbox.providers import with_sharing

SLOTS = ("A", "C")
EXCLUSIVE = tuple(row.id for row in with_sharing("exclusive"))
SHARED = tuple(row.id for row in with_sharing("shared"))
# A sandbox ends at its timeout, so its lease outlives that by a margin and reconcile collects well before expiry.
LEASE_SECONDS = TIMEOUT_SECS + 1800
# A copy with no sandbox bound yet may belong to a launch still in progress; reconcile leaves it alone this long.
LAUNCH_GRACE_SECONDS = 1800
# The retired Sign-in Pool wrote this claim file. A slot still holding one counts as in use until it is stopped.
LEGACY_OWNER_PATH = "/owner.json"
LEGACY_TAG = "{provider}_attempt"
TAG = "{provider}_working_copy"


@dataclass(frozen=True)
class Layout:
    provider: str
    title: str
    prefix_env: str
    home: str
    home_env: str
    profile_env: str
    mount_subpath: str

    def path(self, blob: str) -> str:
        """The Volume path of one blob, under the slot's mount subpath."""
        return f"{self.mount_subpath}/{blob}"

    @property
    def legacy_tag(self) -> str:
        return LEGACY_TAG.format(provider=self.provider)


LAYOUTS: dict[str, Layout] = {
    module.PROVIDER: Layout(
        provider=module.PROVIDER, title=module.TITLE, prefix_env=module.PREFIX_ENV, home=module.HOME,
        home_env=module.HOME_ENV, profile_env=module.PROFILE_ENV, mount_subpath=module.MOUNT_SUBPATH,
    )
    for module in (codex_profiles, claude_profiles)
}


def layout_for(provider: str) -> Layout:
    return LAYOUTS[provider]


def sandbox_tag(provider: str) -> str:
    """The tag a working-copy sandbox carries, naming it, so a sandbox name answers only for its own sandbox."""
    return TAG.format(provider=provider)


def volume_name(prefix: str, slot: str) -> str:
    return f"{prefix}-{slot.lower()}"


def slot_prefixes(config: dict | None = None) -> dict[str, str]:
    """The working-Volume prefix of each exclusive Provider, from Host Configuration (or ``config`` off a host)."""
    from sandbox import host_config

    return {provider: host_config.pool_prefix(provider, config) for provider in EXCLUSIVE}
