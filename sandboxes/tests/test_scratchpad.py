"""Unit and API tests for the Factory Dashboard Scratchpad module."""

from __future__ import annotations

import base64
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from sandbox.apps import FactoryStateStore
from sandbox.scratchpad import (
    ScratchpadNoteDetail,
    ScratchpadNoteSummary,
    ScratchpadSaveResult,
    commit_scratchpad_note,
    derive_title_from_body,
    list_scratchpad_notes,
    read_scratchpad_note,
    resolve_section_dir,
    resolve_unique_slug,
    set_scratchpad_overrides,
    slugify_title,
    validate_note_filename,
)
from sandbox.web import app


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


class TestScratchpadGitHubPersistence(unittest.TestCase):
    """Tests config/raw GitHub Contents API read/list/commit helpers."""

    @patch("sandbox.config_store.github_json_request")
    def test_list_and_read_raw_notes(self, mock_req):
        raw_text = "# Raw Heading Inside Paste\n  indented line\n"
        raw_b64 = base64.b64encode(raw_text.encode("utf-8")).decode("ascii")
        mock_req.side_effect = [
            (200, [{"type": "file", "name": "raw-log.md", "path": "raw/raw-log.md", "sha": "r1", "size": 42}]),
            (200, {"path": "raw/raw-log.md", "sha": "r1", "content": raw_b64}),
        ]

        raw = list_scratchpad_notes("sFactory0", "tok")
        self.assertEqual(raw[0].section, "raw")
        self.assertEqual(raw[0].path, "raw/raw-log.md")

        raw_detail = read_scratchpad_note("sFactory0", "raw-log.md", "tok")
        self.assertEqual(raw_detail.title, "Raw Log")
        self.assertEqual(raw_detail.content, raw_text)

    @patch("sandbox.config_store.github_json_request")
    def test_commit_scratchpad_note_handles_collision_and_422_retry(self, mock_req):
        mock_req.side_effect = [
            (200, [{"type": "file", "name": "my-note.md", "path": "raw/my-note.md", "sha": "s1", "size": 10}]),
            (422, {"message": "sha wasn't supplied"}),
            (200, [
                {"type": "file", "name": "my-note.md", "path": "raw/my-note.md", "sha": "s1", "size": 10},
                {"type": "file", "name": "my-note-2.md", "path": "raw/my-note-2.md", "sha": "s2", "size": 10},
            ]),
            (201, {"content": {"path": "raw/my-note-3.md", "sha": "s3", "html_url": "https://gh/3"}}),
        ]

        saved = commit_scratchpad_note("sFactory0", title="My Note", content="Body", token="tok")
        self.assertEqual(saved.section, "raw")
        self.assertEqual(saved.filename, "my-note-3.md")
        self.assertEqual(saved.path, "raw/my-note-3.md")
        self.assertEqual(saved.content, "Body")

    @patch("sandbox.config_store.github_json_request")
    def test_commit_raw_note_writes_verbatim_utf8_to_raw_dir(self, mock_req):
        raw_payload = "\n# Keep Exact Heading\n  line 2 without trailing newline"
        mock_req.side_effect = [
            (200, []),
            (201, {"content": {"path": "raw/my-raw-note.md", "sha": "r9", "size": len(raw_payload), "html_url": "https://gh/raw"}}),
        ]

        saved = commit_scratchpad_note("sFactory0", title="My Raw Note", content=raw_payload, token="tok", section="raw")
        self.assertEqual(saved.section, "raw")
        self.assertEqual(saved.path, "raw/my-raw-note.md")
        self.assertEqual(saved.content, raw_payload)

        put_url, _token = mock_req.call_args_list[1].args
        put_payload = mock_req.call_args_list[1].kwargs["payload"]
        self.assertIn("/contents/raw/my-raw-note.md", put_url)
        self.assertEqual(put_payload["message"], "chore(raw): add my-raw-note.md")
        self.assertEqual(base64.b64decode(put_payload["content"]).decode("utf-8"), raw_payload)


