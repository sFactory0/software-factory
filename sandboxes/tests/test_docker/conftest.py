"""Docker launch tests share this checkout's environment fingerprint instead of walking the build context per launch.

published_tag hashes every file of the build context on each call, which costs about two seconds here, and every
launch calls it. The real function still computes each value: a session keeps one result per layer set. A caller
that passes its own source tree always gets a fresh computation, and the patch is restored after each test.
(The same fixture serves the OpenShell launch tests in test_openshell/conftest.py.)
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


@pytest.fixture(autouse=True)
def _stub_launch_credential(monkeypatch):
    """Backend launch tests replace this with a scripted mint; the wiring test overrides it."""
    monkeypatch.setattr("sandbox.docker._launch.mint_launch_credential", lambda *args, **kwargs: {})
