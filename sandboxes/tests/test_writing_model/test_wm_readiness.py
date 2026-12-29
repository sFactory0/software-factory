"""The Writing Model catalog's Provider readiness: actionable reasons and eligible Sign-ins."""

import json

import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.sign_ins import SignIns
from sandbox.writing_model import _catalog
from sandbox.writing_model._catalog import writing_model_options

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def store(tmp_path):
    return FactoryStateStore(root_dir=tmp_path)


@pytest.mark.parametrize("reason, expected", [
    ("none_configured", "no Codex sign-in is configured; add one under Settings → Providers"),
    ("all_in_use", "every Codex sign-in is in use by another run; retry later"),
    ("login_in_progress", "a Codex sign-in is being signed in; retry when it finishes"),
    ("unknown_held", "a Codex sign-in is held after an unconfirmed stop; recover it under Settings → Providers"),
    ("not_ready", "no Codex sign-in is ready; sign in again under Settings → Providers"),
    ("removal_pending", "Codex sign-ins are being removed; add one under Settings → Providers"),
    ("something-new", "no Codex sign-in is ready; sign in again under Settings → Providers"),
])
def test_unavailable_text_for_every_provider_reason(reason, expected):
    assert _catalog.unavailable_text("codex", reason) == expected


def test_reason_of_prefers_the_most_useful_reason_present():
    assert _catalog.reason_of([]) == "none_configured"
    assert _catalog.reason_of([{"reason": "not_ready"}]) == "not_ready"
    assert _catalog.reason_of([{"reason": "not_ready"}, {"reason": "login_in_progress"}]) == "login_in_progress"
    assert _catalog.reason_of([{"reason": "removal_pending"}, {"reason": "all_in_use"}]) == "all_in_use"
    assert _catalog.reason_of([{"reason": "unknown_held"}, {"reason": "not_ready"}]) == "unknown_held"


def test_antigravity_is_always_offered_and_its_readiness_tracks_eligibility(store):
    [option] = writing_model_options({}, store)
    assert (option.provider, option.provider_ready) == ("antigravity", False)
    assert option.provider_detail == "No Antigravity sign-in is configured; add one under Settings → Providers"

    signs = SignIns(store.database)
    card = signs.create_account("antigravity", "Google")
    sign_in_id = card["sign_ins"][0]["id"]
    blob = json.dumps({"access_token": "synthetic-access", "refresh_token": "synthetic-refresh",
                       "expires_at": 9_999_999_999, "client_id": "synthetic-client",
                       "client_secret": "synthetic-secret"}).encode("utf-8")
    signs.set_credentials(sign_in_id, {"credentials.json": blob}, identity="google-sub")
    [ready] = writing_model_options({}, store)
    assert ready.provider_ready is True and ready.provider_detail == "Antigravity sign-in is ready"

    signs.mark_sign_in_required(sign_in_id)
    [stale] = writing_model_options({}, store)
    assert stale.provider_ready is False
    assert stale.provider_detail == "No Antigravity sign-in is ready; sign in again under Settings → Providers"
