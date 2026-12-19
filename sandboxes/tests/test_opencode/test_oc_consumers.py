"""Consumers of the OpenCode Shared Sign-in: the gates, the Writing Model's shared lease, the transfer, and the launch."""

from types import SimpleNamespace

import pytest

from opencode_support import KEY, OTHER, stored_key
from sandbox._launcher_secrets import build_sandbox_secrets, provider_env_from_leases
from sandbox.opencode import (
    KeyRefused, KeyRejected, SignInUnavailable, is_available, read_key, save_key, shared_key,
    stored_key as carried_key,
)
from sandbox.opencode._consumers import RUN_TTL_SECONDS
from sandbox.sign_ins import ProviderLeases, SignIns


class _Clock:
    """A controllable clock for the store's lease expiry."""

    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def store_of(signs):
    return SimpleNamespace(database=signs.database)


def labels(signs, sign_in_id: str) -> list[str]:
    [sign_in] = [s for card in signs.accounts("opencode") for s in card["sign_ins"] if s["id"] == sign_in_id]
    return sorted(lease["label"] for lease in sign_in["leases"])


def test_the_gate_is_open_only_while_an_opencode_sign_in_is_eligible(signs, card):
    assert is_available(store=store_of(signs)) is True

    signs.mark_sign_in_required(card)
    assert is_available(store=store_of(signs)) is False


@pytest.mark.parametrize("state", ["none", "removal_pending", "login_in_progress"])
def test_the_gate_stays_shut_for_a_missing_removing_or_busy_sign_in(signs, state):
    if state != "none":
        account = signs.create_account("opencode", "OpenCode")
        sign_in_id = account["sign_ins"][0]["id"]
        signs.set_credentials(sign_in_id, {"key": KEY.encode()})
        if state == "removal_pending":
            # A lease keeps the removal pending, so the card stays but must not be offered.
            signs.lease("opencode", consumer_kind="modal_sandbox", consumer_label="Sandbox", ttl_seconds=600)
            signs.remove_account(account["id"])
        else:
            signs.begin_login(sign_in_id)
    assert is_available(store=store_of(signs)) is False


def test_the_environment_is_not_a_sign_in_source(signs, monkeypatch):
    monkeypatch.setenv("OPENCODE_GO_API_KEY", KEY)
    assert is_available({"OPENCODE_GO_API_KEY": KEY}, store_of(signs)) is False


def test_the_writing_model_reads_the_key_under_a_shared_lease_for_the_call(signs, card):
    with shared_key(signs, consumer_label="Writing Model") as key:
        assert key == KEY
        assert labels(signs, card) == ["Writing Model"]
    assert labels(signs, card) == []


def test_two_writing_model_calls_hold_the_shared_key_at_once(signs, card):
    with shared_key(signs, consumer_label="Writing Model"):
        with shared_key(signs, consumer_label="Writing Model"):
            assert labels(signs, card) == ["Writing Model", "Writing Model"]


def test_no_usable_key_raises_sign_in_unavailable_with_the_reason(signs, card):
    signs.mark_sign_in_required(card)
    with pytest.raises(SignInUnavailable, match="entered again"):
        with shared_key(signs, consumer_label="Writing Model"):
            pass


def test_no_configured_sign_in_raises_the_default_unavailable_text(signs):
    with pytest.raises(SignInUnavailable, match="No OpenCode Sign-in is available right now"):
        with shared_key(signs, consumer_label="Writing Model"):
            pass


def test_a_busy_removing_or_unfinished_sign_in_names_the_reason(signs, card):
    signs.begin_login(card)
    with pytest.raises(SignInUnavailable, match="sign-in is in progress"):
        with shared_key(signs, consumer_label="Writing Model"):
            pass
    signs.cancel_login(card)
    [account] = signs.accounts("opencode")
    lease = signs.lease("opencode", consumer_kind="modal_sandbox", consumer_label="Sandbox", ttl_seconds=600)
    try:
        signs.remove_account(account["id"])
        with pytest.raises(SignInUnavailable, match="being removed"):
            with shared_key(signs, consumer_label="Writing Model"):
                pass
    finally:
        lease.release()
    signs.create_account("opencode", "Unsigned")
    with pytest.raises(SignInUnavailable, match="key entered again"):
        with shared_key(signs, consumer_label="Writing Model"):
            pass


