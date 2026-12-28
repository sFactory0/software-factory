"""Login attempts and verified writes: a login publishes only after the identity rules pass; failures keep the old copy."""

import json
import sqlite3

import pytest

from sign_in_support import SYNTHETIC_FILES

pytestmark = pytest.mark.slow_sandbox

OLD_CODEX = SYNTHETIC_FILES["codex"]["auth.json"]


def _stored_codex(signs, sign_in_id):
    """The credential a consumer would receive now, read by holding and releasing a lease."""
    lease = signs.lease("codex", consumer_kind="host_refresh", consumer_label="probe",
                        selection=sign_in_id, ttl_seconds=60)
    stored = lease.files.get("auth.json")
    lease.release()
    return stored


def test_a_login_is_refused_while_the_sign_in_is_leased(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    lease = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sb", ttl_seconds=60)
    with pytest.raises(RuntimeError, match="currently in use"):
        signs.begin_login(sign_in_id)
    lease.release()
    assert signs.begin_login(sign_in_id)["status"] == "starting"


def test_a_live_attempt_is_returned_as_it_is(signs):
    account = signs.create_account("claude", "Personal")
    sign_in_id = account["sign_ins"][0]["id"]
    first = signs.begin_login(sign_in_id)
    signs.update_login(sign_in_id, first["id"], status="pending", authorization_url="https://claude.example/auth")
    again = signs.begin_login(sign_in_id)
    assert again["id"] == first["id"]
    assert again["status"] == "pending"
    assert again["authorization_url"] == "https://claude.example/auth"


def test_publish_stores_the_blobs_and_marks_the_sign_in_ready(signs):
    account = signs.create_account("codex", "Work")
    sign_in_id = account["sign_ins"][0]["id"]
    attempt = signs.begin_login(sign_in_id)
    done = signs.publish_login(sign_in_id, attempt["id"], SYNTHETIC_FILES["codex"], "ops@example.test",
                               "ops@example.test")
    assert done["status"] == "success"
    view = signs.account(account["id"])
    assert view["identity"] == "ops@example.test"
    assert view["identity_label"] == "ops@example.test"
    assert view["sign_ins"][0]["state"] == "ready"
    assert view["sign_ins"][0]["login"]["status"] == "success"
    assert view["sign_ins"][0]["eligible"] is True
    assert _stored_codex(signs, sign_in_id) == OLD_CODEX


def test_publish_needs_the_live_attempt(signs):
    account = signs.create_account("codex", "Work")
    sign_in_id = account["sign_ins"][0]["id"]
    signs.begin_login(sign_in_id)
    with pytest.raises(RuntimeError, match="no longer active"):
        signs.publish_login(sign_in_id, "not-this-attempt", SYNTHETIC_FILES["codex"], "ops@example.test")
    assert signs.account(account["id"])["sign_ins"][0]["state"] == "unsigned"


def test_a_duplicate_identity_on_another_card_is_refused_and_the_attempt_stays_open(signs, add_signed_in):
    add_signed_in("codex", identity="same@example.test", name="Existing")
    newcomer = signs.create_account("codex", "Duplicate")
    sign_in_id = newcomer["sign_ins"][0]["id"]
    attempt = signs.begin_login(sign_in_id)
    with pytest.raises(RuntimeError, match="already added"):
        signs.publish_login(sign_in_id, attempt["id"], SYNTHETIC_FILES["codex"], "same@example.test")
    assert signs.account(newcomer["id"])["sign_ins"][0]["state"] == "unsigned"
    assert signs.login_attempt(sign_in_id)["status"] == "starting"
    assert signs.fail_login(sign_in_id, attempt["id"], "Duplicate account")["status"] == "failed"


def test_a_login_for_another_account_on_an_identified_card_is_refused(signs, add_signed_in):
    account, _ = add_signed_in("codex", identity="owner@example.test")
    sign_in_id = signs.add_sign_in(account["id"])["sign_ins"][-1]["id"]
    attempt = signs.begin_login(sign_in_id)
    with pytest.raises(RuntimeError, match="different account"):
        signs.publish_login(sign_in_id, attempt["id"], SYNTHETIC_FILES["codex"], "stranger@example.test")
    view = signs.account(account["id"])
    assert view["identity"] == "owner@example.test"
    assert view["sign_ins"][-1]["state"] == "unsigned"


def test_a_login_that_cannot_confirm_the_identity_of_an_identified_card_is_refused(signs, add_signed_in):
    account, _ = add_signed_in("codex", identity="owner@example.test")
    sign_in_id = signs.add_sign_in(account["id"])["sign_ins"][-1]["id"]
    attempt = signs.begin_login(sign_in_id)
    with pytest.raises(RuntimeError, match="did not confirm"):
        signs.publish_login(sign_in_id, attempt["id"], SYNTHETIC_FILES["codex"], None)


def test_a_failed_login_keeps_the_old_credentials(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    attempt = signs.begin_login(sign_in_id)
    failed = signs.fail_login(sign_in_id, attempt["id"], "Sign-in could not complete. Retry the login.")
    assert failed["status"] == "failed"
    assert signs.eligibility("codex")[0]["eligible"] is True
    assert _stored_codex(signs, sign_in_id) == OLD_CODEX


def test_a_cancelled_login_keeps_the_old_credentials_and_says_so(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    signs.begin_login(sign_in_id)
    cancelled = signs.cancel_login(sign_in_id)
    assert cancelled["status"] == "cancelled"
    assert cancelled["detail"] == "Sign-in cancelled"
    assert _stored_codex(signs, sign_in_id) == OLD_CODEX


def test_an_expired_login_releases_its_hold_and_keeps_the_old_credentials(signs, add_signed_in, clock):
    _, sign_in_id = add_signed_in("codex")
    old = signs.begin_login(sign_in_id)
    clock.advance(901)
    expired = signs.login_attempt(sign_in_id)
    assert expired["status"] == "expired"
    assert expired["detail"] == "Login expired. Start a new login."
    with pytest.raises(RuntimeError, match="no longer active"):
        signs.publish_login(sign_in_id, old["id"], SYNTHETIC_FILES["codex"], "user@example.test")
    assert signs.eligibility("codex")[0]["eligible"] is True
    fresh = signs.begin_login(sign_in_id)
    assert fresh["id"] != old["id"]


def test_the_pkce_secret_is_readable_by_the_flow_and_never_in_a_view(signs):
    account = signs.create_account("claude", "Personal")
    sign_in_id = account["sign_ins"][0]["id"]
    attempt = signs.begin_login(sign_in_id)
    signs.set_login_secret(sign_in_id, attempt["id"], {"verifier": "synthetic-verifier-value"})
    assert signs.login_secret(sign_in_id, attempt["id"]) == {"verifier": "synthetic-verifier-value"}
    assert "synthetic-verifier-value" not in json.dumps(signs.accounts())
    assert "synthetic-verifier-value" not in json.dumps(signs.account(account["id"]))
    signs.publish_login(sign_in_id, attempt["id"], SYNTHETIC_FILES["claude"], "claude@example.test")
    with pytest.raises(RuntimeError, match="no longer active"):
        signs.login_secret(sign_in_id, attempt["id"])


def test_a_code_is_exchanged_only_from_a_pending_attempt(signs):
    account = signs.create_account("claude", "Personal")
    sign_in_id = account["sign_ins"][0]["id"]
    attempt = signs.begin_login(sign_in_id)
    with pytest.raises(RuntimeError, match="no longer available"):
        signs.claim_code_exchange(sign_in_id, attempt["id"])
    signs.update_login(sign_in_id, attempt["id"], status="pending", detail="Waiting for code")
    claimed = signs.claim_code_exchange(sign_in_id, attempt["id"])
    assert claimed["status"] == "saving"
    with pytest.raises(RuntimeError, match="no longer available"):
        signs.claim_code_exchange(sign_in_id, attempt["id"])


@pytest.mark.parametrize("changes, error", [
    ({"login_secret": "x"}, "Unsupported login attempt field"),
    ({"verifier": "x"}, "Unsupported login attempt field"),
    ({"status": "success"}, "only through publish_login"),
    ({"status": "bogus"}, "Unknown login status"),
])
def test_only_public_fields_and_known_statuses_reach_an_attempt(signs, changes, error):
    account = signs.create_account("claude", "Personal")
    sign_in_id = account["sign_ins"][0]["id"]
    attempt = signs.begin_login(sign_in_id)
    with pytest.raises(ValueError, match=error):
        signs.update_login(sign_in_id, attempt["id"], **changes)


def test_a_publish_with_bad_blobs_leaves_the_attempt_open_for_a_retry(signs):
    account = signs.create_account("codex", "Work")
    sign_in_id = account["sign_ins"][0]["id"]
    attempt = signs.begin_login(sign_in_id)
    with pytest.raises(ValueError):
        signs.publish_login(sign_in_id, attempt["id"], {"auth.json": "text"}, "ops@example.test")
    assert signs.login_attempt(sign_in_id)["status"] == "starting"
    signs.publish_login(sign_in_id, attempt["id"], SYNTHETIC_FILES["codex"], "ops@example.test")
    assert signs.account(account["id"])["sign_ins"][0]["state"] == "ready"


def test_set_credentials_is_refused_while_leased_or_logging_in(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    lease = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sb", ttl_seconds=60)
    with pytest.raises(RuntimeError, match="currently in use"):
        signs.set_credentials(sign_in_id, SYNTHETIC_FILES["codex"])
    lease.release()
    signs.begin_login(sign_in_id)
    with pytest.raises(RuntimeError, match="login is in progress"):
        signs.set_credentials(sign_in_id, SYNTHETIC_FILES["codex"])


def test_a_direct_write_sets_the_hint_and_obeys_the_identity_rules(signs):
    account = signs.create_account("opencode", "OpenCode")
    sign_in_id = account["sign_ins"][0]["id"]
    view = signs.set_credentials(sign_in_id, {"key": b"synthetic-opencode-key-0002"}, account_hint="0002")
    assert view["sign_ins"][0]["state"] == "ready"
    assert view["sign_ins"][0]["account_hint"] == "0002"
    assert "synthetic-opencode-key" not in json.dumps(view)
    lease = signs.lease("opencode", consumer_kind="modal_sandbox", consumer_label="sb", ttl_seconds=60)
    assert lease.files == {"key": b"synthetic-opencode-key-0002"}
    lease.release()


def test_a_direct_write_with_a_wrong_blob_name_is_refused(signs):
    account = signs.create_account("opencode", "OpenCode")
    with pytest.raises(ValueError, match="do not match provider"):
        signs.set_credentials(account["sign_ins"][0]["id"], {"api_key": b"x"})


def test_a_revoked_credential_keeps_its_blobs_and_asks_for_sign_in(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    view = signs.mark_sign_in_required(sign_in_id)
    assert view["sign_ins"][0]["state"] == "sign_in_required"
    assert signs.eligibility("codex")[0]["reason"] == "not_ready"
    with sqlite3.connect(signs.database.path) as db:
        stored = db.execute("SELECT credentials FROM sign_ins WHERE id=?", (sign_in_id,)).fetchone()[0]
    assert json.loads(stored) == {"auth.json": OLD_CODEX.decode("utf-8")}


def test_unknown_sign_ins_raise_key_error_for_logins(signs):
    with pytest.raises(KeyError):
        signs.begin_login("missing")
    with pytest.raises(KeyError):
        signs.login_attempt("missing")
