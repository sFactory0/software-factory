"""Account identity, import, persistence, and fencing through the public service."""

import json
from pathlib import Path

import pytest

from sandbox.antigravity import AccountService, recover_interrupted_logins
from sandbox.antigravity import _state
from sandbox.antigravity import _native
from sandbox.antigravity._models import now
from sandbox.apps._store import FactoryStateStore


def test_legacy_import_is_once_and_removed_accounts_never_return(service, monkeypatch):
    monkeypatch.setenv("ANTIGRAVITY_TOKENS", json.dumps([
        {"name": "Primary", "token": "legacy-one"}, {"name": "Secondary", "token": "legacy-two"},
    ]))
    rows = service.accounts()
    assert [a.instance_id for a in rows] == ["antigravity", "antigravity-secondary"]
    assert [a.quota_key for a in rows] == ["Primary", "Secondary"]
    for row in rows:
        service.remove(row.id)
    monkeypatch.setenv("ANTIGRAVITY_TOKENS", "malformed-old-config")
    reopened = AccountService(FactoryStateStore(service.store.root_dir))
    assert reopened.accounts() == []
    assert reopened.export() == []
    added = reopened.add("New account")
    assert added["instance_id"] != "antigravity"  # Never reassign a retired provider identity.


def test_set_primary_reorders_accounts_without_mutating_identities(service, monkeypatch):
    monkeypatch.setenv("ANTIGRAVITY_TOKENS", json.dumps([
        {"name": "Primary", "token": "tok-1"},
        {"name": "Secondary", "token": "tok-2"},
        {"name": "Tertiary", "token": "tok-3"},
    ]))
    rows = service.accounts()
    promoted = service.set_primary(rows[2].id)
    assert promoted["instance_id"] == "antigravity-tertiary"
    reordered = service.accounts()
    assert [a.name for a in reordered] == ["Tertiary", "Primary", "Secondary"]
    assert [a.instance_id for a in reordered] == ["antigravity-tertiary", "antigravity", "antigravity-secondary"]


@pytest.mark.parametrize("raw", ["invalid", "{}", '[{"name":"Missing token"}]',
    '["one",{"name":"X Y","token":"two"},{"name":"X-Y","token":"three"}]'])
def test_bad_import_is_atomic_and_does_not_hide_existing_configuration(service, monkeypatch, raw):
    monkeypatch.setenv("ANTIGRAVITY_TOKENS", raw)
    with pytest.raises(ValueError, match="Cannot import"):
        service.accounts()
    monkeypatch.setenv("ANTIGRAVITY_TOKENS", '["valid-token"]')
    assert len(service.accounts()) == 1


def test_rename_preserves_provider_and_quota_identity_and_redacts_secrets(service, signed):
    account_id = signed()
    before = service.accounts()[0]
    service.rename(account_id, "Renamed")
    after = service.accounts()[0]
    assert (after.instance_id, after.quota_key) == (before.instance_id, before.quota_key)
    assert after.name == "Renamed"
    view = json.dumps(service.view())
    assert "me@example.invalid" in view
    for secret in ("private-refresh", "private-access", "private-client", "credentials", "client_secret"):
        assert secret not in view
    for suffix in ("", "-wal", "-shm"):
        path = Path(str(service.store.db_path) + suffix)
        if path.exists():
            assert path.stat().st_mode & 0o777 == 0o600


def test_duplicate_names_accounts_and_wrong_identity_preserve_saved_credentials(service, signed, credentials):
    first = signed()
    with pytest.raises(ValueError, match="name already exists"):
        service.add("personal")
    attempt = service.begin(first, dispatch=lambda *args: None)
    assert not service.publish(first, attempt["id"], credentials.model_copy(update={"refresh_token": "wrong"}), "other-sub", "other@example.invalid")
    assert service.accounts()[0].credentials.refresh_token == "private-refresh"
    second = service.add("Second")
    attempt = service.begin(second["id"], dispatch=lambda *args: None)
    assert not service.publish(second["id"], attempt["id"], credentials, "google-sub", "me@example.invalid")
    assert service.accounts()[1].credentials is None


@pytest.mark.parametrize("interruption", ["cancel", "expire", "remove", "restart", "new-attempt"])
def test_late_completion_cannot_replace_credentials_or_resurrect_account(service, signed, credentials, interruption):
    account_id = signed()
    attempt = service.begin(account_id, dispatch=lambda *args: None)
    if interruption == "cancel":
        service.cancel(account_id, attempt["id"])
    elif interruption == "remove":
        service.remove(account_id)
    elif interruption == "restart":
        recover_interrupted_logins(service.store)
    elif interruption == "new-attempt":
        service.cancel(account_id, attempt["id"])
        service.begin(account_id, dispatch=lambda *args: None)
    else:
        _state.modify(service.store, lambda state: setattr(state.accounts[0].attempt, "expires_at", now() - 1))
    assert not service.publish(account_id, attempt["id"], credentials.model_copy(update={"refresh_token": "late"}), "google-sub", "me@example.invalid")
    if interruption == "remove":
        assert service.accounts() == []
    else:
        assert service.accounts()[0].credentials.refresh_token == "private-refresh"


def test_dispatch_failure_and_navigation_do_not_lose_saved_login(service, signed):
    account_id = signed()
    def fail(*args):
        raise RuntimeError("private diagnostic")
    with pytest.raises(ValueError, match="could not start"):
        service.begin(account_id, dispatch=fail)
    reopened = AccountService(FactoryStateStore(service.store.root_dir))
    row = reopened.view()["accounts"][0]
    assert row["signed_in"] is True
    assert row["attempt"]["status"] == "error"
    assert "private diagnostic" not in json.dumps(row)


def test_code_is_not_sent_to_worker_until_database_transition_commits(service, signed, monkeypatch):
    from unittest.mock import Mock
    account_id = signed()
    attempt = service.begin(account_id, dispatch=lambda *args: None)
    _native._update(service.store, account_id, attempt["id"], status="waiting",
                    authorization_url="https://accounts.google.com/o/oauth2/auth")
    submit = Mock()
    monkeypatch.setattr(_native, "submit", submit)
    def fail_commit():
        raise RuntimeError("Commit failed")
    with monkeypatch.context() as scoped:
        scoped.setattr(service.store, "_before_commit", fail_commit)
        with pytest.raises(RuntimeError, match="Commit failed"):
            service.complete(account_id, attempt["id"], "one-time-code")
    submit.assert_not_called()
    assert service.view()["accounts"][0]["attempt"]["status"] == "waiting"


def test_missing_worker_fails_completion_without_losing_saved_sign_in(service, signed):
    account_id = signed()
    attempt = service.begin(account_id, dispatch=lambda *args: None)
    _native._update(service.store, account_id, attempt["id"], status="waiting",
                    authorization_url="https://accounts.google.com/o/oauth2/auth")
    with pytest.raises(ValueError, match="interrupted"):
        service.complete(account_id, attempt["id"], "one-time-code")
    view = service.view()["accounts"][0]
    assert view["signed_in"] and view["attempt"]["status"] == "error"