def test_a_named_selection_reads_only_that_card_and_automatic_skips_an_unusable_first(signs):
    first = signs.create_account("opencode", "First")
    first_id = first["sign_ins"][0]["id"]
    signs.set_credentials(first_id, {"key": KEY.encode("utf-8")})
    second = signs.create_account("opencode", "Second")
    second_id = second["sign_ins"][0]["id"]
    signs.set_credentials(second_id, {"key": OTHER.encode("utf-8")})

    with shared_key(signs, consumer_label="Writing Model", selection=second_id) as key:
        assert key == OTHER
    signs.mark_sign_in_required(first_id)
    with shared_key(signs, consumer_label="Writing Model") as key:
        assert key == OTHER
    with pytest.raises(SignInUnavailable, match="entered again"):
        with shared_key(signs, consumer_label="Writing Model", selection=first_id):
            pass
    assert labels(signs, first_id) == [] and labels(signs, second_id) == []


def test_read_key_returns_the_key_then_none_without_leaving_a_lease(signs, card):
    assert read_key(signs, consumer_label="Testing run claim") == KEY
    assert labels(signs, card) == []
    signs.mark_sign_in_required(card)
    assert read_key(signs, consumer_label="Testing run claim") is None


def test_a_transfer_carries_the_usable_key_and_nothing_when_none_is_usable(signs, card):
    assert carried_key(signs) == KEY
    signs.mark_sign_in_required(card)
    assert carried_key(signs) is None


def test_saving_a_key_adds_the_first_then_replaces_it_on_the_same_card(signs, usage):
    assert save_key(signs, KEY, fetch=usage) == "added"
    [card] = signs.accounts("opencode")
    assert save_key(signs, OTHER, fetch=usage) == "replaced"
    assert [c["id"] for c in signs.accounts("opencode")] == [card["id"]]
    assert stored_key(signs, card["sign_ins"][0]["id"]) == OTHER


def test_a_key_that_opencode_refuses_creates_no_card(signs, usage):
    usage.outcome = KeyRejected("rejected")
    with pytest.raises(KeyRefused):
        save_key(signs, KEY, fetch=usage)
    assert signs.accounts("opencode") == []


def test_a_removing_card_is_not_chosen_for_a_saved_key(signs, card, usage):
    signs.lease("opencode", consumer_kind="modal_sandbox", consumer_label="Sandbox", ttl_seconds=600)
    signs.remove_account(signs.accounts("opencode")[0]["id"])
    assert save_key(signs, OTHER, fetch=usage) == "added"
    assert [c["removal_pending"] for c in signs.accounts("opencode")] == [True, False]


def test_a_use_that_outlives_its_shared_lease_still_completes(tmp_path):
    clock = _Clock()
    signs = SignIns(str(tmp_path / "factory.db"), clock=clock)
    account = signs.create_account("opencode", "OpenCode")
    signs.set_credentials(account["sign_ins"][0]["id"], {"key": KEY.encode("utf-8")})

    with shared_key(signs, consumer_label="Writing Model") as key:
        assert key == KEY
        clock.advance(RUN_TTL_SECONDS + 1)  # the store drops the lease while the model call is still running

    assert signs.accounts("opencode")[0]["sign_ins"][0]["leases"] == []


def test_the_launch_env_carries_the_leased_key_and_nothing_without_a_lease(signs, card):
    lease = signs.lease("opencode", consumer_kind="modal_sandbox", consumer_label="Sandbox", ttl_seconds=600)
    assert provider_env_from_leases(ProviderLeases(leases={"opencode": [lease]})) == {"OPENCODE_GO_API_KEY": KEY}
    assert provider_env_from_leases(ProviderLeases()) == {}


def test_a_launch_secret_takes_the_leased_key_and_never_the_dotenv_key(tmp_path, signs, card):
    dotenv = tmp_path / ".env"
    dotenv.write_text("OPENCODE_GO_API_KEY=old-dotenv-key\n")
    lease = signs.lease("opencode", consumer_kind="modal_sandbox", consumer_label="Sandbox", ttl_seconds=600)

    assert build_sandbox_secrets(dotenv, leases=ProviderLeases(leases={"opencode": [lease]})).env["OPENCODE_GO_API_KEY"] == KEY
    assert "OPENCODE_GO_API_KEY" not in build_sandbox_secrets(dotenv).env
