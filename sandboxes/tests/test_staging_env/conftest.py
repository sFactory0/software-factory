"""A fake GitHub contents API and fake SOPS, so every test exercises the real code paths offline."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import urllib.parse

import pytest

OWNER = "factory-org"
REPO = "my-app"
SECRET = "SENTINEL-password-0123456789"


def fake_encrypt(plaintext: str) -> str:
    return "sops:\n  version: fake\nENC[AES256_GCM,data:" + base64.b64encode(plaintext.encode()).decode() + "]\n"


def fake_decrypt(ciphertext: str, age_private_key=None, target_filename=None) -> str:
    if "ENC[AES256_GCM,data:" not in ciphertext:
        raise RuntimeError("SOPS decryption failed: not an encrypted file")
    return base64.b64decode(ciphertext.split("data:", 1)[1].split("]", 1)[0]).decode()


class FakeGitHub:
    """Serves ``/repos/<owner>/config/contents/<path>`` with GitHub's sha preconditions on PUT."""

    def __init__(self):
        self.files: dict[str, tuple[bytes, str]] = {}
        self.reads: list[str] = []
        self.writes: list[tuple[str, bytes, str | None]] = []
        self.on_write = None
        self._n = 0

    def seed(self, path: str, text: str, *, encrypted: bool = True) -> None:
        self._put(path, (fake_encrypt(text) if encrypted else text).encode())

    def text(self, path: str) -> str:
        return self.files[path][0].decode()

    def plaintext(self, path: str) -> str:
        return fake_decrypt(self.text(path))

    def _put(self, path: str, content: bytes) -> str:
        self._n += 1
        sha = hashlib.sha1(f"{self._n}{path}".encode()).hexdigest()
        self.files[path] = (content, sha)
        return sha

    def __call__(self, url, token, *, method="GET", payload=None):
        path = urllib.parse.unquote(url.split("/contents/", 1)[1])
        if method == "GET":
            self.reads.append(path)
            if path not in self.files:
                return 404, {"message": "Not Found"}
            content, sha = self.files[path]
            return 200, {"path": path, "sha": sha, "encoding": "base64", "content": base64.b64encode(content).decode()}
        if method == "PUT":
            if self.on_write:
                hook, self.on_write = self.on_write, None
                hook(self)
            sha = payload.get("sha")
            self.writes.append((path, base64.b64decode(payload["content"]), sha))
            if path in self.files and sha is None:
                return 422, {"message": "Invalid request. \"sha\" wasn't supplied."}
            if path in self.files and sha != self.files[path][1]:
                return 409, {"message": f"{path} does not match {sha}"}
            if path not in self.files and sha is not None:
                return 422, {"message": "sha was supplied but the file does not exist"}
            new_sha = self._put(path, base64.b64decode(payload["content"]))
            return 201, {"content": {"path": path, "sha": new_sha}, "commit": {"sha": "c" * 40}}
        raise AssertionError(f"unexpected {method} {url}")


@pytest.fixture
def github(monkeypatch):
    from pyrage.x25519 import Identity
    from sandbox.config_store import CentralConfigStore

    fake = FakeGitHub()
    monkeypatch.setenv("STAGING_AGE_PRIVATE_KEY", str(Identity.generate()))
    monkeypatch.setenv("AGE_RECIPIENT", "age1testrecipient")
    monkeypatch.setattr("sandbox.config_store.github_json_request", fake)
    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", fake_decrypt)
    monkeypatch.setattr("sandbox.env_store_push.run_sops_encrypt", lambda src, dest, recipient, filename_override=None: dest.write_text(fake_encrypt(src.read_text())))
    monkeypatch.delenv("AGE_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("SOPS_AGE_KEY", raising=False)

    class GitHubBackedRecordStore:
        """The repository environment record store seam backed by the fake contents API, so read and write tracking stays intact."""

        def __init__(self):
            self._store = CentralConfigStore(OWNER, "token")

        def __getattr__(self, name):
            return getattr(self._store, name)

    monkeypatch.setattr(
        "sandbox.environment_records._remote_store.open_project_record_store",
        lambda: GitHubBackedRecordStore(),
    )
    return fake


def snapshot_tree(root: Path) -> str:
    """Every file's text under ``root`` (including .git), for 'the secret is nowhere' assertions."""
    parts = []
    for path in sorted(root.rglob("*")):
        if path.is_file():
            parts.append(f"{path.relative_to(root)}\n{path.read_bytes().decode('utf-8', 'replace')}")
    return "\n".join(parts)


def dump(value) -> str:
    return json.dumps(value, default=repr)
