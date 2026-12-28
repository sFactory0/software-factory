"""The Writing Model's lease seam: actionable reasons, save-back of rotated blobs, and holding an uncertain copy."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.quotas._models import QuotaError
from sandbox.sign_ins import SignIns
from sandbox.writing_model import _leases
from sandbox.writing_model._catalog import writing_model_options

pytestmark = pytest.mark.slow_sandbox

CODEX_FILES = {"auth.json": b'{"tokens":{"access_token":"synthetic-codex"}}'}
ROTATED = b'{"tokens":{"access_token":"rotated-codex"}}'


@pytest.fixture
def store(tmp_path):
    return FactoryStateStore(root_dir=tmp_path)


def seed(store, provider, files, name="Work"):
    signs = SignIns(store.database)
    card = signs.create_account(provider, name)
    sign_in_id = card["sign_ins"][0]["id"]
    signs.set_credentials(sign_in_id, files, identity="user@example.invalid")
    return signs, sign_in_id, card["id"]


def stored_blob(store, sign_in_id: str) -> tuple[str, int]:
    with store.database.read() as conn:
        row = conn.execute("SELECT credentials, version FROM sign_ins WHERE id=?", (sign_in_id,)).fetchone()
    return json.loads(row["credentials"])["auth.json"], row["version"]


@pytest.mark.parametrize("reason, expected", [
    ("none_configured", "no Codex sign-in is configured; add one under Settings → Providers"),
    ("all_in_use", "every Codex sign-in is in use by another run; retry later"),
    ("login_in_progress", "a Codex sign-in is being signed in; retry when it finishes"),
    ("unknown_held", "a Codex sign-in is held after an unconfirmed stop; recover it under Settings → Providers"),
    ("not_ready", "no Codex sign-in is ready; sign in again under Settings → Providers"),
    ("removal_pending", "Codex sign-ins are being removed; add one under Settings → Providers"),
    ("something-new", "no Codex sign-in is ready; sign in again under Settings → Providers"),
])
def test_unavailable_text_for_every_lease_reason(reason, expected):
    assert _leases.unavailable_text("codex", reason) == expected


def test_reason_of_prefers_the_most_useful_reason_present():
    assert _leases.reason_of([]) == "none_configured"
    assert _leases.reason_of([{"reason": "not_ready"}]) == "not_ready"
    assert _leases.reason_of([{"reason": "not_ready"}, {"reason": "login_in_progress"}]) == "login_in_progress"
    assert _leases.reason_of([{"reason": "removal_pending"}, {"reason": "all_in_use"}]) == "all_in_use"
    assert _leases.reason_of([{"reason": "unknown_held"}, {"reason": "not_ready"}]) == "unknown_held"


def test_a_call_that_rotates_its_blob_saves_it_through_the_lease_and_releases(store):
    signs, sign_in_id, account_id = seed(store, "codex", CODEX_FILES)
    seen = []

    @contextmanager
    def open_lease(lease, read_back):
        seen.append(lease.files["auth.json"])
        read_back.capture(lambda: {"auth.json": ROTATED})
        yield SimpleNamespace()

    with _leases.writing_call(store, "codex", open_lease):
        pass

    assert seen == [CODEX_FILES["auth.json"]]
    assert stored_blob(store, sign_in_id) == (ROTATED.decode("utf-8"), 2)
    assert signs.account(account_id)["sign_ins"][0]["leases"] == []


def test_an_exception_in_the_call_still_saves_a_rotation_and_releases_the_lease(store):
    signs, sign_in_id, account_id = seed(store, "codex", CODEX_FILES)

    @contextmanager
    def open_lease(lease, read_back):
        read_back.capture(lambda: {"auth.json": ROTATED})
        yield SimpleNamespace()

    with pytest.raises(RuntimeError, match="model failed"):
        with _leases.writing_call(store, "codex", open_lease):
            raise RuntimeError("model failed")

    assert stored_blob(store, sign_in_id)[0] == ROTATED.decode("utf-8")
    assert signs.account(account_id)["sign_ins"][0]["leases"] == []


def test_a_call_whose_read_back_cannot_be_confirmed_holds_an_exclusive_sign_in(store, caplog):
    signs, sign_in_id, account_id = seed(store, "codex", CODEX_FILES)

    def broken():
        raise OSError("temporary copy disappeared")

    @contextmanager
    def open_lease(lease, read_back):
        yield SimpleNamespace()
        read_back.capture(broken)

    with caplog.at_level("WARNING"):
        with _leases.writing_call(store, "codex", open_lease):
            pass

    view = signs.account(account_id)["sign_ins"][0]
    assert view["state"] == "unknown" and view["leases"][0]["state"] == "held"
    assert stored_blob(store, sign_in_id)[0] == CODEX_FILES["auth.json"].decode("utf-8")
    assert "Writing Model call left its Codex Sign-in held" in caplog.text


def test_no_eligible_sign_in_raises_the_actionable_quota_error(store):
    with pytest.raises(QuotaError, match="no Codex sign-in is configured"):
        with _leases.writing_call(store, "codex", lambda lease, read_back: None):
            pass


def test_antigravity_is_always_offered_and_its_readiness_tracks_eligibility(store):
    [option] = writing_model_options({}, store)
    assert (option.provider, option.issues_ready) == ("antigravity", False)
    assert option.issues_detail == "No Antigravity sign-in is configured; add one under Settings → Providers"

    signs = SignIns(store.database)
    card = signs.create_account("antigravity", "Google")
    sign_in_id = card["sign_ins"][0]["id"]
    blob = json.dumps({"access_token": "synthetic-access", "refresh_token": "synthetic-refresh",
                       "expires_at": 9_999_999_999, "client_id": "synthetic-client",
                       "client_secret": "synthetic-secret"}).encode("utf-8")
    signs.set_credentials(sign_in_id, {"credentials.json": blob}, identity="google-sub")
    [ready] = writing_model_options({}, store)
    assert ready.issues_ready is True and ready.issues_detail == "Antigravity sign-in is ready"

    signs.mark_sign_in_required(sign_in_id)
    [stale] = writing_model_options({}, store)
    assert stale.issues_ready is False
    assert stale.issues_detail == "No Antigravity sign-in is ready; sign in again under Settings → Providers"
