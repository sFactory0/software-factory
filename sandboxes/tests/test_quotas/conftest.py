import pytest


@pytest.fixture(autouse=True)
def _no_ambient_claude_profile(monkeypatch):
    """Keep an ambient Claude profile prefix from adding an unmocked Claude check."""
    monkeypatch.delenv("CLAUDE_PROFILE_VOLUME_PREFIX", raising=False)
    from sandbox.quotas import _runner
    monkeypatch.setattr(_runner, "sleep", lambda _: None)
