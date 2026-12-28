"""Quota Refresher leases on the unified Sign-in store: one lease per card, saves before release, holds when unsure."""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from quota_support import antigravity_blob, lease_kinds, seed_card, sign_in_ids, stored_files, synthetic_blobs
from sandbox.quotas import _antigravity, _claude, _codex, _leases, _runner
from sandbox.quotas._antigravity import LeasedCredentials
from sandbox.quotas._models import QuotaError, QuotaNumbers, Window
from sandbox.sign_ins import Lease, NoSignInAvailable

pytestmark = pytest.mark.slow_sandbox

# Captured before the scripted fixture swaps the classes out, for the tests that run the real provider code.
REAL_ANTIGRAVITY_PROFILE = _antigravity.AntigravityProfile
REAL_CLAUDE_PROFILE = _claude.ClaudeQuotaProfile
NUMBERS = QuotaNumbers(five_hour=Window(remaining_pct=100), weekly=Window(remaining_pct=50))
ROTATED_CODEX = b'{"tokens":{"access_token":"rotated-codex","refresh_token":"rotated-refresh"}}'


def run_check(store):
    """A check-only run, so no test reaches the ping path unless it says so."""
    return _runner.execute_refresh(store, store.claim_quota_run("check"))


def codex_home(scripted):
    return scripted.constructed("codex")[-1][0]


def rotate_codex_home(scripted, content=ROTATED_CODEX):
    codex_home(scripted).joinpath("auth.json").write_bytes(content)


def test_each_card_takes_one_lease_on_its_first_eligible_sign_in(store, signs, scripted, monkeypatch):
    first = seed_card(signs, "codex", "Work", identity="work@example.test", sign_ins=2)
    second = seed_card(signs, "codex", "Home", identity="home@example.test", sign_ins=2)
    requested = []
    take_lease = signs.lease

    def spy(provider, **kwargs):
        requested.append((kwargs["consumer_kind"], kwargs["selection"], kwargs["ttl_seconds"]))
        return take_lease(provider, **kwargs)

    monkeypatch.setattr(signs, "lease", spy)
    state = run_check(store)
    assert requested == [
        ("quota_refresher", sign_in_ids(signs, first)[0], 12 * 60),
        ("quota_refresher", sign_in_ids(signs, second)[0], 12 * 60),
    ]
    assert len(scripted.constructed("codex")) == 2
    assert [row.display_name for row in state.profiles] == ["Work", "Home"]
    assert all(sign_in["leases"] == [] for card in (first, second) for sign_in in signs.account(card)["sign_ins"])


def test_a_card_whose_only_sign_in_a_sandbox_holds_is_skipped_and_the_log_names_the_card(store, signs, scripted, caplog):
    card = seed_card(signs, "codex", "Work", identity="work@example.test")
    sign_in = sign_in_ids(signs, card)[0]
    sandbox_lease = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="Sandbox A",
                                selection=sign_in, ttl_seconds=3600)
    with caplog.at_level(logging.INFO, logger="sandbox.quotas._runner"):
        state = run_check(store)
    row = state.profiles[0]
    assert (row.provider, row.display_name, row.action, row.skip_reason, row.error) == (
        "codex", "Work", "skipped", "all_in_use", None)
    assert scripted.constructed("codex") == []  # The held Sign-in was never opened, so it cannot be refreshed.
    assert lease_kinds(signs, sign_in, card) == [("modal_sandbox", "active")]
    assert "Quota Refresher skipped Codex account Work: no eligible Sign-in (all_in_use)" in caplog.text
    assert state.last_run.status == "partial"
    sandbox_lease.release()


def test_a_card_with_a_sign_in_in_a_login_attempt_is_skipped_for_that_reason(store, signs, scripted):
    card = seed_card(signs, "codex", "Work", identity="work@example.test")
    signs.begin_login(sign_in_ids(signs, card)[0])
    row = run_check(store).profiles[0]
    assert (row.action, row.skip_reason) == ("skipped", "login_in_progress")
    assert scripted.constructed("codex") == []


def test_a_card_with_no_saved_credentials_is_skipped_as_not_ready(store, signs, scripted):
    signs.create_account("codex", "Work")
    row = run_check(store).profiles[0]
    assert (row.display_name, row.action, row.skip_reason) == ("Work", "skipped", "not_ready")
    assert scripted.constructed("codex") == []


