"""Import: each item is verified on its own, a failure stores nothing for it and touches nothing else."""

import json

import pytest

from ct_support import (EVERY_SECRET, FAST_CRYPTO, GITHUB, KeyRejected, MODAL_ID, MODAL_SECRET, OPENCODE, MODAL_ID,
                        PASSPHRASE, REAL_CRYPTO, Rejected, TEST_TOKEN, Unavailable)
from sandbox import age_passphrase as age
from sandbox.antigravity._transfer import carried
from sandbox.credentials_transfer import InvalidTransfer
from sandbox.host_config import ModalProfiles
from sandbox.opencode import SubscriptionRequired, stored_key


def outcomes(result) -> dict:
    return {(row["kind"], row["label"]): row["outcome"] for row in result["items"]}


def antigravity_rows(host) -> list:
    """Each ready Antigravity Sign-in on the host as (name, Google subject, refresh token)."""
    return [(row["name"], row["subject"], row["refresh_token"]) for row in carried(host.signs)]


def stored_everything(host) -> dict:
    return {
        "modal": {e.name: (e.token_id, e.token_secret, e.environment, e.default) for e in host.modal.entries()},
        "github": host.config.resolve("github_token_test"), "test": host.config.resolve("test_token"),
        "opencode": stored_key(host.signs),
        "antigravity": antigravity_rows(host),
    }


def test_round_trip_restores_every_item_on_a_fresh_factory(source, target):
    file = source.transfer(REAL_CRYPTO).export_file(PASSPHRASE)
    result = target.transfer(REAL_CRYPTO).import_file(file, PASSPHRASE)
    assert set(outcomes(result).values()) == {"added"}
    assert stored_everything(target) == stored_everything(source)
    # The source's default is the target's default, not whichever profile arrived first.
    assert target.modal.default_name() == "side"


def test_a_wrong_passphrase_fails_and_stores_nothing(shared_export, target):
    file = shared_export
    with pytest.raises(age.NotDecryptable):
        target.transfer(REAL_CRYPTO).import_file(file, "not the passphrase at all")
    assert stored_everything(target) == {"modal": {}, "github": None, "test": None, "opencode": None, "antigravity": []}
    # Nothing was even asked of Modal, GitHub, or OpenCode.
    assert not (target.modal_script.calls or target.script.calls or target.opencode_script.calls)


def test_a_plain_file_is_refused_not_imported(target):
    plain = json.dumps({"kind": "software-factory-credentials-transfer", "schema_version": 1, "items": []}).encode()
    with pytest.raises(age.NotAnAgeFile):
        target.transfer(REAL_CRYPTO).import_file(plain, PASSPHRASE)


def test_each_item_is_verified_and_a_failure_stores_nothing_for_that_item_only(source, target):
    target.modal_script.outcomes[MODAL_ID] = Rejected("Modal rejected this token ID and secret.")
    target.script.outcomes[GITHUB] = Unavailable("GitHub could not be reached, so this token was not checked. Try again.")
    target.opencode_script.outcomes[OPENCODE] = SubscriptionRequired("OpenCode Go subscription required.")
    result = target.transfer().import_file(source.transfer().export_file(PASSPHRASE), PASSPHRASE)
    got = outcomes(result)
    assert got[("Modal Profile", "work")] == "failed" and got[("Modal Profile", "side")] == "added"
    assert got[("Connection", "GitHub token")] == "failed" and got[("Connection", "Test token")] == "added"
    assert got[("OpenCode Sign-in", "OpenCode Sign-in")] == "failed"
    assert got[("Antigravity Sign-in", "Personal")] == "added"
    now = stored_everything(target)
    assert list(now["modal"]) == ["side"] and now["github"] is None and now["opencode"] is None
    assert now["test"] == TEST_TOKEN and len(now["antigravity"]) == 1
    details = {row["label"]: row["detail"] for row in result["items"]}
    assert details["work"] == "Modal rejected this token ID and secret."
    assert details["GitHub token"].startswith("GitHub could not be reached")
    assert details["OpenCode Sign-in"] == "The key has no active OpenCode Go subscription."


