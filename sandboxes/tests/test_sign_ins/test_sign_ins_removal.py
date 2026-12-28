"""Removal, card lifecycle and Sign-in naming: removal blocks new leases and the row goes at its last release."""

import pytest

from sandbox.sign_ins import NoSignInAvailable

pytestmark = pytest.mark.slow_sandbox


def _codex(signs, label="sandbox-1", selection=None):
    return signs.lease("codex", consumer_kind="modal_sandbox", consumer_label=label,
                       selection=selection, ttl_seconds=600)


def test_removing_a_leased_sign_in_blocks_new_leases_until_its_last_release(signs, add_signed_in, add_sign_in_signed):
    account, first = add_signed_in("codex", identity="ops@example.test")
    second = add_sign_in_signed(account["id"], identity="ops@example.test")
    lease = _codex(signs, selection=first)

    view = signs.remove_sign_in(first)
    removing = {item["id"]: item for item in view["sign_ins"]}
    assert removing[first]["removal_pending"] is True
    assert removing[second]["removal_pending"] is False

    with pytest.raises(NoSignInAvailable) as refused:
        _codex(signs, label="later", selection=first)
    assert refused.value.reason == "removal_pending"
    assert _codex(signs, label="auto").sign_in_id == second

    lease.release()
    remaining = signs.account(account["id"])["sign_ins"]
    assert [item["id"] for item in remaining] == [second]


def test_removing_the_last_idle_sign_in_removes_the_card(signs, add_signed_in):
    account, sign_in_id = add_signed_in("codex")
    gone = signs.remove_sign_in(sign_in_id)
    assert gone["id"] == account["id"]
    assert gone["removal_pending"] is True
    assert gone["sign_ins"] == []
    assert signs.accounts("codex") == []


def test_the_last_leased_sign_in_keeps_its_card_until_release(signs, add_signed_in):
    account, sign_in_id = add_signed_in("codex")
    lease = _codex(signs)
    pending = signs.remove_sign_in(sign_in_id)
    assert pending["removal_pending"] is True
    assert [item["removal_pending"] for item in pending["sign_ins"]] == [True]
    assert signs.accounts("codex")[0]["id"] == account["id"]
    lease.release()
    assert signs.accounts("codex") == []


def test_remove_account_while_leased_refuses_new_sign_ins_and_primary(signs, add_signed_in):
    account, _ = add_signed_in("codex")
    lease = _codex(signs)
    pending = signs.remove_account(account["id"])
    assert pending["removal_pending"] is True
    with pytest.raises(RuntimeError, match="being removed"):
        signs.add_sign_in(account["id"])
    with pytest.raises(RuntimeError, match="being removed"):
        signs.set_primary(account["id"])
    with pytest.raises(NoSignInAvailable) as refused:
        _codex(signs, label="later")
    assert refused.value.reason == "removal_pending"
    lease.release()
    assert signs.accounts("codex") == []


def test_remove_account_deletes_idle_sign_ins_and_keeps_leased_ones_until_release(signs, add_signed_in,
                                                                                  add_sign_in_signed):
    account, first = add_signed_in("codex", identity="ops@example.test")
    add_sign_in_signed(account["id"], identity="ops@example.test")
    lease = _codex(signs, selection=first)
    pending = signs.remove_account(account["id"])
    assert [item["id"] for item in pending["sign_ins"]] == [first]
    assert pending["sign_ins"][0]["removal_pending"] is True
    lease.release()
    assert signs.accounts("codex") == []


def test_sign_in_numbers_are_never_reissued_after_removal(signs, add_signed_in):
    account, _ = add_signed_in("codex")
    signs.add_sign_in(account["id"])                       # Sign-in 2
    third = signs.add_sign_in(account["id"])["sign_ins"][-1]["id"]   # Sign-in 3
    names = {item["name"]: item["id"] for item in signs.account(account["id"])["sign_ins"]}
    assert sorted(names) == ["Sign-in 1", "Sign-in 2", "Sign-in 3"]

    signs.remove_sign_in(names["Sign-in 2"])              # a middle number goes
    after = signs.add_sign_in(account["id"])
    assert [item["name"] for item in after["sign_ins"]] == ["Sign-in 1", "Sign-in 3", "Sign-in 4"]

    signs.remove_sign_in(third)                           # the highest number goes too
    final = signs.add_sign_in(account["id"])
    assert [item["name"] for item in final["sign_ins"]] == ["Sign-in 1", "Sign-in 4", "Sign-in 5"]


def test_add_sign_in_needs_a_card_whose_login_has_confirmed_its_identity(signs):
    account = signs.create_account("codex", "Unsigned card")
    assert account["identity"] is None
    with pytest.raises(RuntimeError, match="Sign in to this account"):
        signs.add_sign_in(account["id"])


def test_the_first_sign_in_is_named_sign_in_1_and_names_are_editable(signs):
    account = signs.create_account("claude", "  Personal  ")
    assert account["name"] == "Personal"
    assert account["sign_ins"][0]["name"] == "Sign-in 1"
    renamed = signs.rename_sign_in(account["sign_ins"][0]["id"], "Laptop")
    assert renamed["sign_ins"][0]["name"] == "Laptop"
    assert signs.rename_account(account["id"], "Team")["name"] == "Team"


@pytest.mark.parametrize("name", ["", "   ", "x" * 81])
def test_names_must_be_one_to_eighty_characters(signs, name):
    with pytest.raises(ValueError, match="1 to 80 characters"):
        signs.create_account("codex", name)


def test_recovering_a_removal_pending_held_sign_in_deletes_it(signs, add_signed_in):
    account, sign_in_id = add_signed_in("codex")
    lease = _codex(signs)
    lease.hold("stop unconfirmed")
    signs.remove_sign_in(sign_in_id)
    gone = signs.recover(sign_in_id)
    assert gone["sign_ins"] == []
    assert gone["removal_pending"] is True
    assert signs.accounts("codex") == []


def test_removing_a_sign_in_cancels_its_login(signs, add_signed_in, add_sign_in_signed):
    account, first = add_signed_in("codex", identity="ops@example.test")
    second = add_sign_in_signed(account["id"], identity="ops@example.test")
    signs.begin_login(second)
    signs.remove_sign_in(second)
    with pytest.raises(KeyError):
        signs.login_attempt(second)
    assert [item["id"] for item in signs.account(account["id"])["sign_ins"]] == [first]


def test_unknown_ids_raise_key_error(signs):
    with pytest.raises(KeyError):
        signs.remove_sign_in("missing")
    with pytest.raises(KeyError):
        signs.remove_account("missing")
    with pytest.raises(KeyError):
        signs.rename_account("missing", "name")
