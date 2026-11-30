"""Tests for FactoryStateStore and FactoryStateClient Scratchpad Catalog Cache seam."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from sandbox.apps import CachedScratchpadNote, FactoryStateStore
from sandbox.apps._scratchpad_cache import ScratchpadCatalogCache
from sandbox.apps._state_rpc import FactoryStateClient, dispatch_state_operation


def _raw(filename="dump.md", sha="r-1", title="Dump"):
    slug = filename[:-3]
    return CachedScratchpadNote(section="raw", filename=filename, slug=slug, path=f"raw/{filename}",
                                title=title, sha=sha, size=10)


class TestScratchpadCatalogCacheStore(unittest.TestCase):
    """Tests persisted Scratchpad Catalog Cache and Factory State Authority RPC parity."""

    def test_store_persists_raw_and_prunes_stale_bodies_on_refresh(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))

            empty = store.get_scratchpad_catalog()
            self.assertEqual(empty.raw, [])
            self.assertEqual(empty.bodies, {})

            raw = _raw()
            store.record_scratchpad_commit("org/config", raw, "raw body\n")
            loaded = store.get_scratchpad_catalog()
            self.assertEqual(len(loaded.raw), 1)
            self.assertIn("raw/dump.md", loaded.bodies)

            same = store.save_scratchpad_catalog("org/config", "2026-11-26T17:00:00+00:00", [raw])
            self.assertIn("raw/dump.md", same.bodies)
            changed = store.save_scratchpad_catalog(
                "org/config", "2026-11-26T17:01:00+00:00", [raw.model_copy(update={"sha": "r-2"})])
            self.assertNotIn("raw/dump.md", changed.bodies)

            switched = store.save_scratchpad_catalog("other/config", "2026-11-26T17:02:00+00:00", [])
            self.assertEqual(switched.bodies, {})
            reopened = FactoryStateStore(root_dir=Path(tmpdir)).get_scratchpad_catalog()
            self.assertEqual(reopened.config_repo, "other/config")

    def test_legacy_idea_note_data_in_a_stored_catalog_is_ignored(self):
        legacy = {
            "config_repo": "org/config", "refreshed_at": None,
            "ideas": [{"section": "ideas", "filename": "old.md", "slug": "old", "path": "scratchpad/old.md",
                       "title": "Old", "sha": "s", "size": 1}],
            "raw": [_raw().model_dump()],
            "bodies": {"scratchpad/old.md": {"sha": "s", "content": "# Old", "title": "Old"},
                       "raw/dump.md": {"sha": "r-1", "content": "raw", "title": "Dump"}},
        }
        catalog = ScratchpadCatalogCache.model_validate(legacy)
        self.assertEqual([n.filename for n in catalog.raw], ["dump.md"])
        self.assertFalse(hasattr(catalog, "ideas"))
        refreshed = ScratchpadCatalogCache().__class__.model_validate(legacy)
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            store.save_scratchpad_catalog("org/config", "t", refreshed.raw)
            commit = store.record_scratchpad_commit("org/config", _raw("new.md", "n-1", "New"), "new")
            self.assertEqual(sorted(commit.bodies), ["raw/new.md"])

    def test_factory_state_client_seam_handles_all_scratchpad_operations(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            client = FactoryStateClient(lambda op, args, kwargs: dispatch_state_operation(store, op, args, kwargs))

            raw_note = _raw("log.md", "s1", "Log")
            client.save_scratchpad_catalog("org/config", "2026-11-26T17:00:00+00:00", [raw_note])
            client.cache_scratchpad_body("org/config", raw_note, "raw log")
            client.record_scratchpad_commit("org/config", _raw("arch.md", "s2", "Arch"), "arch body")

            catalog = client.get_scratchpad_catalog()
            self.assertEqual([n.filename for n in catalog.raw], ["arch.md", "log.md"])
            self.assertEqual(catalog.bodies["raw/log.md"].content, "raw log")
            self.assertEqual(catalog.bodies["raw/arch.md"].content, "arch body")


if __name__ == "__main__":
    unittest.main()