def test_opencode_rejection_and_unreachable_have_their_own_text(source, target):
    for error, text in [(KeyRejected("x"), "OpenCode rejected the API key."), (OSError("boom " + OPENCODE), None)]:
        target.opencode_script.outcomes[OPENCODE] = error
        result = target.transfer().import_file(source.transfer().export_file(PASSPHRASE), PASSPHRASE)
        row = next(r for r in result["items"] if r["kind"] == "OpenCode Sign-in")
        assert row["outcome"] == "failed" and OPENCODE not in json.dumps(result)
        if text:
            assert row["detail"] == text
        else:
            assert row["detail"] == "This item could not be imported."


def test_a_verifier_message_that_carries_the_secret_is_dropped(source, target):
    target.modal_script.outcomes[MODAL_ID] = Rejected(f"bad pair {MODAL_ID} {MODAL_SECRET}")
    result = target.transfer().import_file(source.transfer().export_file(PASSPHRASE), PASSPHRASE)
    text = json.dumps(result)
    assert MODAL_ID not in text and MODAL_SECRET not in text
    assert next(r for r in result["items"] if r["label"] == "work")["detail"] == "The credentials were refused."


def test_no_response_carries_any_credential(source, target):
    result = target.transfer().import_file(source.transfer().export_file(PASSPHRASE), PASSPHRASE)
    text = json.dumps(result)
    for secret in EVERY_SECRET:
        assert secret not in text


def test_items_already_here_are_unchanged_replaced_or_left_alone(source, target):
    file = source.transfer().export_file(PASSPHRASE)
    target.transfer().import_file(file, PASSPHRASE)
    again = target.transfer().import_file(file, PASSPHRASE)
    got = outcomes(again)
    assert set(v for k, v in got.items() if k[0] != "Antigravity Sign-in") == {"unchanged"}
    # A Sign-in that is already here is never overwritten: its refresh token on this Factory may be the newer one.
    assert got[("Antigravity Sign-in", "Personal")] == "skipped"
    assert len(target.signs.accounts("antigravity")) == 1
    assert target.script.calls.count((GITHUB,)) == 1  # the second import did not ask GitHub again

    source.config.save("github_token_test", "ghp_rotated0123456789abcdefghijklmnopqrs")
    source.modal.update_token("work", "ak-rotated-id-000000000a1", "as-rotated-secret-00000b2c3")
    changed = outcomes(target.transfer().import_file(source.transfer().export_file(PASSPHRASE), PASSPHRASE))
    assert changed[("Connection", "GitHub token")] == "replaced" and changed[("Modal Profile", "work")] == "replaced"
    assert target.config.resolve("github_token_test") == "ghp_rotated0123456789abcdefghijklmnopqrs"


def test_a_replacement_that_fails_verification_keeps_the_stored_credential(source, target):
    target.transfer().import_file(source.transfer().export_file(PASSPHRASE), PASSPHRASE)
    source.config.save("github_token_test", "ghp_rotated0123456789abcdefghijklmnopqrs")
    target.script.outcomes["ghp_rotated0123456789abcdefghijklmnopqrs"] = Rejected("GitHub rejected this token. Check that it is correct and has not expired or been revoked.")
    result = target.transfer().import_file(source.transfer().export_file(PASSPHRASE), PASSPHRASE)
    assert outcomes(result)[("Connection", "GitHub token")] == "failed"
    assert target.config.resolve("github_token_test") == GITHUB


def test_antigravity_is_moved_so_the_import_warns(source, target):
    file = source.transfer().export_file(PASSPHRASE)
    first = target.transfer().import_file(file, PASSPHRASE)
    assert len(first["warnings"]) == 1 and "moved, not copied" in first["warnings"][0] and "remove" in first["warnings"][0]
    assert target.transfer().import_file(file, PASSPHRASE)["warnings"] == []  # nothing was moved the second time
    [card] = target.signs.accounts("antigravity")
    assert card["identity"] == "google-sub" and card["sign_ins"][0]["state"] == "ready"
    lease = target.signs.lease("antigravity", consumer_kind="host_refresh", consumer_label="Test", ttl_seconds=60)
    try:
        assert json.loads(lease.files["credentials.json"])["access_token"] == ""  # no access token travels
    finally:
        lease.release()


