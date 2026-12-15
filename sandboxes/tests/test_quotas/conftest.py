"""Quota Refresher fixtures: a real SQLite store in a temporary directory, a frozen clock, and scripted provider accounts.

Only the provider account classes (the HTTP and CLI seam) are replaced. Leases, saves, releases, and the quota state
run for real against the Sign-in store.
"""

from unittest.mock import MagicMock

import pytest

from quota_support import NOW, EpochClock, seed_card, set_clock
from sandbox.apps._store import FactoryStateStore
from sandbox.quotas import _antigravity, _claude, _codex, _opencode, _runner
from sandbox.quotas._models import QuotaNumbers, Window
from sandbox.sign_ins import SignIns


class Scripted:
    """One scripted MagicMock per provider account class. Every construction is recorded with its arguments."""

    def __init__(self, monkeypatch) -> None:
        self.mocks = {name: MagicMock(name=f"{name}-account")
                      for name in ("codex", "antigravity", "claude", "opencode")}
        for mock in self.mocks.values():
            mock.fetch_numbers.return_value = QuotaNumbers(five_hour=Window(remaining_pct=100),
                                                           weekly=Window(remaining_pct=50))
        self.mocks["claude"].latest_creds = None  # Unset: nothing rotated, unless a test says so.
        self.built: list[tuple[str, tuple, dict]] = []
        monkeypatch.setattr(_codex, "CodexProfile", self._factory("codex"))
        monkeypatch.setattr(_antigravity, "AntigravityProfile", self._factory("antigravity"))
        monkeypatch.setattr(_claude, "ClaudeQuotaProfile", self._factory("claude"))
        monkeypatch.setattr(_opencode, "OpenCodeAccount", self._factory("opencode"))

    def _factory(self, provider: str):
        def build(*args, **kwargs):
            self.built.append((provider, args, kwargs))
            return self.mocks[provider]
        return build

    def constructed(self, provider: str) -> list[tuple]:
        """The positional arguments of each construction for one provider, in order."""
        return [args for name, args, _ in self.built if name == provider]


@pytest.fixture
def store(tmp_path, monkeypatch) -> FactoryStateStore:
    """The quota state store in a temporary directory, with its clock frozen at NOW."""
    set_clock(monkeypatch, NOW)
    return FactoryStateStore(tmp_path)


@pytest.fixture
def sign_clock() -> EpochClock:
    return EpochClock(NOW)


@pytest.fixture
def signs(store, sign_clock) -> SignIns:
    """The Sign-in store over the same SQLite file as the quota state, on a clock the test can move."""
    return SignIns(store.database, clock=sign_clock)


@pytest.fixture(autouse=True)
def _refresher_signs(signs, monkeypatch):
    """The refresher reads the process Sign-in service, which seeds from this machine's environment. Tests use theirs."""
    monkeypatch.setattr(_runner, "sign_ins", lambda: signs)
    monkeypatch.setattr(_runner, "sleep", lambda _: None)


@pytest.fixture
def scripted(monkeypatch) -> Scripted:
    return Scripted(monkeypatch)


@pytest.fixture
def accounts(scripted, signs):
    """An Antigravity card ("custom") and a Codex card ("Work"), each with one Sign-in, both answered by one mock."""
    shared = scripted.mocks["codex"]
    scripted.mocks["antigravity"] = shared
    seed_card(signs, "antigravity", "custom")
    seed_card(signs, "codex", "Work", identity="work@example.test")
    return shared
