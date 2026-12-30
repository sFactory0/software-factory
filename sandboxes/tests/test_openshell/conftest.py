"""Launch tests share this checkout's environment fingerprint instead of walking the build context per launch.

published_tag hashes every file of the build context on each call, which costs about two seconds here, and every
launch calls it. The real function still computes each value: a session keeps one result per layer set. A caller
that passes its own source tree always gets a fresh computation, and the patch is restored after each test.
"""

from __future__ import annotations

import pytest

from shared.image import _dockerfile

_REAL_FINGERPRINT = _dockerfile.environment_fingerprint


class RepositoryFingerprint:
    def __init__(self) -> None:
        self._values: dict[tuple[str, ...] | None, str] = {}

    def __call__(self, **kwargs) -> str:
        if "sources" in kwargs:
            return _REAL_FINGERPRINT(**kwargs)
        key = tuple(kwargs["layers"]) if "layers" in kwargs else None
        if key not in self._values:
            self._values[key] = _REAL_FINGERPRINT(**kwargs)
        return self._values[key]


@pytest.fixture(scope="session")
def repository_fingerprint() -> RepositoryFingerprint:
    return RepositoryFingerprint()


@pytest.fixture(autouse=True)
def _published_tags_use_the_session_fingerprint(monkeypatch, repository_fingerprint):
    monkeypatch.setattr(_dockerfile, "environment_fingerprint", repository_fingerprint)


# Sign-in leases: a real SQLite file in a temporary directory, with synthetic credentials only.
SYNTHETIC_FILES = {
    "codex": {"auth.json": b'{"tokens":{"access_token":"synthetic-access","refresh_token":"synthetic-refresh"}}'},
    "claude": {".credentials.json": b'{"claudeAiOauth":{"accessToken":"synthetic"}}', ".claude.json": b"{}"},
    "opencode": {"key": b"synthetic-opencode-key-0001"},
    "antigravity": {
        "credentials.json": b'{"refresh_token":"synthetic-refresh","client_id":"synthetic-client","client_secret":"synthetic-secret"}',
    },
}


@pytest.fixture
def signs(tmp_path):
    from sandbox.sign_ins import SignIns

    return SignIns(str(tmp_path / "factory.db"))


@pytest.fixture
def add_account(signs):
    """Create a Provider Account card and complete its first Sign-in. Returns ``(account id, Sign-in id)``.

    ``files`` replaces the synthetic credential, so two accounts of one Provider can hold different files.
    """

    def make(provider: str = "codex", *, identity: str | None = "user@example.test", name: str = "Work",
             files: dict[str, bytes] | None = None) -> tuple[str, str]:
        account = signs.create_account(provider, name)
        sign_in_id = account["sign_ins"][0]["id"]
        credentials = files or SYNTHETIC_FILES[provider]
        if provider in ("codex", "claude"):
            attempt = signs.begin_login(sign_in_id)
            signs.publish_login(sign_in_id, attempt["id"], credentials, identity, identity)
        else:
            signs.set_credentials(sign_in_id, credentials, identity=identity)
        return account["id"], sign_in_id

    return make


@pytest.fixture
def add_signed_in(add_account):
    """Create a card and complete its first Sign-in. Returns the Sign-in id."""

    def make(provider: str = "codex", *, identity: str | None = "user@example.test", name: str = "Work") -> str:
        return add_account(provider, identity=identity, name=name)[1]

    return make


@pytest.fixture(autouse=True)
def _stub_launch_credential(monkeypatch):
    """Backend launch tests replace this with a scripted mint; the wiring test overrides it."""
    monkeypatch.setattr("sandbox.openshell._launch.mint_launch_credential", lambda *args, **kwargs: {})
