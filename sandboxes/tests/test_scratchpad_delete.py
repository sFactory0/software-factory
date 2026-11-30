"""Unit and REST API tests for Scratchpad Raw note deletion."""

from __future__ import annotations

import base64
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from sandbox.apps import CachedScratchpadNote, FactoryStateStore
from sandbox.scratchpad import delete_scratchpad_note, set_scratchpad_overrides
from sandbox.web import app


class TestScratchpadDelete(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = FactoryStateStore(root_dir=Path(self.tmpdir.name))
        self.env_patcher = patch.dict(
            os.environ,
            {"WEB_UI_USERNAME": "testadmin", "WEB_UI_PASSWORD": "testpassword"},
        )
        self.env_patcher.start()
        auth_bytes = base64.b64encode(b"testadmin:testpassword").decode("utf-8")
        self.client = TestClient(app, headers={"Authorization": f"Basic {auth_bytes}"})
        self.unauth_client = TestClient(app)

    def tearDown(self):
        set_scratchpad_overrides()
        self.env_patcher.stop()
        self.tmpdir.cleanup()

    @patch("sandbox.config_store.github_json_request")
    def test_delete_scratchpad_note_github_helper(self, mock_req):
        mock_req.side_effect = [
            (200, {"type": "file", "sha": "sha-del-1"}),
            (200, {"commit": {"sha": "commit-1"}}),
        ]
        deleted_path = delete_scratchpad_note("sFactory0", filename="my-note.md", token="tok", section="raw")
        self.assertEqual(deleted_path, "raw/my-note.md")
        del_call = mock_req.call_args_list[1]
        self.assertEqual(del_call.kwargs["method"], "DELETE")
        self.assertEqual(del_call.kwargs["payload"]["sha"], "sha-del-1")

        mock_req.side_effect = [(404, {"message": "Not Found"})]
        with self.assertRaises(FileNotFoundError):
            delete_scratchpad_note("sFactory0", filename="missing.md", token="tok", section="raw")
        with self.assertRaises(ValueError):
            delete_scratchpad_note("sFactory0", filename="old.md", token="tok", section="ideas")

    def test_delete_scratchpad_route_updates_cache_and_enforces_auth(self):
        self.assertEqual(self.unauth_client.delete("/api/scratchpad/notes/dump.md?section=raw").status_code, 401)

        for name, sha in (("dump.md", "r1"), ("keep.md", "r2")):
            self.store.record_scratchpad_commit(
                "sFactory0/config",
                CachedScratchpadNote(section="raw", filename=name, slug=name[:-3], path=f"raw/{name}",
                                     title=name[:-3].title(), sha=sha, size=5),
                "hello",
            )

        deleted_calls = []

        def fake_delete(owner, *, filename, token, section="raw"):
            if filename == "missing.md":
                raise FileNotFoundError("not found")
            deleted_calls.append((owner, filename, section))
            return f"raw/{filename}"

        set_scratchpad_overrides(
            delete_note_fn=fake_delete,
            context_fn=lambda: ("sFactory0", "tok"),
            store_fn=lambda: self.store,
        )

        self.assertEqual(self.client.delete("/api/scratchpad/notes/raw.md?section=bad").status_code, 422)
        self.assertEqual(self.client.delete("/api/scratchpad/notes/raw.md?section=ideas").status_code, 422)
        self.assertEqual(self.client.delete("/api/scratchpad/notes/UPPER.md?section=raw").status_code, 400)
        self.assertEqual(self.client.delete("/api/scratchpad/notes/missing.md?section=raw").status_code, 404)

        res_ok = self.client.delete("/api/scratchpad/notes/dump.md?section=raw")
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.json(), {"section": "raw", "filename": "dump.md", "path": "raw/dump.md", "deleted": True})
        self.assertEqual(deleted_calls, [("sFactory0", "dump.md", "raw")])

        cat = self.store.get_scratchpad_catalog()
        self.assertNotIn("raw/dump.md", cat.bodies)
        self.assertEqual([n.filename for n in cat.raw], ["keep.md"])

        scratchpad_tsx = (
            Path(__file__).resolve().parents[2] / "dashboard" / "apps" / "web" / "app" / "scratchpad" / "page.tsx"
        ).read_text(encoding="utf-8")
        self.assertIn("deleteScratchpadNote", scratchpad_tsx)
