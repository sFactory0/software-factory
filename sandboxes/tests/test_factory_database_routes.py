"""The Factory Database HTTP routes: Dashboard login only, read-only and bounded (ADR 0229)."""

from __future__ import annotations

import base64
import json
import os
from unittest.mock import patch
import unittest

from fastapi.testclient import TestClient

from sandbox.apps._store import get_default_store
from sandbox.sandbox_credentials._store import default_sandbox_credential_store
from sandbox.web import app
import pytest

pytestmark = pytest.mark.slow_sandbox

BASE = "/api/factory-database"


class FactoryDatabaseRouteTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"WEB_UI_USERNAME": "testadmin", "WEB_UI_PASSWORD": "testpassword"})
        env.start()
        self.addCleanup(env.stop)
        auth = base64.b64encode(b"testadmin:testpassword").decode("utf-8")
        self.client = TestClient(app, headers={"Authorization": f"Basic {auth}"})
        self.anonymous = TestClient(app)
        database = get_default_store().database
        record = {"seeded": ["gh_token"], "entries": {"gh_token": {"value": "plain-secret-value", "imported": True}}}
        with database.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO singletons (name, updated_at, data_json) VALUES (?, ?, ?)",
                ("host_credentials", "2026-12-21T00:00:00Z", json.dumps(record)),
            )
            self.rowid = int(cursor.lastrowid)

    def test_every_route_requires_the_dashboard_login(self):
        for path in (
            BASE,
            f"{BASE}/tables/singletons",
            f"{BASE}/tables/singletons/rows/{self.rowid}/cells/data_json",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.anonymous.get(path).status_code, 401)

    def test_a_host_grant_cannot_reach_the_database(self):
        self.assertEqual(self.anonymous.get(f"{BASE}?grant=fhg1.not-a-grant").status_code, 401)

    def test_a_sandbox_credential_is_refused(self):
        credential_id, secret = default_sandbox_credential_store().issue("acme/software-factory")
        response = self.anonymous.get(BASE, headers={"Authorization": f"Bearer {credential_id}.{secret}"})
        self.assertEqual(response.status_code, 403)

    def test_the_overview_and_a_table_page_are_masked_and_never_cached(self):
        overview = self.client.get(BASE)
        self.assertEqual(overview.status_code, 200)
        self.assertEqual(overview.headers["cache-control"], "no-store")
        names = [table["name"] for table in overview.json()["tables"]]
        self.assertIn("singletons", names)

        page = self.client.get(f"{BASE}/tables/singletons")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers["cache-control"], "no-store")
        self.assertEqual(page.json()["table"], "singletons")
        self.assertNotIn("plain-secret-value", page.text)

    def test_a_cell_detail_is_masked_and_bounded(self):
        response = self.client.get(f"{BASE}/tables/singletons/rows/{self.rowid}/cells/data_json")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["view"], "json")
        self.assertEqual(body["value"]["entries"]["gh_token"]["value"], "[masked]")
        self.assertNotIn("plain-secret-value", response.text)

    def test_bad_names_and_out_of_range_bounds_are_refused(self):
        self.assertEqual(self.client.get(f"{BASE}/tables/nope").status_code, 404)
        self.assertEqual(self.client.get(f"{BASE}/tables/sqlite_master").status_code, 404)
        self.assertEqual(self.client.get(f"{BASE}/tables/singletons?limit=51").status_code, 422)
        self.assertEqual(self.client.get(f"{BASE}/tables/singletons?limit=0").status_code, 422)
        self.assertEqual(self.client.get(f"{BASE}/tables/singletons?offset=-1").status_code, 422)
        self.assertEqual(
            self.client.get(f"{BASE}/tables/singletons/rows/{self.rowid}/cells/nope").status_code, 404
        )
        self.assertEqual(
            self.client.get(f"{BASE}/tables/singletons/rows/999999/cells/data_json").status_code, 404
        )
        self.assertEqual(
            self.client.get(f"{BASE}/tables/singletons/rows/abc/cells/data_json").status_code, 422
        )


if __name__ == "__main__":
    unittest.main()
