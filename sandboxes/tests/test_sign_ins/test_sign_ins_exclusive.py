"""Exclusive Sign-ins (Codex, Claude): one lease at a time, selection order, and the reason each refusal carries."""

import pytest

from sandbox.sign_ins import NoSignInAvailable

pytestmark = pytest.mark.slow_sandbox


def _lease(signs, provider="codex", selection=None, label="sandbox-1"):
    return signs.lease(provider, consumer_kind="modal_sandbox", consumer_label=label,
                       selection=selection, ttl_seconds=600)


def _refusal(signs, provider="codex", selection=None):
    with pytest.raises(NoSignInAvailable) as refused:
        _lease(signs, provider, selection, label="second")
    return refused.value


def test_one_active_lease_at_a_time_and_release_frees_it(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    first = _lease(signs)
    assert first.sign_in_id == sign_in_id
    assert first.sharing == "exclusive"
    refusal = _refusal(signs)
    assert (refusal.provider, refusal.reason) == ("codex", "all_in_use")
    first.release()
    second = _lease(signs, label="second")
    assert second.sign_in_id == sign_in_id


def test_lease_hands_the_saved_blobs_to_its_consumer_as_bytes(signs, add_signed_in):
    add_signed_in("claude")
    lease = _lease(signs, provider="claude")
    assert set(lease.files) == {".credentials.json", ".claude.json"}
    assert all(isinstance(value, bytes) for value in lease.files.values())
    assert lease.files[".claude.json"] == b'{"oauthAccount":{"emailAddress":"synthetic"}}'
    assert "synthetic-claude" not in repr(lease)


def test_named_busy_sign_in_is_refused_as_all_in_use(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    _lease(signs)
    assert _refusal(signs, selection=sign_in_id).reason == "all_in_use"


def test_named_selection_reports_not_ready_and_not_found(signs, add_signed_in):
    account, _ = add_signed_in("codex")
    unsigned = signs.add_sign_in(account["id"])["sign_ins"][-1]["id"]
    assert _refusal(signs, selection=unsigned).reason == "not_ready"
    assert _refusal(signs, selection="no-such-sign-in").reason == "not_found"


def test_named_selection_of_another_provider_is_not_found(signs, add_signed_in):
    _, codex_sign_in = add_signed_in("codex")
    assert _refusal(signs, provider="claude", selection=codex_sign_in).reason == "not_found"


def test_no_card_means_none_configured(signs):
    assert _refusal(signs).reason == "none_configured"
    assert _refusal(signs, provider="claude").reason == "none_configured"


def test_login_in_progress_blocks_named_and_automatic_selection(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    signs.cancel_login(sign_in_id)
    signs.begin_login(sign_in_id)
    assert _refusal(signs, selection=sign_in_id).reason == "login_in_progress"
    assert _refusal(signs).reason == "login_in_progress"


def test_automatic_picks_primary_rank_then_creation_order(signs, add_signed_in, add_sign_in_signed):
    first_account, first_codex = add_signed_in("codex", identity="first@example.test", name="First")
    second_account, second_codex = add_signed_in("codex", identity="second@example.test", name="Second")
    extra_first = add_sign_in_signed(first_account["id"], identity="first@example.test")

    order = [_lease(signs, label=f"consumer-{index}") for index in range(3)]
    assert [lease.sign_in_id for lease in order] == [first_codex, extra_first, second_codex]
    assert _refusal(signs).reason == "all_in_use"
    for lease in order:
        lease.release()

    signs.set_primary(second_account["id"])
    promoted = _lease(signs, label="after-primary")
    assert promoted.sign_in_id == second_codex


def test_automatic_skips_an_unsigned_sign_in_and_reports_the_busy_one(signs, add_signed_in):
    account, first = add_signed_in("codex", identity="a@example.test", name="A")
    signs.add_sign_in(account["id"])  # "Sign-in 2" stays unsigned, so it is never chosen
    lease = _lease(signs)
    assert lease.sign_in_id == first
    assert _refusal(signs).reason == "all_in_use"
    lease.release()
    assert _lease(signs, label="again").sign_in_id == first


def test_sign_in_names_and_eligibility_views_follow_the_lease(signs, add_signed_in):
    account, sign_in_id = add_signed_in("codex")
    assert account["sign_ins"][0]["name"] == "Sign-in 1"
    lease = _lease(signs, label="sandbox-7")
    entry = signs.eligibility("codex")[0]
    assert entry == {"id": sign_in_id, "account_id": account["id"], "name": "Sign-in 1",
                     "eligible": False, "reason": "all_in_use", "state": "ready",
                     "account_name": "Work", "account_reason": "all_in_use"}
    view = signs.account(account["id"])["sign_ins"][0]
    assert view["eligible"] is False
    assert view["leases"][0]["label"] == "sandbox-7"
    assert view["leases"][0]["state"] == "active"
    lease.release()
    assert signs.eligibility("codex")[0]["eligible"] is True