def test_rotated_credentials_are_saved_before_the_lease_is_released(store, signs, scripted, monkeypatch):
    card = seed_card(signs, "codex", "Work", identity="work@example.test")
    sign_in = sign_in_ids(signs, card)[0]
    stored_at_release = []
    release = Lease.release

    def record_then_release(self):
        stored_at_release.append(stored_files(signs, self.sign_in_id)["auth.json"])
        return release(self)

    monkeypatch.setattr(Lease, "release", record_then_release)
    scripted.mocks["codex"].fetch_numbers.side_effect = lambda: (rotate_codex_home(scripted), NUMBERS)[1]
    state = run_check(store)
    assert stored_at_release == [ROTATED_CODEX]
    assert stored_files(signs, sign_in)["auth.json"] == ROTATED_CODEX
    assert state.profiles[0].error is None
    assert lease_kinds(signs, sign_in, card) == []


def test_credentials_rotated_before_a_failed_check_are_still_saved_and_the_lease_ends(store, signs, scripted):
    card = seed_card(signs, "codex", "Work", identity="work@example.test")
    sign_in = sign_in_ids(signs, card)[0]

    def rotate_then_fail():
        rotate_codex_home(scripted)
        raise QuotaError("Codex quota RPC timed out")

    scripted.mocks["codex"].fetch_numbers.side_effect = rotate_then_fail
    row = run_check(store).profiles[0]
    assert (row.action, row.error) == ("error", "Codex quota RPC timed out")
    assert stored_files(signs, sign_in)["auth.json"] == ROTATED_CODEX
    assert lease_kinds(signs, sign_in, card) == []


def test_a_rejected_save_holds_the_sign_in_and_the_row_says_so(store, signs, scripted, monkeypatch):
    card = seed_card(signs, "codex", "Work", identity="work@example.test")
    sign_in = sign_in_ids(signs, card)[0]

    def refuse(self, files):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(Lease, "save", refuse)
    scripted.mocks["codex"].fetch_numbers.side_effect = lambda: (rotate_codex_home(scripted), NUMBERS)[1]
    row = run_check(store).profiles[0]
    assert (row.action, row.error) == ("error", _leases.SAVE_FAILED)
    assert signs.sign_in(sign_in)["state"] == "unknown"
    assert lease_kinds(signs, sign_in, card) == [("quota_refresher", "held")]
    with pytest.raises(NoSignInAvailable) as blocked:
        signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="Sandbox A", selection=sign_in, ttl_seconds=60)
    assert blocked.value.reason == "unknown_held"


def test_an_auth_file_that_cannot_be_read_back_holds_the_sign_in(store, signs, scripted):
    card = seed_card(signs, "codex", "Work", identity="work@example.test")
    sign_in = sign_in_ids(signs, card)[0]

    def delete_auth():
        codex_home(scripted).joinpath("auth.json").unlink()
        return NUMBERS

    scripted.mocks["codex"].fetch_numbers.side_effect = delete_auth
    row = run_check(store).profiles[0]
    assert (row.action, row.error) == ("error", _leases.READ_FAILED)
    assert signs.sign_in(sign_in)["state"] == "unknown"
    assert lease_kinds(signs, sign_in, card) == [("quota_refresher", "held")]


def test_a_lease_that_expires_during_the_check_is_held_and_its_release_is_refused(store, signs, scripted, sign_clock):
    card = seed_card(signs, "codex", "Work", identity="work@example.test")
    sign_in = sign_in_ids(signs, card)[0]

    def run_past_the_time_limit():
        sign_clock.advance(13 * 60)  # The refresher's lease lasts 12 minutes.
        return NUMBERS

    scripted.mocks["codex"].fetch_numbers.side_effect = run_past_the_time_limit
    row = run_check(store).profiles[0]
    assert (row.action, row.error) == ("error", _leases.RELEASE_FAILED)
    assert signs.sign_in(sign_in)["state"] == "unknown"


def test_a_shared_sign_in_is_leased_alongside_a_sandbox_that_also_holds_it(store, signs, scripted):
    card = seed_card(signs, "antigravity", "custom")
    sign_in = sign_in_ids(signs, card)[0]
    sandbox_lease = signs.lease("antigravity", consumer_kind="modal_sandbox", consumer_label="Sandbox A",
                                selection=sign_in, ttl_seconds=3600)
    seen = []

    def check():
        seen.append(lease_kinds(signs, sign_in, card))
        return NUMBERS

    scripted.mocks["antigravity"].fetch_numbers.side_effect = check
    row = run_check(store).profiles[0]
    assert (row.action, row.error, row.sign_in_name) == ("check_only", None, "Sign-in")
    assert seen == [[("modal_sandbox", "active"), ("quota_refresher", "active")]]
    assert lease_kinds(signs, sign_in, card) == [("modal_sandbox", "active")]
    sandbox_lease.release()


