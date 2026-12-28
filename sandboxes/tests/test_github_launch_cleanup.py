"""Launch token rows are deleted once they can no longer revoke anything (ADR 0202, amended 2026-12-23).

A row is useless once its token is revoked or GitHub's expiry has passed. The credential keeps the
count of tokens it minted, so pruning token rows never loses that number.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from sandbox.apps import _store as apps_store
from sandbox.factory_db import FactoryDatabase
from sandbox.github_app import _launch, _store
from sandbox.github_app._client import GitHubAppError
from sandbox.github_app._store import GitHubLaunchStore, iso, utc_now
from sandbox.server import configure_host_backend

pytestmark = pytest.mark.slow_sandbox

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path):
    return GitHubLaunchStore(FactoryDatabase(tmp_path / "factory.db"))


def token_rows(store: GitHubLaunchStore) -> list[str]:
    with store.database.read() as connection:
        return [row["token"] for row in connection.execute("SELECT token FROM github_launch_tokens ORDER BY token")]


def _broken_prune(self, *, now=None):
    raise RuntimeError("disk gone")


def credential_fields(store: GitHubLaunchStore, credential_id: str) -> dict:
    return next(row for row in store.list() if row["id"] == credential_id)


def test_a_successful_revocation_deletes_the_token_row_and_keeps_the_mint_count(monkeypatch, store):
    credential_id, _ = store.issue("example-org/app", "sandbox")
    store.record_token(credential_id, "ghs_one", iso(utc_now() + timedelta(hours=1)))
    monkeypatch.setattr(_launch, "revoke_token", lambda token: None)

    result = _launch.revoke_launch("sandbox", store=store)

    assert result["revoked"] == 1 and result["pending"] == 0
    assert token_rows(store) == []
    assert credential_fields(store, credential_id)["tokens_minted"] == 1


def test_a_failed_revocation_keeps_the_live_token_row_for_a_retry(monkeypatch, store):
    credential_id, _ = store.issue("example-org/app", "sandbox")
    store.record_token(credential_id, "ghs_one", iso(utc_now() + timedelta(hours=1)))
    monkeypatch.setattr(_launch, "revoke_token", lambda token: (_ for _ in ()).throw(GitHubAppError("offline")))

    result = _launch.revoke_launch("sandbox", store=store)

    assert result["pending"] == 1
    assert token_rows(store) == ["ghs_one"]
    assert store.outstanding_tokens(credential_id) == ["ghs_one"]


def test_prune_deletes_revoked_and_expired_token_rows_and_keeps_live_ones(store):
    credential_id, _ = store.issue("example-org/app", "sandbox", now=NOW)
    store.record_token(credential_id, "ghs_live", iso(NOW + timedelta(hours=1)), now=NOW)
    store.record_token(credential_id, "ghs_expired", iso(NOW - timedelta(minutes=1)), now=NOW)
    with store.database.transaction() as connection:
        connection.execute(
            "INSERT INTO github_launch_tokens (credential_id, token, expires_at, revoked) VALUES (?, ?, ?, 1)",
            (credential_id, "ghs_revoked_before_upgrade", iso(NOW + timedelta(hours=1))),
        )

    counts = store.prune(now=NOW)

    assert counts == {"tokens": 2, "credentials": 0}
    assert token_rows(store) == ["ghs_live"]


def test_a_cleanup_failure_never_blocks_revocation_of_live_tokens(monkeypatch, store):
    credential_id, _ = store.issue("example-org/app", "sandbox")
    store.record_token(credential_id, "ghs_one", iso(utc_now() + timedelta(hours=1)))
    monkeypatch.setattr(_store.GitHubLaunchStore, "prune", _broken_prune)
    revoked: list[str] = []
    monkeypatch.setattr(_launch, "revoke_token", lambda token: revoked.append(token))

    result = _launch.revoke_launch("sandbox", store=store)

    assert revoked == ["ghs_one"]
    assert result["revoked"] == 1 and result["pending"] == 0
    assert token_rows(store) == []


def test_expired_tokens_are_pruned_before_revocation_so_github_never_sees_them(monkeypatch, store):
    credential_id, _ = store.issue("example-org/app", "sandbox")
    store.record_token(credential_id, "ghs_expired", iso(utc_now() - timedelta(minutes=1)))
    sent_to_github: list[str] = []
    monkeypatch.setattr(_launch, "revoke_token", lambda token: sent_to_github.append(token))

    result = _launch.revoke_launch("sandbox", store=store)

    assert sent_to_github == []
    assert result["pending"] == 0
    assert token_rows(store) == []


def test_the_seven_day_rule_compares_real_times_not_text(store):
    # Cutoff for this prune is 2026-12-24 10:00:00 UTC. Text comparison wrongly ranked a row created at
    # 12:00 on that day as older than the cutoff, because a space sorts before the letter T.
    moment = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
    cases = {
        "later_on_cutoff_day": ("2026-12-24 12:00:00", 1, 0),
        "earlier_on_cutoff_day": ("2026-12-24 08:00:00", 1, 0),
        "long_ago_revoked": ("2026-12-10 09:00:00", 1, 0),
        "long_ago_pending": ("2026-12-10 09:00:00", 1, 1),
        "long_ago_live": ("2026-12-10 09:00:00", 0, 0),
    }
    ids = {name: store.issue("example-org/app", name, now=moment)[0] for name in cases}
    with store.database.transaction() as connection:
        for name, (created_at, revoked, pending) in cases.items():
            connection.execute(
                "UPDATE github_launch_credentials SET created_at = ?, revoked = ?, cleanup_pending = ? WHERE id = ?",
                (created_at, revoked, pending, ids[name]),
            )

    counts = store.prune(now=moment)

    remaining = {row["sandbox_id"] for row in store.list()}
    assert counts["credentials"] == 2
    assert remaining == {"later_on_cutoff_day", "long_ago_pending", "long_ago_live"}


def test_the_mint_count_survives_pruning_of_its_token_rows(store):
    credential_id, _ = store.issue("example-org/app", "sandbox", now=NOW)
    for hours_before in (3, 2, 1):
        minted = NOW - timedelta(hours=hours_before)
        store.record_token(credential_id, f"ghs_{hours_before}", iso(minted + timedelta(hours=1)), now=minted)

    store.prune(now=NOW)

    fields = credential_fields(store, credential_id)
    assert token_rows(store) == []
    assert fields["tokens_minted"] == 3
    assert fields["last_minted_at"] == iso(NOW - timedelta(hours=1))


LEGACY_SCHEMA_WITH_ROWS = """
CREATE TABLE github_launch_credentials (
    id TEXT PRIMARY KEY, digest TEXT NOT NULL, repository TEXT NOT NULL,
    sandbox_id TEXT NOT NULL, backend TEXT NOT NULL, expires_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0, cleanup_pending INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE github_launch_tokens (
    credential_id TEXT NOT NULL, token TEXT NOT NULL, expires_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (credential_id, token)
);
INSERT INTO github_launch_credentials (id, digest, repository, sandbox_id, backend, expires_at, created_at)
    VALUES ('cred-1', 'unused', 'example-org/app', 'sb-1', 'modal', '2026-12-30T00:00:00Z', '2026-12-20 10:00:00');
INSERT INTO github_launch_tokens (credential_id, token, expires_at, created_at) VALUES
    ('cred-1', 'ghs_a', '2026-12-21T10:00:00Z', '2026-12-21 09:00:00'),
    ('cred-1', 'ghs_b', '2026-12-22T16:30:00Z', '2026-12-22 15:30:00');
"""
MINT_COLUMNS = {"tokens_minted", "last_minted_at"}


def make_legacy_database(path, *, add_tokens_minted: bool = False) -> None:
    """A database from before the mint counters, with one credential holding two token rows.

    With ``add_tokens_minted`` it is the state an interrupted migration left behind: the first ALTER
    committed and the second never ran.
    """
    connection = sqlite3.connect(path)
    try:
        connection.executescript(LEGACY_SCHEMA_WITH_ROWS)
        if add_tokens_minted:
            connection.execute(
                "ALTER TABLE github_launch_credentials ADD COLUMN tokens_minted INTEGER NOT NULL DEFAULT 0"
            )
        connection.commit()
    finally:
        connection.close()


def mint_columns_on_disk(path) -> set[str]:
    connection = sqlite3.connect(path)
    try:
        names = {row[1] for row in connection.execute("PRAGMA table_info(github_launch_credentials)")}
    finally:
        connection.close()
    return names & MINT_COLUMNS


def test_a_database_from_before_the_counters_gains_them_once_from_its_rows(tmp_path):
    path = tmp_path / "factory.db"
    make_legacy_database(path)

    upgraded = GitHubLaunchStore(FactoryDatabase(path))
    assert credential_fields(upgraded, "cred-1")["tokens_minted"] == 2
    assert credential_fields(upgraded, "cred-1")["last_minted_at"] == "2026-12-22T15:30:00Z"

    upgraded.prune(now=NOW)
    restarted = GitHubLaunchStore(FactoryDatabase(path))
    assert token_rows(restarted) == []
    assert credential_fields(restarted, "cred-1")["tokens_minted"] == 2


def test_a_fresh_database_records_tokens_with_both_mint_columns(store):
    credential_id, _ = store.issue("example-org/app", "sandbox", now=NOW)

    store.record_token(credential_id, "ghs_one", iso(NOW + timedelta(hours=1)), now=NOW)

    fields = credential_fields(store, credential_id)
    assert fields["tokens_minted"] == 1
    assert fields["last_minted_at"] == iso(NOW)


def test_a_crash_between_the_two_alters_is_repaired_and_record_token_works(tmp_path):
    path = tmp_path / "factory.db"
    make_legacy_database(path, add_tokens_minted=True)

    upgraded = GitHubLaunchStore(FactoryDatabase(path))

    assert mint_columns_on_disk(path) == MINT_COLUMNS
    assert credential_fields(upgraded, "cred-1")["tokens_minted"] == 2
    upgraded.record_token("cred-1", "ghs_new", iso(NOW + timedelta(hours=1)), now=NOW)
    fields = credential_fields(upgraded, "cred-1")
    assert fields["tokens_minted"] == 3
    assert fields["last_minted_at"] == iso(NOW)


@pytest.mark.parametrize(
    "failing_statement",
    [
        "ADD COLUMN last_minted_at",  # a crash between the two ALTERs
        "SET tokens_minted",  # a crash before the backfill
        "SET last_minted_at",  # a crash part-way through the backfill
    ],
)
def test_a_failed_migration_leaves_no_partial_columns_and_a_retry_completes(
    monkeypatch, tmp_path, failing_statement
):
    path = tmp_path / "factory.db"
    make_legacy_database(path)
    failure = {"statement": failing_statement}
    open_real_connection = FactoryDatabase._open_connection

    class FailingStatement:
        """Delegates to the real connection and raises on the one statement under test."""

        def __init__(self, connection):
            self._connection = connection

        def execute(self, sql, *params):
            if failure["statement"] and failure["statement"] in sql:
                raise sqlite3.OperationalError(f"injected failure: {failure['statement']}")
            return self._connection.execute(sql, *params)

        def __getattr__(self, name):
            return getattr(self._connection, name)

    monkeypatch.setattr(
        FactoryDatabase, "_open_connection", lambda self: FailingStatement(open_real_connection(self))
    )
    with pytest.raises(sqlite3.OperationalError, match="injected failure"):
        GitHubLaunchStore(FactoryDatabase(path))
    assert mint_columns_on_disk(path) == set()

    failure["statement"] = None
    retried = GitHubLaunchStore(FactoryDatabase(path))
    assert mint_columns_on_disk(path) == MINT_COLUMNS
    assert credential_fields(retried, "cred-1")["tokens_minted"] == 2


def test_backend_start_prunes_spent_token_rows(monkeypatch, tmp_path):
    path = tmp_path / "factory.db"
    seed = GitHubLaunchStore(FactoryDatabase(path))
    credential_id, _ = seed.issue("example-org/app", "sandbox")
    seed.record_token(credential_id, "ghs_spent", iso(utc_now() - timedelta(minutes=1)), now=utc_now() - timedelta(hours=2))
    _no_start_side_effects(monkeypatch, tmp_path)
    try:
        configure_host_backend(db_path=path)
        assert token_rows(GitHubLaunchStore(FactoryDatabase(path))) == []
    finally:
        apps_store.set_default_store(None)


def test_a_cleanup_failure_at_start_never_stops_the_backend(monkeypatch, tmp_path):
    _no_start_side_effects(monkeypatch, tmp_path)
    monkeypatch.setattr(_store.GitHubLaunchStore, "prune", _broken_prune)
    try:
        assert configure_host_backend(db_path=tmp_path / "factory.db") is not None
    finally:
        apps_store.set_default_store(None)


def _no_start_side_effects(monkeypatch, tmp_path) -> None:
    """Declare this test's instance identity and keep the backend's other startup duties out of the way.

    `configure_host_backend` writes these environment keys itself, so they are set through monkeypatch and
    restored after the test.
    """
    import sandbox.server as server

    monkeypatch.setenv("FACTORY_INSTANCE_ROLE", "staging")
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "")
    monkeypatch.setenv("FACTORY_MAINTENANCE_TRACKING", "")
    monkeypatch.setattr(server, "seed_modal_environment_from_tokens", lambda: None)
    monkeypatch.setattr(server, "recover_interrupted_logins", lambda store: None)
    monkeypatch.setattr(server, "set_launch_dispatcher", lambda dispatch: None)
    monkeypatch.setattr(server, "set_refresh_dispatcher", lambda dispatch: None)
