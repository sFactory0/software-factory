"""Slot selection: A then C, exhaustion without a lease, the prefix gate, and the store's occupancy rule."""

import sqlite3

import pytest

from sandbox.sign_in_volumes import _schema

pytestmark = pytest.mark.slow_sandbox


def test_launches_take_slot_a_then_c(h, launching):
    h.sign_in("codex", "a@example.test")
    h.sign_in("codex", "b@example.test")
    with launching("sb-1") as first:
        assert first.copies.label("codex") == "A"
    with launching("sb-2") as second:
        assert second.copies.label("codex") == "C"


def test_exhausted_slots_leave_the_provider_unavailable_and_take_no_lease(h, launching):
    h.sign_in("codex", "a@example.test")
    h.sign_in("codex", "b@example.test")
    h.sign_in("codex", "c@example.test")
    with launching("sb-1"), launching("sb-2"):
        with launching("sb-3") as third:
            assert third.copies.label("codex") is None
            assert "Codex Sign-in: none (all_slots_in_use)" in third.logs
            assert third.copies.report()[0]["reason"] == "all_slots_in_use"
    eligible = [row for row in h.signs.eligibility("codex") if row["eligible"]]
    assert len(eligible) == 1  # only the Sign-in no launch took stays available


def test_a_missing_prefix_takes_no_lease(h, launching):
    h.sign_in("codex", "a@example.test")
    with launching("sb-1", config={}) as copies:
        assert copies.copies.report()[0]["reason"] == "volume_prefix_unset"
    assert [row["eligible"] for row in h.signs.eligibility("codex")] == [True]


def test_the_store_refuses_a_second_row_on_one_slot(h, launching):
    h.sign_in("codex", "a@example.test")
    with launching("sb-1") as first:
        slot = first.copies.label("codex")
        with h.service.database.transaction() as conn:
            with pytest.raises(sqlite3.IntegrityError):
                _schema.insert(conn, {
                    "lease_token": "other", "provider": "codex", "environment": "main", "slot": slot,
                    "modal_profile": None, "volume": "factory-codex-a", "sign_in_id": "x", "sandbox_name": "sb-9",
                    "sandbox_app": "repo", "sandbox_id": None, "bound": 0, "held": 0, "created": 0.0,
                })


def test_a_collected_slot_is_reused(h, launching):
    h.sign_in("codex", "a@example.test")
    with launching("sb-1") as first:
        first.copies.bind("sb-obj-1")
    h.modal.verdicts["sb-1"] = "finished"
    h.service.reconcile()
    with launching("sb-2") as second:
        assert second.copies.label("codex") == "A"
