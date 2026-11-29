"""Workspace-scoped Claude profile volumes, owner reconciliation, and coordinated attachment."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING

import modal

from sandbox._provider_profiles import (
    attach_profile,
    decode_status_token,
    inspect_volume,
    owner_state as _shared_owner_state,
    pool_prefix as _pool_prefix,
    record_owner,
    release_stale_owner as _shared_release_owner,
    status_token,
)
from sandbox.config import TIMEOUT_SECS

if TYPE_CHECKING:
    from sandbox.core import LaunchRequest

LABELS = ("A", "B", "C")
SANDBOX_LABELS = ("A", "C")
REFRESHER_LABEL = "B"
CLAUDE_HOME = "/root/.claude-profile"
OWNER = "/owner.json"
AUTH_FILE = "/claude-home/.credentials.json"
CONFIG_FILE = "/claude-home/.claude.json"
STATUS_PATH = "/api/claude/profiles"


@dataclass
class Profile:
    label: str
    volume: modal.Volume
    saved_login: bool
    state: str
    sandbox_name: str | None

    def status(self) -> dict:
        return {
            "profile": self.label,
            "saved_login": self.saved_login,
            "state": self.state,
            "sandbox": self.sandbox_name,
            "role": "quota refresher" if self.label == REFRESHER_LABEL else "sandbox",
        }

    def attach(self, env: dict, volumes: dict, tags: dict, *, reserved: bool = False) -> None:
        attach_profile(
            self,
            "claude",
            CLAUDE_HOME,
            env,
            volumes,
            tags,
            mount_subpath="/claude-home",
            reserved=reserved,
            sandbox_labels=SANDBOX_LABELS,
            home_key="CLAUDE_CONFIG_DIR",
        )

    def record(self, name: str, app: str, sandbox_id: str | None = None) -> None:
        record_owner(self.volume, OWNER, name, app, sandbox_id)


def _owner_state(
    volume: modal.Volume,
    client: modal.Client | None,
    *,
    environment: str | None = None,
) -> tuple[str, str | None]:
    return _shared_owner_state(volume, client, OWNER, environment=environment, provider="claude")


def release_owner(volume: modal.Volume, client: modal.Client | None, *, environment: str | None = None):
    return _shared_release_owner(volume, client, OWNER, environment=environment, provider="claude")


def list_profiles(
    prefix: str,
    client: modal.Client | None = None,
    *,
    create: bool = False,
    environment: str | None = None,
) -> list[Profile]:
    if not prefix:
        return []

    def inspect(label: str) -> Profile:
        volume, saved, state, name = inspect_volume(
            prefix,
            label,
            client,
            AUTH_FILE,
            OWNER,
            environment=environment,
            create=create,
            provider="claude",
            owner_inspector=_owner_state,
        )
        return Profile(label, volume, saved, state, name)

    with ThreadPoolExecutor(max_workers=len(LABELS)) as pool:
        return list(pool.map(inspect, LABELS))


def select_profile(prefix: str, client: modal.Client | None) -> Profile | None:
    available = [
        p
        for p in list_profiles(prefix, client, create=True)
        if p.label in SANDBOX_LABELS and p.state == "available"
    ]
    return next((p for p in available if p.saved_login), available[0] if available else None)


def status_access(
    endpoint: str,
    secret: str,
    profile: str | None,
    testing: bool,
    ttl: int,
) -> dict[str, str]:
    return status_token(endpoint, STATUS_PATH, secret, profile, testing, ttl, "claude")


def decode_status_access(token: str, secret: str) -> tuple[str | None, bool]:
    return decode_status_token(token, secret, "Claude")


def pool_prefix(prefix: str, testing: bool) -> str:
    return _pool_prefix(prefix, testing)


def prepare_profile(
    config: dict[str, str],
    req: LaunchRequest,
    client: modal.Client | None,
    env: dict,
    volumes: dict,
    tags: dict,
) -> Profile | None:
    prefix = pool_prefix(config.get("CLAUDE_PROFILE_VOLUME_PREFIX", ""), req.testing)
    if not prefix:
        return None
    env.update(
        status_access(
            config.get("MODAL_SANDBOX_ENDPOINT_URL", ""),
            config.get("CLAUDE_STATUS_SECRET", ""),
            req.profile,
            req.testing,
            TIMEOUT_SECS + 300,
        )
    )
    from sandbox.claude_login._launcher import reserve_sandbox

    selected = reserve_sandbox(config, req, tags)
    if not selected:
        return None
    if selected["prefix"] != prefix:
        raise RuntimeError("Claude profile prefix differs from the Factory Backend configuration")
    volume = modal.Volume.from_name(
        f"{prefix}-{selected['label'].lower()}",
        version=2,
        client=client,
        environment_name=selected["environment"],
    )
    volume.hydrate()
    if volume.object_id != selected["volume_id"]:
        raise RuntimeError("Claude profile reservation targets a different Modal workspace")
    profile = Profile(selected["label"], volume, False, "in use", tags["instance_name"])
    profile.attach(env, volumes, tags, reserved=True)
    return profile
