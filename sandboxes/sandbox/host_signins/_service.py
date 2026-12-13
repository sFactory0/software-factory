"""Reservation API consumed by host automation workers."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass

from sandbox.providers import host_signin_files


class HostSignIns:
    def __init__(self, store):
        self.store = store

    def list(self):
        return self.store.list()

    def get(self, sign_in_id):
        return self.store.get(sign_in_id)

    def create(self, provider: str, name: str) -> dict:
        return self.store.create(provider, name)

    def remove(self, sign_in_id: str) -> bool:
        return self.store.remove(sign_in_id)

    def claim(self, sign_in_id, owner, ttl_seconds=300) -> "_Lease":
        """Reserve one Sign-in until the caller saves it or releases it.

        A long-lived caller (an OpenShell sandbox) owns the lease across requests, so this
        returns the lease itself instead of a context manager. ``reserve`` keeps the
        automation-runtime contract by releasing on exit.
        """
        token, data, ready, reattached = self.store.credentials(sign_in_id, ttl_seconds, str(owner))
        if not ready:
            self.store.release(sign_in_id, token)
            raise RuntimeError("Sign-in is not ready")
        entry = self.store.get(sign_in_id)
        files = {name: value.encode("utf-8") for name, value in data.items()}
        return _Lease(self.store, sign_in_id, token, entry["provider"], str(owner), files, ttl_seconds, reattached, entry["name"])

    @contextmanager
    def reserve(self, sign_in_id, owner, ttl_seconds=300):
        lease = self.claim(sign_in_id, owner, ttl_seconds)
        try:
            yield lease
        finally:
            lease.release()


@dataclass
class _Lease:
    store: object
    sign_in_id: str
    token: str
    provider: str
    owner: str
    files: dict[str, bytes]
    ttl_seconds: int
    reattached: bool = False
    sign_in_name: str | None = None
    release_allowed: bool = True

    def save(self, files):
        expected = host_signin_files()[self.provider]
        if set(files) != expected or not all(isinstance(value, bytes) for value in files.values()):
            raise ValueError("Credential files do not match provider")
        self.store.save_reserved(self.sign_in_id, self.token, files, self.ttl_seconds)
        self.files = dict(files)

    def release(self) -> None:
        """Give the reservation back; a released lease can never save."""
        if self.release_allowed:
            self.store.release(self.sign_in_id, self.token)
            self.release_allowed = False

    def hold(self) -> None:
        """Keep the reservation after an unconfirmed save so the credential is never reused blindly."""
        self.store.hold_reserved(self.sign_in_id, self.token)
        self.release_allowed = False
