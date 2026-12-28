"""Holds, recovery and expiry: an uncertain exclusive lease makes its Sign-in unknown until an operator recovers it."""

import pytest

from sandbox.sign_ins import NoSignInAvailable

from sign_in_support import SYNTHETIC_FILES

pytestmark = pytest.mark.slow_sandbox


def _codex(signs, label="sandbox-1", selection=None, ttl=600):
    return signs.lease("codex", consumer_kind="modal_sandbox", consumer_label=label,
                       selection=selection, ttl_seconds=ttl)


def _refused_reason(signs, selection=None):
    with pytest.raises(NoSignInAvailable) as refused:
        _codex(signs, label="later", selection=selection)
    return refused.value.reason


def test_exclusive_hold_makes_the_sign_in_unknown_until_recovery(signs, add_signed_in):
    account, sign_in_id = add_signed_in("codex")
    lease = _codex(signs)
    lease.hold("Modal sandbox stop unconfirmed")
    view = signs.account(account["id"])["sign_ins"][0]
    assert view["state"] == "unknown"
    assert view["detail"] == "Unknown (held until recovered)"
    assert view["leases"][0]["state"] == "held"
    assert view["leases"][0]["reason"] == "Modal sandbox stop unconfirmed"
    assert _refused_reason(signs) == "unknown_held"
    assert _refused_reason(signs, selection=sign_in_id) == "unknown_held"
    with pytest.raises(RuntimeError, match="recovering"):
        lease.release()


def test_a_held_lease_may_still_save_late_but_the_sign_in_stays_unknown(signs, add_signed_in):
    account, _ = add_signed_in("codex")
    lease = _codex(signs)
    lease.hold("stop unconfirmed")
    late = dict(SYNTHETIC_FILES["codex"], **{"auth.json": b'{"tokens":{"refresh_token":"late"}}'})
    lease.save(late)
    assert lease.files["auth.json"] == b'{"tokens":{"refresh_token":"late"}}'
    assert signs.account(account["id"])["sign_ins"][0]["state"] == "unknown"


def test_recover_clears_held_leases_and_returns_the_sign_in_to_ready(signs, add_signed_in):
    account, sign_in_id = add_signed_in("codex")
    _codex(signs).hold("stop unconfirmed")
    recovered = signs.recover(sign_in_id)
    assert recovered["id"] == account["id"]
    view = recovered["sign_ins"][0]
    assert view["state"] == "ready"
    assert view["leases"] == []
    again = _codex(signs, label="after-recovery")
    assert again.sign_in_id == sign_in_id


def test_recover_refuses_a_sign_in_that_is_not_unknown(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    with pytest.raises(RuntimeError, match="needs recovery"):
        signs.recover(sign_in_id)


def test_an_exclusive_lease_past_its_expiry_becomes_held_before_any_decision(signs, add_signed_in, clock):
    account, _ = add_signed_in("codex")
    lease = _codex(signs, ttl=60)
    clock.advance(61)
    # No explicit settle: the next lease decision applies expiry first, so the Sign-in is held, not reused.
    assert _refused_reason(signs) == "unknown_held"
    view = signs.account(account["id"])["sign_ins"][0]
    assert view["state"] == "unknown"
    assert view["leases"][0]["state"] == "held"
    with pytest.raises(RuntimeError):
        lease.release()


def test_an_expired_exclusive_lease_cannot_be_renewed_back_to_active(signs, add_signed_in, clock):
    add_signed_in("codex")
    lease = _codex(signs, ttl=60)
    clock.advance(61)
    with pytest.raises(RuntimeError, match="cannot be renewed"):
        lease.renew(600)


def test_renew_moves_expiry_forward_and_never_shortens_it(signs, add_signed_in, clock):
    account, _ = add_signed_in("codex")
    lease = _codex(signs, ttl=60)            # until = t0 + 60
    clock.advance(30)
    lease.renew(600)                         # until = t0 + 630
    clock.advance(500)                       # t0 + 530: still active
    assert signs.account(account["id"])["sign_ins"][0]["leases"][0]["state"] == "active"
    lease.renew(10)                          # would be t0 + 540, shorter: ignored
    clock.advance(99)                        # t0 + 629: still active
    assert signs.account(account["id"])["sign_ins"][0]["leases"][0]["state"] == "active"
    clock.advance(2)                         # t0 + 631: past the renewed expiry
    assert signs.settle_expired() == 1
    assert signs.account(account["id"])["sign_ins"][0]["leases"][0]["state"] == "held"


def test_settle_expired_reports_how_many_leases_changed(signs, add_signed_in, clock):
    add_signed_in("codex")
    _codex(signs, ttl=60)
    assert signs.settle_expired() == 0
    clock.advance(61)
    assert signs.settle_expired() == 1
    assert signs.settle_expired() == 0
