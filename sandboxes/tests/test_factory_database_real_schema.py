"""The Factory Database browser against the real factory.db tables: no planted credential reaches a response (ADR 0229).

Each credential-bearing store registers its real schema on the Factory Host database, a distinct secret is written into
every credential column and record, and every page and value the browser can request is searched for each secret.
"""

from __future__ import annotations

import json
import unittest

from sandbox.apps._store import get_default_store
from sandbox.factory_database import cell_detail, overview, table_page
from sandbox.factory_database._policy import MASK, is_masked_column
from sandbox.github_app._connection_store import GitHubConnectionStore
from sandbox.github_app._store import GitHubLaunchStore
from sandbox.provider_snapshots._store import ProviderSnapshotStore
from sandbox.sandbox_credentials._store import SandboxCredentialStore
from sandbox.sign_in_volumes import _schema as working_copy_schema
from sandbox.sign_ins._service import SignIns
from sandbox.vercel._store import VercelStore
import pytest

pytestmark = pytest.mark.slow_sandbox

PLANTED = {
    "vercel_access": "PLANTED-VERCEL-ACCESS-0001",
    "vercel_refresh": "PLANTED-VERCEL-REFRESH-0002",
    "lease": "PLANTED-LEASE-0003",
    "sign_in_credentials": "PLANTED-SIGNIN-CREDS-0004",
    "login_secret": "PLANTED-LOGIN-SECRET-0005",
    "github_launch_token": "PLANTED-GH-LAUNCH-TOKEN-0006",
    "flow_private_key": "PLANTED-FLOW-PRIVATE-KEY-0007",
    "host_credential": "PLANTED-HOST-CREDENTIAL-0008",
    "antigravity_token": "PLANTED-ANTIGRAVITY-0009",
    "launch_env_token": "PLANTED-LAUNCH-ENV-TOKEN-0010",
    "working_copy_lease": "PLANTED-WORKING-COPY-0011",
}


class FactoryDatabaseRealSchemaTests(unittest.TestCase):
    def setUp(self):
        database = get_default_store().database
        GitHubConnectionStore(database)
        GitHubLaunchStore(database)
        SandboxCredentialStore(database)
        ProviderSnapshotStore(database)
        VercelStore(database)
        SignIns(database)
        database.register_schema(working_copy_schema.SCHEMA_NAME, working_copy_schema.SCHEMA_SQL)
        self.database = database
        self._plant()

    def _plant(self) -> None:
        with self.database.transaction() as conn:
            conn.execute(
                "INSERT INTO vercel_connection (id, account_id, access_token, refresh_token, expires_at, created, updated, teams) "
                "VALUES (1, 'acct', ?, ?, 0, 0, 0, '[]')",
                (PLANTED["vercel_access"], PLANTED["vercel_refresh"]),
            )
            conn.execute(
                "INSERT INTO github_launch_tokens (credential_id, token, expires_at) VALUES ('cred-1', ?, '2099-01-01')",
                (PLANTED["github_launch_token"],),
            )
            conn.execute(
                "INSERT INTO github_app_flows (state, phase, account_type, app_private_key, created_at, expires_at) "
                "VALUES ('flow-state-1', 'manifest', 'org', ?, '2026-01-01', '2099-01-01')",
                (PLANTED["flow_private_key"],),
            )
            conn.execute("INSERT INTO provider_accounts (id, provider, name, created) VALUES ('acct-1', 'codex', 'Codex', 0)")
            conn.execute(
                "INSERT INTO sign_ins (id, account_id, provider, name, sharing, sequence, created, credentials, login, login_secret) "
                "VALUES ('si-1', 'acct-1', 'codex', 'Main', 'shared', 1, 0, ?, 'login-handle', ?)",
                (json.dumps({"access_token": PLANTED["sign_in_credentials"]}), PLANTED["login_secret"]),
            )
            conn.execute(
                "INSERT INTO sign_in_leases (token, sign_in_id, provider, sharing, consumer_kind, consumer_label, created) "
                "VALUES (?, 'si-1', 'codex', 'shared', 'sandbox', 'label', 0)",
                (PLANTED["lease"],),
            )
            conn.execute(
                "INSERT INTO sign_in_working_copies (lease_token, provider, environment, sign_in_id, sandbox_name, sandbox_app, created) "
                "VALUES (?, 'codex', 'live', 'si-1', 'sandbox', 'app', 0)",
                (PLANTED["working_copy_lease"],),
            )
            conn.execute(
                "INSERT INTO singletons (name, updated_at, data_json) VALUES ('host_credentials', '2026', ?)",
                (json.dumps({"seeded": [], "entries": {"docker_connection": {"value": PLANTED["host_credential"]}}}),),
            )
            conn.execute(
                "INSERT INTO singletons (name, updated_at, data_json) VALUES ('antigravity_accounts', '2026', ?)",
                (json.dumps({"accounts": [{"name": "a", "access_token": PLANTED["antigravity_token"]}]}),),
            )
            conn.execute(
                "INSERT INTO launches (request_id, app_id, status, created_at, updated_at, data_json) "
                "VALUES ('req-1', 'app-1', 'done', '2026', '2026', ?)",
                (json.dumps({"request_id": "req-1", "launch_env": {"GH_TOKEN": PLANTED["launch_env_token"]}}),),
            )

    def test_the_credential_columns_of_the_real_tables_are_masked(self):
        for table, column in (
            ("sign_ins", "credentials"),
            ("sign_ins", "login_secret"),
            ("sign_in_leases", "token"),
            ("sign_in_working_copies", "lease_token"),
            ("vercel_connection", "access_token"),
            ("vercel_connection", "refresh_token"),
            ("github_launch_tokens", "token"),
            ("github_app_flows", "app_private_key"),
            ("sandbox_credentials", "digest"),
        ):
            with self.subTest(table=table, column=column):
                self.assertTrue(is_masked_column(table, column))

    def test_no_planted_credential_appears_in_any_page_or_value(self):
        leaks: list[tuple[str, str, str]] = []
        for table in overview(self.database)["tables"]:
            name = table["name"]
            offset: int | None = 0
            while offset is not None:
                page = table_page(self.database, name, offset=offset)
                self._record_leaks(leaks, name, "page", json.dumps(page))
                for row in page["rows"]:
                    for column in page["columns"]:
                        detail = cell_detail(self.database, name, row["rowid"], column["name"])
                        self._record_leaks(leaks, name, column["name"], json.dumps(detail))
                offset = page["next_offset"]
        self.assertEqual(leaks, [])

    def test_the_planted_credential_records_show_their_structure_with_masked_values(self):
        page = table_page(self.database, "singletons")
        names = [column["name"] for column in page["columns"]]
        for row in page["rows"]:
            cells = dict(zip(names, row["cells"]))
            if cells["name"].get("value") == "host_credentials":
                detail = cell_detail(self.database, "singletons", row["rowid"], "data_json")
                self.assertEqual(detail["value"]["entries"]["docker_connection"]["value"], MASK)
                return
        self.fail("the host_credentials record is not listed")

    @staticmethod
    def _record_leaks(leaks: list, table: str, column: str, serialized: str) -> None:
        for label, value in PLANTED.items():
            if value in serialized:
                leaks.append((table, column, label))


if __name__ == "__main__":
    unittest.main()
