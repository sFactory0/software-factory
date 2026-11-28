"""Workspace-scoped Codex volumes, owner reconciliation, and coordinated attachment."""

from __future__ import annotations

from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
import base64
import hashlib
import hmac
import io
import json
from pathlib import PurePosixPath
import time
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import modal

from sandbox.config import TIMEOUT_SECS

if TYPE_CHECKING:
    from sandbox.core import LaunchRequest

LABELS = ("A", "B", "C")
SANDBOX_LABELS = ("A", "C")
REFRESHER_LABEL = "B"
CODEX_HOME = "/root/.codex-profile"
OWNER = "/owner.json"
AUTH_FILE = "/codex-home/auth.json"
STATUS_PATH = "/api/codex/profiles"


@dataclass
class Profile:
    label: str
    volume: modal.Volume
    saved_login: bool
    state: str
    sandbox_name: str | None

    def status(self) -> dict:
        return {
            "profile": self.label, "saved_login": self.saved_login,
            "state": self.state, "sandbox": self.sandbox_name,
            "role": "quota refresher" if self.label == REFRESHER_LABEL else "sandbox",
        }

    def attach(self, env: dict, volumes: dict, tags: dict, *, reserved: bool = False) -> None:
        if self.label not in SANDBOX_LABELS:
            raise ValueError(f"Codex profile {self.label} is reserved for the Quota Refresher")
        if not reserved:
            self.record(tags["instance_name"], tags["app_name"], None)
        env.update(CODEX_PROFILE=self.label, CODEX_HOME=CODEX_HOME)
        volumes[CODEX_HOME] = self.volume.with_mount_options(sub_path="/codex-home")
        tags["codex_profile"] = self.label
        tags["codex_attempt"] = tags["instance_name"]

    def record(self, name: str, app: str, sandbox_id: str | None) -> None:
        record = {"name": name, "app": app, "id": sandbox_id}
        with self.volume.batch_upload(force=True) as upload:
            upload.put_file(io.BytesIO(json.dumps(record).encode()), OWNER, mode=0o600)


def _owner_state(volume: modal.Volume, client: modal.Client | None, *,
                 environment: str | None = None) -> tuple[str, str | None]:
    try:
        raw = b"".join(volume.read_file(OWNER))
    except FileNotFoundError:
        return "available", None
    name = None
    try:
        owner = json.loads(raw)
        name = owner["name"]
        if not isinstance(name, str) or not name:
            return "unknown", None
        if owner["id"]:
            sandbox = modal.Sandbox.from_id(owner["id"], client=client)
        else:
            sandbox = modal.Sandbox.from_name(
                owner["app"], name, include_terminated=True, client=client,
                **({"environment_name": environment} if environment else {}),
            )
            if sandbox.get_tags().get("codex_attempt") != name:
                return "unknown", name
        return ("in use", name) if sandbox.poll() is None else ("available", None)
    except (KeyError, ValueError, TypeError, modal.exception.Error):
        return "unknown", name if isinstance(name, str) else None


def _inspect_profile(
    label: str,
    prefix: str,
    client: modal.Client | None,
    *,
    create: bool,
    environment: str | None,
) -> Profile:
    options = {"environment_name": environment} if environment else {}
    volume = modal.Volume.from_name(
        f"{prefix}-{label.lower()}", version=2, create_if_missing=create, client=client,
        **options,
    )
    try:
        volume.hydrate()
        try:
            saved = any(PurePosixPath(entry.path).name == "auth.json"
                        for entry in volume.listdir(AUTH_FILE))
        except (FileNotFoundError, modal.exception.NotFoundError):
            saved = False
        state, name = _owner_state(volume, client, environment=environment)
    except modal.exception.NotFoundError:
        state, name, saved = "not created", None, False
    except (modal.exception.Error, OSError):
        state, name, saved = "unknown", None, False
    return Profile(label, volume, saved, state, name)


def list_profiles(
    prefix: str, client: modal.Client | None = None, *, create: bool = False,
    environment: str | None = None,
) -> list[Profile]:
    if not prefix:
        return []
    with ThreadPoolExecutor(max_workers=len(LABELS)) as executor:
        return list(
            executor.map(
                lambda label: _inspect_profile(
                    label, prefix, client, create=create, environment=environment,
                ),
                LABELS,
            )
        )


def select_profile(prefix: str, client: modal.Client | None) -> Profile | None:
    available = [p for p in list_profiles(prefix, client, create=True) if p.label in SANDBOX_LABELS and p.state == "available"]
    return next((p for p in available if p.saved_login), available[0] if available else None)


def status_access(
    endpoint: str, secret: str, profile: str | None, testing: bool, ttl: int,
) -> dict[str, str]:
    if not secret or urlsplit(endpoint).scheme != "https" or not urlsplit(endpoint).netloc:
        return {}
    payload = base64.urlsafe_b64encode(json.dumps([profile, testing, int(time.time()) + ttl]).encode())
    signature = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return {
        "CODEX_STATUS_URL": endpoint.rstrip("/") + STATUS_PATH,
        "CODEX_STATUS_TOKEN": f"{payload.decode()}.{signature}",
    }


def decode_status_access(token: str, secret: str) -> tuple[str | None, bool]:
    payload, signature = token.split(".", 1)
    expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not secret or not hmac.compare_digest(signature.encode(), expected.encode()):
        raise ValueError("Invalid Codex status token")
    profile, testing, expires = json.loads(base64.urlsafe_b64decode(payload))
    if expires < time.time():
        raise ValueError("Expired Codex status token")
    return profile, testing


def pool_prefix(prefix: str, testing: bool) -> str:
    return f"test-{prefix}" if prefix and testing else prefix


def prepare_profile(config: dict[str, str], req: LaunchRequest, client: modal.Client | None,
                    env: dict, volumes: dict, tags: dict) -> Profile | None:
    prefix = pool_prefix(config.get("CODEX_PROFILE_VOLUME_PREFIX", ""), req.testing)
    if prefix:
        env.update(status_access(config.get("MODAL_SANDBOX_ENDPOINT_URL", ""),
                                 config.get("CODEX_STATUS_SECRET", ""),
                                 req.profile, req.testing, TIMEOUT_SECS + 300))
    profile = None
    if prefix:
        from sandbox.codex_login._launcher import reserve_sandbox
        selected = reserve_sandbox(config, req, tags)
        if selected:
            if selected["prefix"] != prefix:
                raise RuntimeError("Codex profile prefix differs from the Factory Backend configuration")
            volume = modal.Volume.from_name(f"{prefix}-{selected['label'].lower()}", version=2,
                client=client, environment_name=selected["environment"])
            volume.hydrate()
            if volume.object_id != selected["volume_id"]:
                raise RuntimeError("Codex profile reservation targets a different Modal workspace")
            profile = Profile(selected["label"], volume, False, "in use", tags["instance_name"])
            profile.attach(env, volumes, tags, reserved=True)
    return profile
