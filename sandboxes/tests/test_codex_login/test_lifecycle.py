"""Exercise exclusion, retries, credential preservation, and stale worker fencing."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json

import pytest

from sandbox.codex_login import _authority
from sandbox.codex_profiles import AUTH_FILE

AUTH = b'{"tokens":{"access_token":"new-access","refresh_token":"new-refresh"}}'


def test_cancelled_replacement_preserves_credentials_and_fences_late_worker(pool):
    volume = pool.volume()
    volume.files[AUTH_FILE] = b"old-session"
    attempt = pool.op("start")["attempt"]
    assert pool.op("worker_claim", attempt_id=attempt["id"])
    assert not pool.op("worker_claim", attempt_id=attempt["id"])
    pool.op("cancel", attempt_id=attempt["id"])
    assert not pool.op("publish", attempt_id=attempt["id"], auth=AUTH)
    assert volume.files[AUTH_FILE] == b"old-session"
    assert pool.op("status")["profiles"][0]["state"] == "available"


def test_concurrent_clicks_and_page_reopen_resume_one_attempt(pool):
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: pool.op("start"), range(4)))
    assert len({result["attempt"]["id"] for result in results}) == 1
    assert sum(result["dispatch"] for result in results) == 1
    result = pool.op("status")
    assert result["modal_profile"] == "one"
    assert result["environment"] == "dev"
    assert result["profiles"][0]["attempt"]["id"] == results[0]["attempt"]["id"]


def test_expired_worker_cannot_publish_or_cancel_a_successor(pool, monkeypatch):
    attempt = pool.op("start")["attempt"]
    future = _authority.now() + timedelta(minutes=16)
    monkeypatch.setattr(_authority, "now", lambda: future)
    assert pool.op("poll", attempt_id=attempt["id"])["status"] == "expired"
    new = pool.op("start")["attempt"]
    with pytest.raises(ValueError, match="current"):
        pool.op("publish", attempt_id=attempt["id"], auth=AUTH)
    assert pool.op("poll", attempt_id=new["id"])["status"] == "starting"
    assert AUTH_FILE not in pool.volume().files


def test_sandbox_allocator_obeys_login_reservations_and_never_uses_b(pool):
    pool.op("start", label="A")
    pool.op("start", label="C")
    assert pool.op("reserve_sandbox", name="new", app="repo") is None
    assert pool.op("status")["profiles"][1]["state"] == "available"
    pool.op("cancel", label="A", attempt_id=pool.op("status")["profiles"][0]["attempt"]["id"])
    selected = pool.op("reserve_sandbox", name="new", app="repo")
    assert selected["label"] == "A"
    assert json.loads(pool.volume().files["/owner.json"])["name"] == "new"
    with pytest.raises(ValueError, match="unavailable"):
        pool.op("start", label="A")


def test_quota_and_login_exclude_each_other_and_fence_writeback(pool, monkeypatch):
    token = pool.op("quota_claim", label="B")["token"]
    with pytest.raises(ValueError, match="unavailable"):
        pool.op("start", label="B")
    pool.op("quota_publish", label="B", token=token, auth=AUTH)
    assert pool.volume("B").files[AUTH_FILE] == AUTH
    future = _authority.now() + timedelta(minutes=13)
    monkeypatch.setattr(_authority, "now", lambda: future)
    pool.op("start", label="B")
    with pytest.raises(ValueError, match="reservation"):
        pool.op("quota_publish", label="B", token=token, auth=b"late")
    with pytest.raises(ValueError, match="unavailable"):
        pool.op("quota_claim", label="B")
    assert pool.volume("B").files[AUTH_FILE] == AUTH


def test_success_is_persisted_with_identity_but_without_credentials_in_state(pool):
    attempt = pool.op("start")["attempt"]
    pool.op("device", attempt_id=attempt["id"], verification_url="https://auth.openai.com/codex/device", user_code="1234")
    assert pool.op("publish", attempt_id=attempt["id"], auth=AUTH, account="alice@example.test")
    result = pool.op("status")["profiles"][0]
    assert result["saved_login"]
    assert result["account"] == "alice@example.test"
    assert result["attempt"]["status"] == "succeeded"
    assert result["attempt"]["user_code"] is None
    assert "new-access" not in json.dumps(result)
    assert all("new-access" not in file.read_text() for file in pool.store.root_dir.rglob("*.json"))


def test_workspace_environment_and_testing_scopes_are_independent(pool):
    ids = {pool.op("start", scope=scope)["attempt"]["id"] for scope in (
        {"profile": "one"}, {"profile": "two"}, {"profile": "one", "testing": True})}
    assert len(ids) == 3
    assert {key[1] for key in pool.volumes} == {"dev", "prod"}
    assert any(key[2] == "test-profiles-a" for key in pool.volumes)
    with pytest.raises(ValueError, match="Choose"):
        pool.op("start", scope={"profile": "all"})


def test_failed_provider_login_keeps_existing_saved_login(pool):
    pool.volume().files[AUTH_FILE] = b"old-session"
    attempt = pool.op("start")["attempt"]
    pool.op("fail", attempt_id=attempt["id"])
    assert pool.volume().files[AUTH_FILE] == b"old-session"
    assert pool.op("status")["profiles"][0]["attempt"]["status"] == "failed"


def test_ambiguous_upload_remains_reserved_until_saved_digest_is_confirmed(pool):
    attempt = pool.op("start")["attempt"]
    volume = pool.volume()
    volume.upload_error = True
    assert not pool.op("publish", attempt_id=attempt["id"], auth=AUTH, account="alice@example.test")
    row = pool.op("status")["profiles"][0]
    assert row["state"] == "login"
    assert row["attempt"]["status"] == "unknown"
    with pytest.raises(ValueError, match="unavailable"):
        pool.op("start")
    volume.files[AUTH_FILE] = AUTH  # The upload completed, but its response was lost.
    row = pool.op("status")["profiles"][0]
    assert row["attempt"]["status"] == "succeeded"
    assert row["state"] == "available"


@pytest.mark.parametrize("url", ["javascript:alert(1)", "https://attacker.test/device", "https://x@auth.openai.com/device"])
def test_untrusted_device_urls_are_not_published(pool, url):
    attempt = pool.op("start")["attempt"]
    with pytest.raises(ValueError, match="URL"):
        pool.op("device", attempt_id=attempt["id"], verification_url=url, user_code="1234")


def test_default_and_explicit_active_profile_resume_the_same_attempt(pool):
    attempt = pool.op("start")["attempt"]
    resumed = pool.op("start", scope={"profile": "one"})["attempt"]
    assert resumed["id"] == attempt["id"]
    assert pool.op("cancel", scope={"profile": "one"}, attempt_id=attempt["id"])["status"] == "cancelled"


def test_unknown_quota_save_cannot_release_b_into_a_new_login(pool):
    volume = pool.volume("B")
    volume.upload_error = True
    token = pool.op("quota_claim", label="B")["token"]
    with pytest.raises(ValueError, match="uncertain"):
        pool.op("quota_publish", label="B", token=token, auth=AUTH)
    assert not pool.op("quota_release", label="B", token=token)
    with pytest.raises(ValueError, match="unavailable"):
        pool.op("start", label="B")
    volume.files[AUTH_FILE] = AUTH
    assert pool.op("status")["profiles"][1]["state"] == "available"
    assert pool.op("start", label="B")["dispatch"]


def test_status_poll_and_cancel_do_not_need_provider_or_volume_access(pool, monkeypatch):
    attempt = pool.op("start")["attempt"]
    def offline(*args, **kwargs):
        raise OSError("Modal temporarily unavailable")
    monkeypatch.setattr(_authority, "list_profiles", offline)
    assert pool.op("poll", attempt_id=attempt["id"])["status"] == "starting"
    assert pool.op("cancel", attempt_id=attempt["id"])["status"] == "cancelled"
