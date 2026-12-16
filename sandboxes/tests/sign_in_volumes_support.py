"""In-memory Modal fakes and the Sign-in store harness for the working-copy tests. No live Modal or provider call.

``FakeModal`` is the only seam replaced: Volumes are dictionaries of path to bytes, and sandbox liveness is a verdict a
test sets. Credentials are synthetic and never leave the test that makes them.
"""

from __future__ import annotations

import base64
import io
import json
from dataclasses import dataclass
from typing import Any

import modal

from sandbox.sign_in_volumes import WorkingCopies
from sandbox.sign_in_volumes._modal import ABSENT, FINISHED, MISMATCHED, RUNNING, UNKNOWN
from sandbox.sign_ins import SignIns


class Clock:
    """A controllable clock for lease expiry and the launch grace window."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _jwt(claims: dict[str, Any]) -> str:
    encode = lambda value: base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")
    return f"{encode({'alg': 'none'})}.{encode(claims)}.synthetic"


def synthetic_files(provider: str, identity: str = "user@example.test") -> dict[str, bytes]:
    """Blobs with the shape of a real Sign-in, all synthetic: no token here is a credential."""
    if provider == "codex":
        auth = {"tokens": {"id_token": _jwt({"email": identity}), "access_token": "synthetic-access",
                           "refresh_token": "synthetic-refresh"}}
        return {"auth.json": json.dumps(auth).encode()}
    if provider == "claude":
        return {
            ".credentials.json": json.dumps({"claudeAiOauth": {"accessToken": "synthetic-claude"}}).encode(),
            ".claude.json": json.dumps({"oauthAccount": {"emailAddress": identity}}).encode(),
        }
    if provider == "antigravity":
        blob = {"access_token": "", "refresh_token": "synthetic-antigravity", "expires_at": 0,
                "client_id": "synthetic-client", "client_secret": "synthetic-secret"}
        return {"credentials.json": json.dumps(blob).encode()}
    return {"key": b"synthetic-opencode-key-0001"}


MOUNTS = {"codex": "/codex-home", "claude": "/claude-home"}


def slot_files(provider: str, identity: str = "user@example.test") -> dict[str, bytes]:
    """The same blobs keyed by the Volume paths a staged slot holds them at, under the provider's mount subpath."""
    return {f"{MOUNTS[provider]}/{name}": blob for name, blob in synthetic_files(provider, identity).items()}


class FakeMount:
    def __init__(self, volume: "FakeVolume", sub_path: str) -> None:
        self.volume, self.sub_path = volume, sub_path


class FakeVolume:
    def __init__(self, name: str, files: dict[str, bytes] | None = None) -> None:
        self.name = name
        self.files: dict[str, bytes] = dict(files or {})
        self.modes: dict[str, int] = {}
        self.object_id = f"vo-{name}"
        self.hydrated = 0

    def hydrate(self) -> None:
        self.hydrated += 1

    def read_file(self, path: str):
        if path not in self.files:
            raise FileNotFoundError(path)
        return iter([self.files[path]])

    def remove_file(self, path: str) -> None:
        if path not in self.files:
            raise FileNotFoundError(path)
        del self.files[path]

    def batch_upload(self, force: bool = False):
        return _Upload(self)

    def with_mount_options(self, sub_path: str) -> FakeMount:
        return FakeMount(self, sub_path)


class _Upload:
    def __init__(self, volume: FakeVolume) -> None:
        self.volume = volume

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False

    def put_file(self, handle: io.BytesIO, path: str, mode: int = 0o644) -> None:
        self.volume.files[path] = handle.read()
        self.volume.modes[path] = mode


