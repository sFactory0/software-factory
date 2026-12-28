"""Unit and API tests for the Dashboard Scratchpad Raw Notes, held in the Factory Config Store (ADR 0095, ADR 0211)."""

from __future__ import annotations

import base64
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from sandbox.factory_db import FactoryDatabase
from sandbox.factory_records import ConfigRecordStore, default_config_record_store
from sandbox.scratchpad import (
    commit_scratchpad_note,
    delete_scratchpad_note,
    derive_title_from_body,
    list_scratchpad_notes,
    read_scratchpad_note,
    resolve_section_dir,
    resolve_unique_slug,
    slugify_title,
    validate_note_filename,
)
from sandbox.web import app
import pytest

pytestmark = pytest.mark.slow_sandbox


class TestScratchpadHelpers(unittest.TestCase):
    """Tests slugification, section validation, and collision disambiguation."""

    def test_slugify_title_kebab_case_and_fallback(self):
        self.assertEqual(slugify_title("Auth Middleware Plan!"), "auth-middleware-plan")
        self.assertEqual(slugify_title("  Café — API v2 / Sync  "), "cafe-api-v2-sync")
        self.assertEqual(slugify_title("---"), "untitled-note")
        self.assertLessEqual(len(slugify_title("word " * 40)), 80)

    def test_resolve_section_dir_and_derive_title(self):
        self.assertEqual(resolve_section_dir("raw"), ("raw", "raw"))
        for retired in ("ideas", "other"):
            with self.assertRaises(ValueError):
                resolve_section_dir(retired)
        self.assertEqual(derive_title_from_body("\n# Quick   Draft   Line one two three four five six"), "Quick Draft Line one two three four")
        self.assertEqual(derive_title_from_body("   \n  "), "Untitled Note")

    def test_resolve_unique_slug_disambiguates_collisions(self):
        self.assertEqual(resolve_unique_slug("My Idea", []), ("my-idea", "my-idea.md"))
        self.assertEqual(resolve_unique_slug("My Idea", ["my-idea.md"]), ("my-idea-2", "my-idea-2.md"))
        self.assertEqual(
            resolve_unique_slug("My Idea", ["MY-IDEA.md", "my-idea-2.md"]),
            ("my-idea-3", "my-idea-3.md"),
        )

    def test_validate_note_filename_rejects_traversal(self):
        self.assertEqual(validate_note_filename("my-note-2.md"), "my-note-2.md")
        for bad in ("../secret.md", "sub/note.md", ".gitkeep", "UPPER.md", "note.txt", ""):
            with self.assertRaises(ValueError):
                validate_note_filename(bad)


class TestRawNoteStore(unittest.TestCase):
    """Raw Notes are read, listed, committed and deleted on the Factory Host, never through GitHub (ADR 0211)."""

    def setUp(self):
        self.store = default_config_record_store()

    def test_commit_list_read_and_delete_keep_the_verbatim_text(self):
        raw_payload = "\n# Keep Exact Heading\n  line 2 without trailing newline"
        saved = commit_scratchpad_note(self.store, title="My Raw Note", content=raw_payload)
        self.assertEqual(saved.section, "raw")
        self.assertEqual(saved.path, "raw/my-raw-note.md")
        self.assertEqual(saved.content, raw_payload)
        self.assertEqual(saved.size, len(raw_payload.encode("utf-8")))

        listed = list_scratchpad_notes(self.store)
        self.assertEqual([(n.filename, n.path, n.sha) for n in listed], [("my-raw-note.md", "raw/my-raw-note.md", saved.sha)])

        detail = read_scratchpad_note(self.store, "my-raw-note.md")
        self.assertEqual(detail.title, "My Raw Note")
        self.assertEqual(detail.content, raw_payload)

        self.assertEqual(delete_scratchpad_note(self.store, filename="my-raw-note.md"), "raw/my-raw-note.md")
        self.assertEqual(list_scratchpad_notes(self.store), [])
        with self.assertRaises(FileNotFoundError):
            read_scratchpad_note(self.store, "my-raw-note.md")

    def test_a_title_collision_takes_a_new_name_and_never_overwrites(self):
        first = commit_scratchpad_note(self.store, title="My Note", content="Body one")
        second = commit_scratchpad_note(self.store, title="My Note", content="Body two")
        self.assertEqual(first.filename, "my-note.md")
        self.assertEqual(second.filename, "my-note-2.md")
        self.assertEqual(read_scratchpad_note(self.store, "my-note.md").content, "Body one")

    def test_empty_content_and_retired_sections_are_refused(self):
        with self.assertRaises(ValueError):
            commit_scratchpad_note(self.store, title="Empty", content="   ")
        for retired in ("ideas", "other"):
            with self.assertRaises(ValueError):
                list_scratchpad_notes(self.store, section=retired)

    def test_notes_survive_a_restart_of_the_store(self):
        commit_scratchpad_note(self.store, title="Survives", content="Still here")
        restarted = ConfigRecordStore(FactoryDatabase(self.store.database.path))
        self.assertEqual(read_scratchpad_note(restarted, "survives.md").content, "Still here")


class TestScratchpadAPI(unittest.TestCase):
    """The authenticated /api/scratchpad routes read and write the Factory Config Store directly."""

    def setUp(self):
        self.env_patcher = patch.dict(
            os.environ,
            {"WEB_UI_USERNAME": "testadmin", "WEB_UI_PASSWORD": "testpassword"},
        )
        self.env_patcher.start()
        auth_bytes = base64.b64encode(b"testadmin:testpassword").decode("utf-8")
        self.client = TestClient(app, headers={"Authorization": f"Basic {auth_bytes}"})
        self.unauth_client = TestClient(app)

    def tearDown(self):
        self.env_patcher.stop()

    def test_requires_basic_auth_and_the_refresh_route_is_retired(self):
        self.assertEqual(self.unauth_client.get("/api/scratchpad/notes").status_code, 401)
        self.assertIn(self.client.post("/api/scratchpad/notes/refresh").status_code, (404, 405))

    def test_raw_notes_round_trip_without_github(self):
        empty = self.client.get("/api/scratchpad/notes")
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.headers.get("cache-control"), "no-store")
        self.assertEqual(empty.json(), {"raw_directory": "raw", "raw": []})

        verbatim = "  Quick raw brainstorm\n  keep exact indent"
        save = self.client.post(
            "/api/scratchpad/notes",
            json={"title": "", "content": verbatim, "section": "raw", "mode": "raw"},
        )
        self.assertEqual(save.status_code, 201)
        self.assertEqual(save.json()["path"], "raw/quick-raw-brainstorm.md")
        self.assertNotIn("config_repo", save.json())

        listed = self.client.get("/api/scratchpad/notes").json()["raw"]
        self.assertEqual([note["path"] for note in listed], ["raw/quick-raw-brainstorm.md"])
        read = self.client.get("/api/scratchpad/notes/quick-raw-brainstorm.md?section=raw")
        self.assertEqual(read.status_code, 200)
        self.assertEqual(read.json()["content"], verbatim)

        self.assertEqual(self.client.get("/api/scratchpad/notes/missing.md?section=raw").status_code, 404)
        self.assertEqual(self.client.get("/api/scratchpad/notes/BAD_FILE").status_code, 400)
        self.assertEqual(self.client.get("/api/scratchpad/notes/quick-raw-brainstorm.md?section=ideas").status_code, 422)
        self.assertEqual(self.client.post("/api/scratchpad/notes", json={"title": "", "content": "  "}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
