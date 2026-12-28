"""The one-time import of legacy Sign-in rows, idempotence, and environment seeding."""

import json
import sqlite3
import time

import pytest

from legacy_antigravity_models import Account, Credentials
from legacy_antigravity_models import State as AntigravityState
from legacy_host_signins import HostSignInStore
from legacy_opencode_models import SignIn as OpenCodeSignIn
from legacy_opencode_models import State as OpenCodeState
from sandbox.sign_ins import NoSignInAvailable, SignIns
from sandbox.sign_ins._schema import migrate_legacy

pytestmark = pytest.mark.slow_sandbox


def _rows(path, sql, args=()):
    with sqlite3.connect(path) as db:
        return db.execute(sql, args).fetchall()


def _put_singleton(path, name, model):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS singletons (name TEXT PRIMARY KEY, updated_at TEXT NOT NULL, "
                   "data_json TEXT NOT NULL)")
        db.execute("INSERT INTO singletons(name, updated_at, data_json) VALUES(?, ?, ?) "
                   "ON CONFLICT(name) DO UPDATE SET data_json=excluded.data_json",
                   (name, "2026-01-01T00:00:00Z", model.model_dump_json()))


def _legacy_host_rows(path):
    """Codex, Claude and an expired reservation, written through the existing HostSignInStore."""
    store = HostSignInStore(path)

    def signed(provider, name, account, files):
        row = store.create(provider, name)
        attempt = store.begin_attempt(row["id"])
        store.publish_login(row["id"], attempt["id"], files, account)
        return row["id"]

    overnight = signed("codex", "Overnight", "ops@example.test", {"auth.json": b'{"tokens":{"refresh_token":"r1"}}'})
    second = signed("codex", "Second", "ops@example.test", {"auth.json": b'{"tokens":{"refresh_token":"r2"}}'})
    orphan = signed("codex", "Orphan", None, {"auth.json": b'{"tokens":{"refresh_token":"r3"}}'})
    signed("claude", "Claude", "claude@example.test",
           {".credentials.json": b"{}", ".claude.json": b"{}"})
    pending = store.create("claude", "Pending login")
    store.begin_attempt(pending["id"])
    store.credentials(overnight, ttl_seconds=3600, owner="run-overnight")
    expired_until = time.time() - 60
    with sqlite3.connect(path) as db:
        db.execute("UPDATE host_signins SET reservation=?, reservation_until=?, reservation_owner=? WHERE id=?",
                   ("expired-token", expired_until, "old-run", orphan))
    return {"overnight": overnight, "second": second, "orphan": orphan, "pending": pending["id"],
            "expired_until": expired_until}


@pytest.fixture
def legacy(tmp_path):
    path = str(tmp_path / "factory.db")
    return path, _legacy_host_rows(path)


def test_legacy_host_rows_become_cards_sign_ins_and_leases(legacy):
    path, ids = legacy
    signs = SignIns(path)
    codex = {account["identity"]: account for account in signs.accounts("codex")}
    ops = codex["ops@example.test"]
    assert ops["identity_label"] == "ops@example.test"
    assert [item["id"] for item in ops["sign_ins"]] == [ids["overnight"], ids["second"]]
    assert [item["name"] for item in ops["sign_ins"]] == ["Overnight", "Second"]
    busy, idle = ops["sign_ins"]
    assert busy["state"] == "ready"
    assert busy["leases"] == [{"kind": "legacy", "label": "run-overnight", "state": "active",
                               "since": busy["leases"][0]["since"], "reason": None}]
    assert idle["leases"] == []

    orphan = next(account for account in signs.accounts("codex") if account["identity"] is None)
    assert orphan["name"] == "Orphan"
    held = orphan["sign_ins"][0]
    assert held["id"] == ids["orphan"]
    assert held["state"] == "unknown"
    assert held["leases"][0]["state"] == "held"
    assert held["leases"][0]["kind"] == "legacy"

    claude = signs.accounts("claude")[0]
    assert claude["identity"] == "claude@example.test"
    assert claude["sign_ins"][0]["state"] == "ready"