class FakeModal:
    """Profiles, Volumes and sandbox liveness, all in memory. Liveness defaults to absent (no sandbox ever ran)."""

    def __init__(self, profiles: dict[str, str] | None = None) -> None:
        self.profiles = {name: {"environment": env} for name, env in (profiles or {"main": "main"}).items()}
        self.volumes: dict[tuple[str, str], FakeVolume] = {}
        self.verdicts: dict[str, str] = {}
        self.liveness_errors: set[str] = set()
        self.liveness_calls: list[tuple[str, str]] = []

    def configured_profiles(self) -> dict[str, dict[str, Any]]:
        return dict(self.profiles)

    def scope(self, profile: str | None):
        name = profile or next(iter(self.profiles))
        return name, self.profiles[name]["environment"], f"client-{name}"

    def client_for(self, profile: str | None) -> Any:
        return f"client-{profile}" if profile else None

    def volume(self, name: str, *, client: Any, environment: str | None, create: bool = False) -> FakeVolume:
        key = (environment or "main", name)
        if key not in self.volumes:
            if not create:
                raise modal.exception.NotFoundError(name)
            self.volumes[key] = FakeVolume(name)
        return self.volumes[key]

    def put(self, name: str, files: dict[str, bytes], environment: str = "main") -> FakeVolume:
        """Seed a slot Volume with files, as a sandbox or an earlier login would have left them."""
        volume = self.volume(name, client=None, environment=environment, create=True)
        volume.files.update(files)
        return volume

    def liveness(self, *, client: Any, environment: str | None, app: str, name: str,
                 sandbox_id: str | None, tag: str) -> str:
        self.liveness_calls.append((name, tag))
        if name in self.liveness_errors:
            return UNKNOWN
        return self.verdicts.get(name, ABSENT)


@dataclass
class Harness:
    clock: Clock
    signs: SignIns
    modal: FakeModal
    service: WorkingCopies

    def sign_in(self, provider: str, identity: str | None = "user@example.test", name: str = "Work") -> str:
        """A card with one ready Sign-in of ``provider``. Returns the Sign-in id."""
        account = self.signs.create_account(provider, name)
        sign_in_id = account["sign_ins"][0]["id"]
        attempt = self.signs.begin_login(sign_in_id)
        self.signs.publish_login(sign_in_id, attempt["id"], synthetic_files(provider, identity or "user@example.test"),
                                 identity, identity)
        return sign_in_id

    def account_of(self, sign_in_id: str) -> str:
        """The Provider Account that a Sign-in belongs to: the id a launch selects."""
        return self.signs.sign_in(sign_in_id)["account_id"]

    def lease_rows(self) -> int:
        """Every lease the Factory Host holds, live or held. A launch that stopped must leave none."""
        with self.signs.database.read() as conn:
            return conn.execute("SELECT COUNT(*) FROM sign_in_leases").fetchone()[0]

    def config(self) -> dict[str, str]:
        return {"CODEX_PROFILE_VOLUME_PREFIX": "factory-codex", "CLAUDE_PROFILE_VOLUME_PREFIX": "factory-claude"}


def build(tmp_path, clock: Clock | None = None, profiles: dict[str, str] | None = None) -> Harness:
    clock = clock or Clock()
    signs = SignIns(str(tmp_path / "factory.db"), clock=clock)
    modal_fake = FakeModal(profiles)
    return Harness(clock, signs, modal_fake, WorkingCopies(signs, modal=modal_fake))


REPORT_KEYS = ["provider", "sign_in_id", "name", "reason", "account_id", "account_name", "primary", "instance_id"]


def unused_row(provider: str, reason: str) -> dict[str, Any]:
    """The launch report's row for a Provider that granted no account: the reason, and no account or instance."""
    return {"provider": provider, "sign_in_id": None, "name": None, "reason": reason, "account_id": None,
            "account_name": None, "primary": False, "instance_id": None}


__all__ = ["ABSENT", "Clock", "FINISHED", "FakeModal", "FakeVolume", "Harness", "MISMATCHED", "REPORT_KEYS", "RUNNING",
           "UNKNOWN", "build", "slot_files", "synthetic_files", "unused_row"]