def test_an_expired_antigravity_access_token_is_refreshed_and_the_new_token_is_saved_back(store, signs, monkeypatch):
    monkeypatch.setattr(_antigravity, "AntigravityProfile", REAL_ANTIGRAVITY_PROFILE)
    card = seed_card(signs, "antigravity", "custom", files={"credentials.json": antigravity_blob(expires_at=0)})
    sign_in = sign_in_ids(signs, card)[0]
    summary = {"groups": [{"displayName": "Gemini models", "buckets": [
        {"bucketId": "gemini-5h", "remainingFraction": 1.0},
        {"bucketId": "gemini-weekly", "remainingFraction": 0.5, "resetTime": "2026-12-01T00:00:00Z"},
    ]}]}

    def scripted_post(client, url, **kwargs):
        request = httpx.Request("POST", url)
        if str(url) == _antigravity.TOKEN_URL:
            return httpx.Response(200, json={"access_token": "fresh-access", "expires_in": 3600}, request=request)
        return httpx.Response(200, json=summary, request=request)

    monkeypatch.setattr(httpx.Client, "post", scripted_post)
    row = run_check(store).profiles[0]
    assert (row.action, row.error, row.quota.five_hour.remaining_pct) == ("check_only", None, 100)
    saved = json.loads(stored_files(signs, sign_in)["credentials.json"])
    assert saved["access_token"] == "fresh-access"
    assert saved["refresh_token"] == "synthetic-refresh"
    assert saved["expires_at"] > 0
    assert lease_kinds(signs, sign_in, card) == []


def test_an_unreadable_shared_token_file_holds_only_the_refresher_lease(store, signs, scripted):
    card = seed_card(signs, "antigravity", "custom")
    sign_in = sign_in_ids(signs, card)[0]

    def cli_leaves_garbage():
        credentials = scripted.constructed("antigravity")[-1][0]
        with credentials.runtime() as (_tokens, save):
            with pytest.raises(ValueError):
                save({"not": "a token file"})
        return NUMBERS

    scripted.mocks["antigravity"].fetch_numbers.side_effect = cli_leaves_garbage
    row = run_check(store).profiles[0]
    assert (row.action, row.error) == ("error", _leases.READ_FAILED)
    # A shared hold never blocks other consumers, so the Sign-in stays ready while its lease is held.
    assert signs.sign_in(sign_in)["state"] == "ready"
    assert lease_kinds(signs, sign_in, card) == [("quota_refresher", "held")]


def test_a_cli_token_file_with_unchanged_tokens_rotates_nothing_whatever_its_expiry():
    blob = antigravity_blob()
    credentials = LeasedCredentials(blob)
    with credentials.runtime() as (tokens, save):
        save({"token": {"access_token": tokens.access_token, "refresh_token": tokens.refresh_token,
                        "expiry": "not a time"}})
    assert credentials.current_blobs() == {"credentials.json": blob}


def test_a_cli_token_file_with_a_new_refresh_token_is_recorded_with_its_expiry():
    credentials = LeasedCredentials(antigravity_blob())
    with credentials.runtime() as (_tokens, save):
        save({"token": {"access_token": "cli-access", "refresh_token": "cli-refresh",
                        "expiry": "2030-01-01T00:00:00Z"}})
    fields = json.loads(credentials.current_blobs()["credentials.json"])
    expected_expiry = datetime(2030, 1, 1, tzinfo=timezone.utc).timestamp()
    assert (fields["access_token"], fields["refresh_token"], fields["expires_at"]) == (
        "cli-access", "cli-refresh", expected_expiry)
    assert fields["client_id"] == "synthetic-client"


def test_a_rotated_claude_credential_is_saved_with_its_configuration_blob_unchanged(store, signs, scripted):
    original = synthetic_blobs("claude")
    card = seed_card(signs, "claude", "Main", identity="main@example.test")
    sign_in = sign_in_ids(signs, card)[0]
    rotated = b'{"claudeAiOauth":{"accessToken":"rotated-claude","refreshToken":"rotated-refresh","expiresAt":4102444800000}}'

    def rotate_claude():
        scripted.mocks["claude"].latest_creds = rotated
        return NUMBERS

    scripted.mocks["claude"].fetch_numbers.side_effect = rotate_claude
    run_check(store)
    saved = stored_files(signs, sign_in)
    assert saved[".credentials.json"] == rotated
    assert saved[".claude.json"] == original[".claude.json"]