class TestScratchpadAPI(unittest.TestCase):
    """Tests authenticated /api/scratchpad endpoints, Volume caching, and UI markers."""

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

    def test_requires_basic_auth(self):
        self.assertEqual(self.unauth_client.get("/api/scratchpad/notes").status_code, 401)
        self.assertEqual(self.unauth_client.post("/api/scratchpad/notes/refresh").status_code, 401)

    def test_ai_suggestion_endpoint_is_retired(self):
        self.assertIn(self.client.post("/api/scratchpad/suggest", json={"raw_text": "hi"}).status_code, (404, 405))

    def test_cached_catalog_manual_refresh_lazy_reads_and_direct_raw_commit(self):
        remote_raw = {"vps-dump.md": ("raw-sha1", "  raw line 1\n# raw h1 untouched")}
        list_mock = MagicMock()
        read_mock = MagicMock()
        commit_calls: list[dict] = []

        def fake_list(_owner, _token, *, section="raw"):
            return [
                ScratchpadNoteSummary(
                    section="raw", filename=fname, slug=fname[:-3], path=f"raw/{fname}",
                    title="Vps Dump", sha=sha, size=len(body),
                )
                for fname, (sha, body) in remote_raw.items()
            ]

        def fake_read(_owner, filename, _token, *, section="raw"):
            if filename not in remote_raw:
                raise FileNotFoundError("not found")
            sha, body = remote_raw[filename]
            return ScratchpadNoteDetail(
                section="raw", filename=filename, slug=filename[:-3], path=f"raw/{filename}",
                title="Vps Dump", content=body, sha=sha,
            )

        def fake_commit(_owner, *, title, content, token, section="raw"):
            commit_calls.append({"title": title, "content": content, "section": section})
            return ScratchpadSaveResult(
                section="raw", filename="quick-raw-brainstorm.md", slug="quick-raw-brainstorm",
                path="raw/quick-raw-brainstorm.md", title=title, sha="raw-sha2", content=content,
                html_url="https://github.com/sFactory0/config/blob/main/raw/quick-raw-brainstorm.md",
            )

        list_mock.side_effect = fake_list
        read_mock.side_effect = fake_read
        set_scratchpad_overrides(
            context_fn=lambda: ("sFactory0", "ghp_test"),
            store_fn=lambda: self.store,
            list_notes_fn=list_mock,
            read_note_fn=read_mock,
            commit_note_fn=fake_commit,
        )

        # 1. GET never calls GitHub when cache is empty
        empty_resp = self.client.get("/api/scratchpad/notes")
        self.assertEqual(empty_resp.status_code, 200)
        self.assertEqual(empty_resp.headers.get("cache-control"), "no-store")
        self.assertEqual(empty_resp.json()["config_repo"], "sFactory0/config")
        self.assertIsNone(empty_resp.json()["refreshed_at"])
        self.assertEqual(empty_resp.json()["raw"], [])
        self.assertNotIn("ideas", empty_resp.json())
        list_mock.assert_not_called()

        # 2. POST /notes/refresh fetches the Raw section and persists the cache
        refresh_resp = self.client.post("/api/scratchpad/notes/refresh")
        self.assertEqual(refresh_resp.status_code, 200)
        rdata = refresh_resp.json()
        self.assertIsNotNone(rdata["refreshed_at"])
        self.assertEqual([n["path"] for n in rdata["raw"]], ["raw/vps-dump.md"])
        self.assertEqual(list_mock.call_count, 1)

        # 3. Subsequent GET serves strictly from cache (0 GitHub calls)
        cached_resp = self.client.get("/api/scratchpad/notes")
        self.assertEqual(len(cached_resp.json()["raw"]), 1)
        self.assertEqual(list_mock.call_count, 1)

        # 4. Reading a note fetches once on cache miss, then serves the cached body
        first_read = self.client.get("/api/scratchpad/notes/vps-dump.md?section=raw")
        self.assertEqual(first_read.status_code, 200)
        self.assertEqual(first_read.json()["content"], "  raw line 1\n# raw h1 untouched")
        self.assertEqual(read_mock.call_count, 1)
        self.assertEqual(self.client.get("/api/scratchpad/notes/vps-dump.md?section=raw").status_code, 200)
        self.assertEqual(read_mock.call_count, 1)

        # 5. Refresh with unchanged SHA keeps cached body; changed SHA invalidates & re-fetches
        self.client.post("/api/scratchpad/notes/refresh")
        self.client.get("/api/scratchpad/notes/vps-dump.md?section=raw")
        self.assertEqual(read_mock.call_count, 1)
        remote_raw["vps-dump.md"] = ("raw-sha1-v2", "updated raw content")
        self.client.post("/api/scratchpad/notes/refresh")
        updated_read = self.client.get("/api/scratchpad/notes/vps-dump.md?section=raw")
        self.assertEqual(updated_read.json()["content"], "updated raw content")
        self.assertEqual(read_mock.call_count, 2)

        # 6. Validation errors: unknown files, bad names, and the retired Ideas section
        self.assertEqual(self.client.get("/api/scratchpad/notes/missing.md?section=raw").status_code, 404)
        self.assertEqual(self.client.get("/api/scratchpad/notes/BAD_FILE").status_code, 400)
        self.assertEqual(self.client.get("/api/scratchpad/notes/vps-dump.md?section=ideas").status_code, 422)

        # 7. Commit Raw preserves exact text verbatim and updates the cache
        reads_before = read_mock.call_count
        verbatim_raw = "  Quick raw brainstorm\n  keep exact indent"
        save_raw = self.client.post(
            "/api/scratchpad/notes",
            json={"title": "", "content": verbatim_raw, "section": "raw", "mode": "raw"},
        )
        self.assertEqual(save_raw.status_code, 201)
        self.assertEqual(commit_calls[-1]["section"], "raw")
        self.assertEqual(commit_calls[-1]["title"], "Quick raw brainstorm")
        self.assertEqual(commit_calls[-1]["content"], verbatim_raw)
        self.assertEqual(save_raw.json()["path"], "raw/quick-raw-brainstorm.md")
        cached_raw_read = self.client.get("/api/scratchpad/notes/quick-raw-brainstorm.md?section=raw")
        self.assertEqual(cached_raw_read.status_code, 200)
        self.assertEqual(cached_raw_read.json()["content"], verbatim_raw)
        self.assertEqual(read_mock.call_count, reads_before)

    def test_dashboard_scratchpad_has_raw_and_issues_only_and_image_installs_opencode(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)

        web_root = Path(__file__).resolve().parents[2] / "dashboard" / "apps" / "web"
        scratchpad_tsx = (web_root / "app" / "scratchpad" / "page.tsx").read_text(encoding="utf-8")
        provider_tsx = (web_root / "components" / "dashboard-provider.tsx").read_text(encoding="utf-8")
        combined = scratchpad_tsx + "\n" + provider_tsx
        for marker in (
            "Scratchpad",
            "scratchpad-subtab-raw",
            "scratchpad-subtab-issues",
            "scratchpad-raw-composer",
            "scratchpad-raw-submit-btn",
            "/api/scratchpad/notes/refresh",
        ):
            self.assertIn(marker, combined)
        for retired in ("scratchpad-subtab-ideas", "scratchpad-ideas-composer", "/api/scratchpad/suggest", "ScratchpadSuggestionModal"):
            self.assertNotIn(retired, combined)
        dockerfile_path = Path(__file__).resolve().parents[1] / "Dockerfile"
        df_text = dockerfile_path.read_text(encoding="utf-8")
        self.assertIn("ca-certificates", df_text)
        self.assertIn("opencode.ai/v2/install", df_text)
        self.assertIn("/usr/local/bin/opencode", df_text)


if __name__ == "__main__":
    unittest.main()
