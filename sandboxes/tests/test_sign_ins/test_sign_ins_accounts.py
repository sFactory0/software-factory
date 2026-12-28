"""Account selection: each selected Provider Account takes one lease in account order, and a stop takes nothing."""

import sqlite3

import pytest

from sandbox.sign_ins import NoSignInAvailable, SelectedAccountUnavailable, acquire_for_launch

pytestmark = pytest.mark.slow_sandbox


def _launch(signs, providers, selections):
    return acquire_for_launch(providers, consumer_kind="modal_sandbox", consumer_label="sandbox-x",
                              selections=selections, ttl_seconds=600, signs=signs)


def _lease_account(signs, account_id, provider="codex", label="sandbox-y"):
    return signs.lease(provider, consumer_kind="modal_sandbox", consumer_label=label, account_id=account_id,
                       ttl_seconds=600)


def _active_tokens(signs):
    with sqlite3.connect(signs.database.path) as db:
        return {row[0] for row in db.execute("SELECT token FROM sign_in_leases WHERE state='active'")}


def test_the_primary_is_the_first_selected_account_in_account_order_even_when_it_was_chosen_last(signs, add_signed_in):
    work, _ = add_signed_in("codex", identity="work@example.test", name="Work")
    personal, _ = add_signed_in("codex", identity="personal@example.test", name="Personal")
    launch = _launch(signs, ["codex"], {"codex": (personal["id"], work["id"])})
    assert [lease.account_name for lease in launch.leases["codex"]] == ["Work", "Personal"]
    assert launch.primary("codex").account_id == work["id"]
    launch.release_all()


def test_the_primary_follows_the_card_order_that_set_primary_creates(signs, add_signed_in):
    work, _ = add_signed_in("codex", identity="work@example.test", name="Work")
    personal, _ = add_signed_in("codex", identity="personal@example.test", name="Personal")
    signs.set_primary(personal["id"])
    launch = _launch(signs, ["codex"], {"codex": (work["id"], personal["id"])})
    assert [lease.account_name for lease in launch.leases["codex"]] == ["Personal", "Work"]
    assert launch.primary("codex").account_name == "Personal"
    launch.release_all()


def test_an_account_with_every_sign_in_busy_stops_the_launch_and_leaves_only_the_other_holders_lease(
        signs, add_signed_in):
    work, _ = add_signed_in("codex", identity="work@example.test", name="Work")
    personal, _ = add_signed_in("codex", identity="personal@example.test", name="Personal")
    team, _ = add_signed_in("codex", identity="team@example.test", name="Team")
    other_holder = _lease_account(signs, personal["id"], label="other-run")
    with pytest.raises(SelectedAccountUnavailable) as caught:
        _launch(signs, ["codex"], {"codex": (team["id"], personal["id"], work["id"])})
    error = caught.value
    assert isinstance(error, NoSignInAvailable)
    assert (error.provider, error.account_id, error.account_name, error.reason) == (
        "codex", personal["id"], "Personal", "all_in_use")
    assert str(error) == "The selected Codex account Personal is unavailable (all_in_use)."
    # Work was leased before Personal failed, so it was released; Team comes after Personal and was never leased.
    assert _active_tokens(signs) == {other_holder.token}
    other_holder.release()


def test_a_stopped_launch_releases_the_leases_it_took_for_every_provider(signs, add_signed_in):
    add_signed_in("codex", identity="work@example.test", name="Work")
    with pytest.raises(SelectedAccountUnavailable) as caught:
        _launch(signs, ["codex", "antigravity"], {"codex": "automatic", "antigravity": ("no-such-account",)})
    assert caught.value.reason == "not_found"
    assert _active_tokens(signs) == set()


def test_an_unknown_account_or_one_of_another_provider_is_not_found(signs, add_signed_in):
    add_signed_in("codex", identity="work@example.test", name="Work")
    shared, _ = add_signed_in("antigravity", identity="google-subject-1", name="Shared")
    for account_id in ("no-such-account", shared["id"]):
        with pytest.raises(NoSignInAvailable) as caught:
            _lease_account(signs, account_id)
        assert caught.value.reason == "not_found"
    assert _active_tokens(signs) == set()


def test_a_removed_account_still_held_is_removal_pending_and_then_gone(signs, add_signed_in):
    work, _ = add_signed_in("codex", identity="work@example.test", name="Work")
    held = _lease_account(signs, work["id"])
    signs.remove_account(work["id"])
    with pytest.raises(SelectedAccountUnavailable) as caught:
        _launch(signs, ["codex"], {"codex": (work["id"],)})
    assert caught.value.reason == "removal_pending"
    held.release()
    with pytest.raises(SelectedAccountUnavailable) as gone:
        _launch(signs, ["codex"], {"codex": (work["id"],)})
    assert gone.value.reason == "not_found"
    assert signs.accounts("codex") == []


def test_an_account_lease_takes_its_first_eligible_sign_in_in_card_order(signs, add_signed_in, add_sign_in_signed):
    work, first = add_signed_in("codex", identity="work@example.test", name="Work")
    second = add_sign_in_signed(work["id"], "codex", identity="work@example.test")
    busy_first = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sb-1", selection=first,
                             ttl_seconds=600)
    lease = _lease_account(signs, work["id"], label="sb-2")
    assert lease.sign_in_id == second
    with pytest.raises(NoSignInAvailable) as caught:
        _lease_account(signs, work["id"], label="sb-3")
    assert caught.value.reason == "all_in_use"
    lease.release()
    busy_first.release()


def test_a_named_sign_in_and_an_account_cannot_both_be_given_and_an_account_id_is_text(signs, add_signed_in):
    work, sign_in_id = add_signed_in("codex", identity="work@example.test", name="Work")
    with pytest.raises(ValueError):
        signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sb", selection=sign_in_id,
                    account_id=work["id"], ttl_seconds=60)
    for bad in ("", 3):
        with pytest.raises(ValueError):
            signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sb", account_id=bad, ttl_seconds=60)
    assert _active_tokens(signs) == set()


def test_eligibility_rows_name_their_account_and_give_the_account_reason(signs, add_signed_in, add_sign_in_signed):
    work, work_first = add_signed_in("codex", identity="work@example.test", name="Work")
    add_sign_in_signed(work["id"], "codex", identity="work@example.test")
    _, personal_only = add_signed_in("codex", identity="personal@example.test", name="Personal")
    team, team_first = add_signed_in("codex", identity="team@example.test", name="Team")
    team_second = add_sign_in_signed(team["id"], "codex", identity="team@example.test")
    held = [
        signs.lease("codex", consumer_kind="modal_sandbox", consumer_label=f"sb-{index}", selection=sign_in,
                    ttl_seconds=600)
        for index, sign_in in enumerate((work_first, personal_only, team_first, team_second))
    ]
    signs.remove_sign_in(team_first)
    assert [(row["account_name"], row["name"], row["reason"], row["account_reason"])
            for row in signs.eligibility("codex")] == [
        ("Work", "Sign-in 1", "all_in_use", "eligible"),
        ("Work", "Sign-in 2", "eligible", "eligible"),
        ("Personal", "Sign-in 1", "all_in_use", "all_in_use"),
        ("Team", "Sign-in 1", "removal_pending", "all_in_use"),
        ("Team", "Sign-in 2", "all_in_use", "all_in_use"),
    ]
    for lease in held:
        lease.release()