def test_the_legacy_lease_keeps_its_expiry_and_its_owner(legacy):
    path, ids = legacy
    signs = SignIns(path)
    row = _rows(path, "SELECT until, consumer_label, state FROM sign_in_leases WHERE sign_in_id=?", (ids["overnight"],))
    until, label, state = row[0]
    assert state == "active"
    assert label == "run-overnight"
    assert until > time.time() + 3000
    assert _rows(path, "SELECT state, until FROM sign_in_leases WHERE sign_in_id=?", (ids["orphan"],)) == [
        ("held", None)]
    with pytest.raises(NoSignInAvailable) as refused:
        signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="new", selection=ids["overnight"],
                    ttl_seconds=60)
    assert refused.value.reason == "all_in_use"
    with pytest.raises(NoSignInAvailable) as refused:
        signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="new", selection=ids["orphan"],
                    ttl_seconds=60)
    assert refused.value.reason == "unknown_held"


def test_a_login_in_flight_at_upgrade_is_expired_not_resumed(legacy):
    path, ids = legacy
    signs = SignIns(path)
    pending = signs.accounts("claude")[1]["sign_ins"][0]
    assert pending["id"] == ids["pending"]
    assert pending["login"]["status"] == "expired"
    assert pending["leases"] == []
    assert _rows(path, "SELECT login_until, login_secret FROM sign_ins WHERE id=?", (ids["pending"],)) == [
        (None, None)]


def test_legacy_rows_are_read_and_left_in_place(legacy):
    path, _ = legacy
    SignIns(path)
    assert _rows(path, "SELECT COUNT(*) FROM host_signins") == [(5,)]


def _antigravity_state():
    return AntigravityState(initialized=True, used_instances=["antigravity", "antigravity-stale", "antigravity-old"],
                            accounts=[
        Account(id="acct-1", name="Work", instance_id="antigravity", quota_key="Work",
                subject="google-subject-1", email="work@example.test", version=3,
                credentials=Credentials(refresh_token="legacy-refresh-1", client_id="cid", client_secret="csec")),
        Account(id="acct-2", name="Stale", instance_id="antigravity-stale", quota_key="Stale",
                email="stale@example.test", sign_in_required=True,
                credentials=Credentials(refresh_token="legacy-refresh-2", client_id="cid", client_secret="csec")),
    ])


def test_antigravity_accounts_become_cards_with_one_shared_sign_in_each(tmp_path):
    path = str(tmp_path / "factory.db")
    _put_singleton(path, "antigravity_accounts", _antigravity_state())
    signs = SignIns(path)
    cards = {card["name"]: card for card in signs.accounts("antigravity")}
    work = cards["Work"]
    assert work["identity"] == "google-subject-1"
    assert work["identity_label"] == "work@example.test"
    assert work["sharing"] == "shared"
    assert work["sign_ins"][0]["id"] == "acct-1"
    assert work["sign_ins"][0]["state"] == "ready"
    lease = signs.lease("antigravity", consumer_kind="automation_run", consumer_label="run",
                        selection="acct-1", ttl_seconds=60)
    assert json.loads(lease.files["credentials.json"])["refresh_token"] == "legacy-refresh-1"
    lease.release()
    assert _rows(path, "SELECT version, instance_id, quota_key FROM sign_ins WHERE id='acct-1'") == [
        (3, "antigravity", "Work")]
    stale = cards["Stale"]["sign_ins"][0]
    assert stale["state"] == "sign_in_required"
    with pytest.raises(NoSignInAvailable) as refused:
        signs.lease("antigravity", consumer_kind="automation_run", consumer_label="run",
                    selection="acct-2", ttl_seconds=60)
    assert refused.value.reason == "not_ready"
    retired = _rows(path, "SELECT value FROM sign_in_settings WHERE key='antigravity_retired_instance_ids'")
    assert json.loads(retired[0][0]) == ["antigravity", "antigravity-stale", "antigravity-old"]


def test_the_opencode_singleton_becomes_one_card_with_a_masked_key(tmp_path):
    path = str(tmp_path / "factory.db")
    _put_singleton(path, "opencode_sign_in", OpenCodeState(
        initialized=True, sign_in=OpenCodeSignIn(key="synthetic-go-key-0004", status="signed_in", imported=True)))
    signs = SignIns(path)
    card = signs.accounts("opencode")[0]
    assert card["name"] == "OpenCode"
    assert card["sign_ins"][0]["account_hint"] == "0004"
    assert card["sign_ins"][0]["state"] == "ready"
    lease = signs.lease("opencode", consumer_kind="modal_sandbox", consumer_label="sb", ttl_seconds=60)
    assert lease.files == {"key": b"synthetic-go-key-0004"}
    lease.release()


