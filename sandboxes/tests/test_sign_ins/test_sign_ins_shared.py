"""Shared Sign-ins (Antigravity, OpenCode): several consumers at once, and holds that never block others."""

import pytest

from sandbox.sign_ins import NoSignInAvailable

pytestmark = pytest.mark.slow_sandbox


def _lease(signs, provider="antigravity", label="run", selection=None, ttl=600):
    return signs.lease(provider, consumer_kind="automation_run", consumer_label=label,
                       selection=selection, ttl_seconds=ttl)


def test_several_consumers_hold_one_shared_sign_in_at_once(signs, add_signed_in):
    account, sign_in_id = add_signed_in("antigravity", identity="google-subject-1", name="Team")
    leases = [_lease(signs, label=f"run-{index}") for index in range(3)]
    assert {lease.sign_in_id for lease in leases} == {sign_in_id}
    assert all(lease.sharing == "shared" for lease in leases)
    assert len(signs.account(account["id"])["sign_ins"][0]["leases"]) == 3


def test_releasing_one_shared_lease_keeps_the_others(signs, add_signed_in):
    account, _ = add_signed_in("antigravity", identity="google-subject-1")
    first, second, third = (_lease(signs, label=f"run-{index}") for index in range(3))
    first.release()
    remaining = signs.account(account["id"])["sign_ins"][0]["leases"]
    assert sorted(item["label"] for item in remaining) == ["run-1", "run-2"]
    second.release()
    third.release()
    assert signs.account(account["id"])["sign_ins"][0]["leases"] == []


def test_shared_sign_in_refuses_a_second_sign_in_and_gives_one_sign_in_per_card(signs, add_signed_in):
    account, _ = add_signed_in("antigravity", identity="google-subject-1")
    with pytest.raises(RuntimeError, match="one Sign-in per account"):
        signs.add_sign_in(account["id"])
    assert len(signs.account(account["id"])["sign_ins"]) == 1


def test_a_shared_hold_keeps_the_sign_in_ready_for_other_consumers(signs, add_signed_in):
    account, _ = add_signed_in("opencode", identity=None, name="Key")
    stuck = _lease(signs, provider="opencode", label="stuck-run")
    stuck.hold("stop unconfirmed")
    view = signs.account(account["id"])["sign_ins"][0]
    assert view["state"] == "ready"
    assert view["leases"][0]["state"] == "held"
    assert view["leases"][0]["reason"] == "stop unconfirmed"
    other = _lease(signs, provider="opencode", label="next-run")
    assert other.sign_in_id == stuck.sign_in_id


def test_an_expired_shared_lease_is_dropped_and_its_release_is_refused(signs, add_signed_in, clock):
    add_signed_in("antigravity", identity="google-subject-1")
    lease = _lease(signs, ttl=60)
    clock.advance(61)
    assert signs.settle_expired() == 1
    assert signs.eligibility("antigravity")[0]["eligible"] is True
    with pytest.raises(RuntimeError):
        lease.release()


def test_a_shared_sign_in_that_needs_sign_in_refuses_every_consumer(signs, add_signed_in):
    _, sign_in_id = add_signed_in("antigravity", identity="google-subject-1")
    signs.mark_sign_in_required(sign_in_id)
    with pytest.raises(NoSignInAvailable) as refused:
        _lease(signs)
    assert refused.value.reason == "not_ready"


def test_recovering_a_held_shared_lease_clears_it_so_removal_can_finish(signs, add_signed_in):
    account, sign_in_id = add_signed_in("antigravity", identity="google-subject-1")
    _lease(signs, label="sandbox-1").hold("stop unconfirmed")
    assert signs.account(account["id"])["sign_ins"][0]["state"] == "ready"
    signs.remove_account(account["id"])
    # The held shared lease keeps the card until an operator clears it.
    assert signs.accounts("antigravity")[0]["removal_pending"] is True
    signs.recover(sign_in_id)
    assert signs.accounts("antigravity") == []
