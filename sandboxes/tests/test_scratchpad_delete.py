"""Scratchpad Raw Note deletion through the Factory Config Store (ADR 0211)."""

from __future__ import annotations

import base64
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from sandbox.factory_records import default_config_record_store
from sandbox.scratchpad import commit_scratchpad_note, delete_scratchpad_note, list_scratchpad_notes
from sandbox.web import app


class TestScratchpadDelete(unittest.TestCase):
    def setUp(self):
        self.env_patcher = patch.dict(
            os.environ,
            {"WEB_UI_USERNAME": "testadmin", "WEB_UI_PASSWORD": "testpassword"},
        )
        self.env_patcher.start()
        auth_bytes = base64.b64encode(b"testadmin:testpassword").decode("utf-8")
        self.client = TestClient(app, headers={"Authorization": f"Basic {auth_bytes}"})
        self.unauth_client = TestClient(app)
        self.store = default_config_record_store()

    def tearDown(self):
        self.env_patcher.stop()

    def test_delete_helper_removes_the_note_and_refuses_a_missing_one(self):
        commit_scratchpad_note(self.store, title="My Note", content="Body")
        self.assertEqual(delete_scratchpad_note(self.store, filename="my-note.md"), "raw/my-note.md")
        self.assertEqual(list_scratchpad_notes(self.store), [])
        with self.assertRaises(FileNotFoundError):
            delete_scratchpad_note(self.store, filename="missing.md")
        with self.assertRaises(ValueError):
            delete_scratchpad_note(self.store, filename="old.md", section="ideas")

    def test_delete_route_removes_only_the_named_note_and_enforces_auth(self):
        self.assertEqual(self.unauth_client.delete("/api/scratchpad/notes/dump.md?section=raw").status_code, 401)
        for title in ("Dump", "Keep"):
            commit_scratchpad_note(self.store, title=title, content="hello")

        self.assertEqual(self.client.delete("/api/scratchpad/notes/dump.md?section=bad").status_code, 422)
        self.assertEqual(self.client.delete("/api/scratchpad/notes/dump.md?section=ideas").status_code, 422)
        self.assertEqual(self.client.delete("/api/scratchpad/notes/UPPER.md?section=raw").status_code, 400)
        self.assertEqual(self.client.delete("/api/scratchpad/notes/missing.md?section=raw").status_code, 404)

        response = self.client.delete("/api/scratchpad/notes/dump.md?section=raw")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"section": "raw", "filename": "dump.md", "path": "raw/dump.md", "deleted": True},
        )
        self.assertEqual([note.filename for note in list_scratchpad_notes(self.store)], ["keep.md"])

        scratchpad_tsx = (
            Path(__file__).resolve().parents[2] / "dashboard" / "apps" / "web" / "app" / "scratchpad" / "page.tsx"
        ).read_text(encoding="utf-8")
        self.assertIn("deleteScratchpadNote", scratchpad_tsx)


if __name__ == "__main__":
    unittest.main()