def test_migration_is_idempotent_across_restarts_and_direct_reruns(legacy):
    path, _ = legacy
    _put_singleton(path, "antigravity_accounts", _antigravity_state())
    _put_singleton(path, "opencode_sign_in", OpenCodeState(
        initialized=True, sign_in=OpenCodeSignIn(key="synthetic-go-key-0004", status="signed_in", imported=True)))
    first = SignIns(path)
    before = (len(first.accounts()), len(_rows(path, "SELECT id FROM sign_ins")))
    SignIns(path)
    SignIns(path)
    with sqlite3.connect(path) as db:
        db.isolation_level = None
        migrate_legacy(db)
    assert (len(SignIns(path).accounts()), len(_rows(path, "SELECT id FROM sign_ins"))) == before
    assert _rows(path, "SELECT value FROM sign_in_settings WHERE key='migration'") == [("unified-v1",)]


def test_a_database_without_legacy_rows_migrates_to_an_empty_store(tmp_path):
    path = str(tmp_path / "fresh.db")
    signs = SignIns(path)
    assert signs.accounts() == []
    assert _rows(path, "SELECT value FROM sign_in_settings WHERE key='migration'") == [("unified-v1",)]


def test_environment_seeds_antigravity_and_opencode_once_into_empty_providers(tmp_path):
    path = str(tmp_path / "seed.db")
    signs = SignIns(path)
    environ = {
        "ANTIGRAVITY_TOKENS": json.dumps(["synthetic-refresh-1", {"name": "Second Account", "token": "synthetic-2"}]),
        "OPENCODE_GO_API_KEY": "  synthetic-env-key-0005  ",
    }
    signs.seed_from_environment(environ)
    instances = [row[0] for row in _rows(path, "SELECT instance_id FROM sign_ins WHERE provider='antigravity' "
                                              "ORDER BY created, rowid")]
    assert instances == ["antigravity", "antigravity-second-account"]
    assert signs.accounts("opencode")[0]["sign_ins"][0]["account_hint"] == "0005"
    signs.seed_from_environment({"ANTIGRAVITY_TOKENS": json.dumps(["other"])})
    assert len(signs.accounts("antigravity")) == 2

    opencode_card = signs.accounts("opencode")[0]["id"]
    signs.remove_account(opencode_card)
    signs.seed_from_environment(environ)
    assert signs.accounts("opencode") == []


def test_a_provider_that_already_has_a_card_is_not_seeded_from_the_environment(tmp_path):
    signs = SignIns(str(tmp_path / "manual.db"))
    signs.create_account("opencode", "Typed by hand")
    signs.seed_from_environment({"OPENCODE_GO_API_KEY": "synthetic-env-key-0006"})
    assert [account["name"] for account in signs.accounts("opencode")] == ["Typed by hand"]


def test_invalid_antigravity_environment_is_refused_and_seeds_nothing(tmp_path):
    signs = SignIns(str(tmp_path / "bad.db"))
    with pytest.raises(ValueError, match="Cannot import ANTIGRAVITY_TOKENS"):
        signs.seed_from_environment({"ANTIGRAVITY_TOKENS": json.dumps([{"name": "Same", "token": "a"}, {"name": "Same", "token": "b"}])})
    assert signs.accounts("antigravity") == []


def test_a_failed_import_rolls_back_and_the_next_start_imports_everything_once(tmp_path):
    path = str(tmp_path / "factory.db")
    _legacy_host_rows(path)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS singletons (name TEXT PRIMARY KEY, updated_at TEXT NOT NULL, "
                   "data_json TEXT NOT NULL)")
        db.execute("INSERT INTO singletons(name, updated_at, data_json) VALUES('antigravity_accounts', 'x', '{broken')")
    tables_before = _rows(path, "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    legacy_before = _rows(path, "SELECT COUNT(*) FROM host_signins")
    with pytest.raises(ValueError):
        SignIns(path)
    # The schema script and the import share one transaction (ADR 0202, issue #835): a failed start leaves no new table.
    assert _rows(path, "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name") == tables_before
    assert _rows(path, "SELECT COUNT(*) FROM host_signins") == legacy_before

    with sqlite3.connect(path) as db:
        db.execute("UPDATE singletons SET data_json=? WHERE name='antigravity_accounts'",
                   (_antigravity_state().model_dump_json(),))
    signs = SignIns(path)
    assert sorted(account["name"] for account in signs.accounts("codex")) == ["Orphan", "ops@example.test"]
    assert len(signs.accounts("claude")) == 2
    assert len(signs.accounts("antigravity")) == 2
    assert _rows(path, "SELECT COUNT(*) FROM sign_ins WHERE provider='codex'") == [(3,)]
