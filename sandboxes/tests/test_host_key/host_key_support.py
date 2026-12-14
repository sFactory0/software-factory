"""Fake keys, a fake Factory Config Store and a fake key scan, so no test touches a host or the network."""

import base64
import struct

from sandbox.config_store import ConfigStoreError, StoredFile
from sandbox.host_key._scan import ScannedKey

HOST = "factory-host.test"


def make_key(key_type: str = "ssh-ed25519", seed: int = 1) -> str:
    """A well-formed base64 public key blob (not a real key pair; only its shape and hash matter here)."""
    name = key_type.encode("ascii")
    body = bytes([seed % 256]) * 32
    return base64.b64encode(struct.pack(">I", len(name)) + name + struct.pack(">I", len(body)) + body).decode("ascii")


def scanned(*specs: tuple[str, int]) -> list[ScannedKey]:
    return [ScannedKey(kind, make_key(kind, seed)) for kind, seed in specs]


DEFAULT_KEYS = scanned(("ssh-ed25519", 1), ("ecdsa-sha2-nistp256", 2), ("ssh-rsa", 3))


class FakeStore:
    """Stands in for the Factory Config Store: ``read`` and ``upsert`` on one in-memory file, and a record of every write."""

    def __init__(self, text: str | None = None, *, fail_read: Exception | None = None, fail_write: Exception | None = None):
        self.text = text
        self.reads = 0
        self.writes: list[tuple[str, str, str]] = []
        self.fail_read, self.fail_write = fail_read, fail_write

    def read(self, path: str):
        self.reads += 1
        if self.fail_read:
            raise self.fail_read
        return None if self.text is None else StoredFile(path, self.text.encode("utf-8"), "sha")

    def upsert(self, path: str, content: bytes, message: str):
        if self.fail_write:
            raise self.fail_write
        self.writes.append((path, content.decode("utf-8"), message))
        self.text = content.decode("utf-8")


def unreachable_store() -> FakeStore:
    return FakeStore(fail_read=ConfigStoreError("Factory record API request failed: URLError"))


def known_hosts_line(host: str, key_type: str, seed: int, port: int = 22) -> str:
    name = host if port == 22 else f"[{host}]:{port}"
    return f"{name} {key_type} {make_key(key_type, seed)}"
