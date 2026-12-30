"""Launch-time acquisition: a missing Sign-in is recorded and skipped, a failed launch releases what it took."""

import dataclasses
import sqlite3

import pytest

from sandbox.sign_ins import NONE, LeaseLost, acquire_for_launch

pytestmark = pytest.mark.slow_sandbox


def _launch(signs, providers, selections=None):
    return acquire_for_launch(providers, consumer_kind="modal_sandbox", consumer_label="sandbox-x",
                              selections=selections or {}, ttl_seconds=600, signs=signs)


def test_a_provider_without_a_sign_in_is_skipped_with_its_reason_and_never_raises(signs, add_signed_in):
    add_signed_in("codex")
    launch = _launch(signs, ["codex", "claude"])
    assert set(launch.leases) == {"codex"}
    assert launch.reasons == {"claude": "none_configured"}
    assert launch.lines() == ["Codex Sign-in: Sign-in 1", "Claude Sign-in: none (none_configured)"]
    launch.release_all()


def test_a_named_sign_in_that_does_not_exist_is_recorded_not_raised(signs, add_signed_in):
    add_signed_in("codex")
    launch = _launch(signs, ["codex"], {"codex": "no-such-sign-in"})
    assert launch.leases == {}
    assert launch.reasons == {"codex": "not_found"}
    assert launch.lines() == ["Codex Sign-in: none (not_found)"]


def test_automatic_and_none_mean_the_same_selection(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    launch = _launch(signs, ["codex"], {"codex": "automatic"})
    assert launch.primary("codex").sign_in_id == sign_in_id
    launch.release_all()
    again = _launch(signs, ["codex"], {"codex": None})
    assert again.primary("codex").sign_in_id == sign_in_id
    again.release_all()


def test_an_explicit_none_skips_leasing_and_records_not_selected(signs, add_signed_in):
    add_signed_in("codex")
    add_signed_in("antigravity", identity="google-subject-1", name="Shared")
    launch = _launch(signs, ["codex", "antigravity"], {"codex": "automatic", "antigravity": NONE})
    assert list(launch.leases) == ["codex"]
    assert launch.reasons == {"antigravity": "not_selected"}
    assert launch.lines() == [
        "Codex Sign-in: Sign-in 1",
        "Antigravity Sign-in: none (not_selected)",
    ]
    assert signs.eligibility("antigravity")[0]["eligible"] is True
    assert signs.accounts("antigravity")[0]["sign_ins"][0]["leases"] == []
    launch.release_all()


def test_bind_records_the_sandbox_on_each_lease(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    launch = _launch(signs, ["codex"])
    launch.bind("sandbox-abc")
    with sqlite3.connect(signs.database.path) as db:
        ref = db.execute("SELECT external_ref FROM sign_in_leases WHERE sign_in_id=?", (sign_in_id,)).fetchone()[0]
    assert ref == "sandbox-abc"
    launch.release_all()


def test_hold_all_makes_each_held_sign_in_unknown_until_recovery(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    launch = _launch(signs, ["codex"])
    launch.hold_all("Modal sandbox stop unconfirmed")
    assert signs.eligibility("codex")[0]["reason"] == "unknown_held"
    assert signs.recover(sign_in_id)["sign_ins"][0]["state"] == "ready"


def test_a_failure_part_way_through_releases_the_leases_already_taken(signs, add_signed_in):
    add_signed_in("codex")
    add_signed_in("claude", identity="claude@example.test")

    class FailsOnClaude:
        def lease(self, provider, **kwargs):
            if provider == "claude":
                raise RuntimeError("launch broke after codex was leased")
            return signs.lease(provider, **kwargs)

    with pytest.raises(RuntimeError, match="launch broke"):
        _launch(FailsOnClaude(), ["codex", "claude"])
    assert signs.eligibility("codex")[0]["eligible"] is True
    assert signs.eligibility("claude")[0]["eligible"] is True


def test_release_all_frees_every_lease_then_raises_the_first_failure(signs, add_signed_in):
    add_signed_in("codex")
    add_signed_in("antigravity", identity="google-subject-1")
    launch = _launch(signs, ["codex", "antigravity"])
    # A stale codex handle cannot release; the antigravity lease must still be released before the error surfaces.
    launch.leases["codex"] = [dataclasses.replace(launch.primary("codex"), token="0" * 32)]
    with pytest.raises(LeaseLost):
        launch.release_all()
    antigravity = signs.accounts("antigravity")[0]
    assert antigravity["sign_ins"][0]["leases"] == []


def test_lines_print_one_line_per_selected_account_and_the_reason_for_a_provider_with_none(signs, add_signed_in):
    work, _ = add_signed_in("codex", identity="work@example.test", name="Work")
    personal, _ = add_signed_in("codex", identity="personal@example.test", name="Personal")
    launch = _launch(signs, ["codex", "claude"], {"codex": (personal["id"], work["id"])})
    assert launch.primary("claude") is None
    assert launch.lines() == [
        "Codex Sign-in: Work · Sign-in 1",
        "Codex Sign-in: Personal · Sign-in 1",
        "Claude Sign-in: none (none_configured)",
    ]
    launch.release_all()
