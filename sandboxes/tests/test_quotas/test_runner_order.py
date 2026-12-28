"""Characterization: the refresher checks Antigravity cards, then Codex and Claude, then OpenCode, card by card."""

import logging
import sqlite3

from quota_support import seed_card
from sandbox.quotas import _leases, _runner
import pytest

pytestmark = pytest.mark.slow_sandbox


def test_every_card_is_checked_in_refresher_order(store, signs, scripted):
    seed_card(signs, "antigravity", "first")
    seed_card(signs, "antigravity", "second")
    seed_card(signs, "codex", "Work", identity="work@example.test")
    seed_card(signs, "claude", "Main", identity="main@example.test")
    seed_card(signs, "opencode", "Go")
    state = _runner.execute_refresh(store, store.claim_quota_run("check"))
    assert [(row.provider, row.display_name) for row in state.profiles] == [
        ("antigravity", "first"), ("antigravity", "second"), ("codex", "Work"), ("claude", "Main"), ("opencode", "Go"),
    ]
    assert state.last_run.status == "ok"


def test_cards_of_one_provider_are_checked_in_primary_order(store, signs, scripted):
    seed_card(signs, "antigravity", "first")
    second = seed_card(signs, "antigravity", "second")
    signs.set_primary(second)
    state = _runner.execute_refresh(store, store.claim_quota_run("check"))
    assert [row.display_name for row in state.profiles] == ["second", "first"]


def test_a_provider_with_no_card_adds_no_row_and_the_log_names_it(store, signs, scripted, caplog):
    seed_card(signs, "codex", "Work", identity="work@example.test")
    with caplog.at_level(logging.INFO, logger="sandbox.quotas._runner"):
        state = _runner.execute_refresh(store, store.claim_quota_run("check"))
    assert [row.provider for row in state.profiles] == ["codex"]
    for title in ("Antigravity", "Claude", "OpenCode"):
        assert f"Quota Refresher skipped {title}: no Provider Account is added" in caplog.text


def test_a_card_whose_lease_fails_is_an_error_row_and_the_other_cards_are_still_checked(store, signs, scripted, monkeypatch):
    seed_card(signs, "antigravity", "first")
    seed_card(signs, "antigravity", "second")
    take_lease = _leases.acquire

    def locked_for_first(signs_, provider, card):
        if card.name == "first":
            raise sqlite3.OperationalError("database is locked")
        return take_lease(signs_, provider, card)

    monkeypatch.setattr(_leases, "acquire", locked_for_first)
    state = _runner.execute_refresh(store, store.claim_quota_run("check"))
    assert [(row.display_name, row.action, row.error) for row in state.profiles] == [
        ("first", "error", "Quota operation failed (OperationalError)"),
        ("second", "check_only", None),
    ]
    assert state.last_run.status == "partial"
    assert len(scripted.constructed("antigravity")) == 1


def test_a_run_with_no_card_at_all_is_an_error_that_says_so(store, signs, scripted):
    state = _runner.execute_refresh(store, store.claim_quota_run("check"))
    assert (state.last_run.status, state.last_run.error) == ("error", "No quota profiles are configured")
    assert state.profiles == []