def test_a_claude_token_refreshed_during_the_check_is_saved_back_to_the_leased_card(store, signs, monkeypatch):
    monkeypatch.setattr(_claude, "ClaudeQuotaProfile", REAL_CLAUDE_PROFILE)
    expired = b'{"claudeAiOauth":{"accessToken":"old","refreshToken":"synthetic-refresh","expiresAt":0}}'
    config = synthetic_blobs("claude")[".claude.json"]
    card = seed_card(signs, "claude", "Main", identity="main@example.test",
                     files={".credentials.json": expired, ".claude.json": config})
    sign_in = sign_in_ids(signs, card)[0]
    fresh = b'{"claudeAiOauth":{"accessToken":"fresh","refreshToken":"synthetic-refresh","expiresAt":4102444800000}}'
    usage = {"five_hour": {"utilization": 0, "resets_at": None}, "seven_day": {"utilization": 0, "resets_at": None}}
    monkeypatch.setattr(_claude, "refresh_credentials", lambda creds: fresh)
    monkeypatch.setattr(_claude.httpx, "get", lambda *args, **kwargs: httpx.Response(
        200, json=usage, request=httpx.Request("GET", _claude.USAGE_URL)))
    row = run_check(store).profiles[0]
    assert (row.action, row.error, row.quota.five_hour.remaining_pct) == ("check_only", None, 100)
    saved = stored_files(signs, sign_in)
    assert saved[".credentials.json"] == fresh
    assert saved[".claude.json"] == config
    assert lease_kinds(signs, sign_in, card) == []


def test_an_antigravity_ping_that_rotates_the_cli_token_file_saves_the_new_tokens(monkeypatch):
    credentials = LeasedCredentials(antigravity_blob())
    profile = REAL_ANTIGRAVITY_PROFILE(credentials)

    def cli_rotates_its_token(args, **kwargs):
        token_file = Path(kwargs["env"]["HOME"]) / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
        payload = json.loads(token_file.read_text())
        payload["token"].update(access_token="cli-access", refresh_token="cli-refresh", expiry="2030-01-01T00:00:00Z")
        token_file.write_text(json.dumps(payload))
        return SimpleNamespace(returncode=0, stdout=b"hi")

    monkeypatch.setattr(_antigravity.subprocess, "run", cli_rotates_its_token)
    profile.ping()
    fields = json.loads(credentials.current_blobs()["credentials.json"])
    assert (fields["access_token"], fields["refresh_token"]) == ("cli-access", "cli-refresh")
    assert fields["expires_at"] == datetime(2030, 1, 1, tzinfo=timezone.utc).timestamp()


def test_a_rejected_claude_save_holds_the_sign_in_as_a_codex_save_does(store, signs, scripted, monkeypatch):
    card = seed_card(signs, "claude", "Main", identity="main@example.test")
    sign_in = sign_in_ids(signs, card)[0]

    def refuse(self, files):
        raise RuntimeError("database is locked")

    def rotate_claude():
        scripted.mocks["claude"].latest_creds = b'{"claudeAiOauth":{"accessToken":"rotated-claude"}}'
        return NUMBERS

    monkeypatch.setattr(Lease, "save", refuse)
    scripted.mocks["claude"].fetch_numbers.side_effect = rotate_claude
    row = run_check(store).profiles[0]
    assert (row.action, row.error) == ("error", _leases.SAVE_FAILED)
    assert signs.sign_in(sign_in)["state"] == "unknown"
    assert lease_kinds(signs, sign_in, card) == [("quota_refresher", "held")]


def test_a_codex_home_holds_only_the_leased_auth_file_with_owner_only_permissions(signs, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-inherit")
    card = seed_card(signs, "codex", "Work", identity="work@example.test")
    lease = signs.lease("codex", consumer_kind="quota_refresher", consumer_label="Quota Refresher",
                        selection=sign_in_ids(signs, card)[0], ttl_seconds=60)
    read_back = _leases.ReadBack()
    with _codex.open_lease(lease, read_back) as profile:
        assert "OPENAI_API_KEY" not in profile.env
        assert [path.name for path in profile.home.iterdir()] == ["auth.json"]
        auth = profile.home / "auth.json"
        assert auth.stat().st_mode & 0o777 == 0o600
        assert auth.read_bytes() == synthetic_blobs("codex")["auth.json"]
        home = profile.home
    assert not home.exists()
    assert read_back.blobs == {"auth.json": synthetic_blobs("codex")["auth.json"]}
    lease.release()