def test_an_antigravity_sign_in_with_the_same_google_account_is_not_duplicated(source, target):
    target.add_antigravity(name="Other name", subject="google-sub")
    result = target.transfer().import_file(source.transfer().export_file(PASSPHRASE), PASSPHRASE)
    assert outcomes(result)[("Antigravity Sign-in", "Personal")] == "skipped"
    assert len(target.signs.accounts("antigravity")) == 1


def test_the_file_may_carry_items_this_factory_cannot_use(target, keys):
    items = [
        {"type": "connection", "key": "nonexistent_key", "value": "v" * 20},
        {"type": "connection", "key": "git_name", "value": "Ada"},  # a setting is never written through a transfer
        {"type": "teleporter", "name": "x"},
        {"type": "modal_profile", "name": "work"},  # incomplete
        "not an object",
        {"type": "connection", "key": "test_token", "value": TEST_TOKEN},
    ]
    document = {"kind": "software-factory-credentials-transfer", "schema_version": 1, "items": items}
    file = FAST_CRYPTO.encrypt(json.dumps(document).encode(), PASSPHRASE)
    result = target.transfer().import_file(file, PASSPHRASE)
    assert [row["outcome"] for row in result["items"]] == ["skipped", "skipped", "skipped", "failed", "skipped", "added"]
    assert target.config.resolve("git_name") is None and target.config.resolve("test_token") == TEST_TOKEN
    assert "v" * 20 not in json.dumps(result)


@pytest.mark.parametrize("document", [
    {"kind": "something-else", "schema_version": 1, "items": []},
    {"kind": "software-factory-credentials-transfer", "schema_version": 2, "items": []},
    {"kind": "software-factory-credentials-transfer", "schema_version": True, "items": []},
    {"kind": "software-factory-credentials-transfer", "schema_version": 1, "items": "no"},
    {"kind": "software-factory-credentials-transfer", "schema_version": 1, "items": [{}] * 201},
    [],
])
def test_a_file_that_is_not_a_readable_transfer_stores_nothing(target, document):
    file = FAST_CRYPTO.encrypt(json.dumps(document).encode(), PASSPHRASE)
    with pytest.raises(InvalidTransfer):
        target.transfer().import_file(file, PASSPHRASE)
    assert stored_everything(target)["github"] is None


def test_bad_json_inside_the_envelope_is_not_a_transfer(target):
    # The JSON check is application behavior, so an opaque envelope stands in for the real one; real envelopes are covered above.
    with pytest.raises(InvalidTransfer):
        target.transfer().import_file(FAST_CRYPTO.encrypt(b"\xff not json", PASSPHRASE), PASSPHRASE)


def test_a_store_refusal_is_reported_by_its_fixed_text_and_never_leaks_the_secret(source, target, monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError("This Provider account is already added")

    monkeypatch.setattr(target.signs, "set_credentials", refuse)
    result = target.transfer().import_file(source.transfer().export_file(PASSPHRASE), PASSPHRASE)
    row = next(r for r in result["items"] if r["kind"] == "Antigravity Sign-in")
    assert (row["outcome"], row["detail"]) == ("failed", "This Provider account is already added")
    assert target.signs.accounts("antigravity") == []


def test_a_refusal_message_that_carries_a_secret_is_dropped(source, target, monkeypatch):
    from sandbox.antigravity import _transfer

    def refuse(signs, **kwargs):
        raise RuntimeError(f"busy with {kwargs['refresh_token']}")

    monkeypatch.setattr(_transfer, "add_transferred", refuse)
    result = target.transfer().import_file(source.transfer().export_file(PASSPHRASE), PASSPHRASE)
    row = next(r for r in result["items"] if r["kind"] == "Antigravity Sign-in")
    assert (row["outcome"], row["detail"]) == ("failed", "The value was refused.")
    assert "agy-refresh-0123456789abcdef" not in json.dumps(result)
