"""Work that no longer happens while someone waits, and statements that stay true."""

from __future__ import annotations

import isolated_data  # noqa: F401
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import photo_duplicates
import photo_index
import test_server

REPOSITORY = Path(__file__).resolve().parent.parent


class FolderPictures(unittest.TestCase):
    def test_a_folders_pictures_are_found_by_index(self):
        with tempfile.TemporaryDirectory() as folder:
            con = photo_index.connect(Path(folder) / "catalog.sqlite3")
            try:
                plan = " ".join(str(row[3]) for row in con.execute(
                    "EXPLAIN QUERY PLAN SELECT id FROM assets WHERE folder='a' AND filename='b.jpg'"))
            finally:
                con.close()
        self.assertIn("idx_assets_folder_filename", plan)


class DuplicatesReadAhead(unittest.TestCase):
    def test_a_finished_scan_leaves_nothing_to_read_for_the_first_look(self):
        with tempfile.TemporaryDirectory() as folder:
            library = Path(folder) / "library"
            library.mkdir()
            Image.new("RGB", (16, 12), (1, 2, 3)).save(library / "a.jpg")
            (library / "copy of a.jpg").write_bytes((library / "a.jpg").read_bytes())
            database = Path(folder) / "catalog.sqlite3"
            self.assertEqual(photo_index.scan_library(library, database, quiet=True), 0)
            with photo_index.connect(database) as con:
                self.assertEqual(photo_duplicates.hash_candidates(con), 1)
            photo_duplicates._full_hash_cache.clear()
            with patch.object(photo_duplicates, "_full_hash", side_effect=AssertionError("read again")):
                with photo_index.connect(database) as con:
                    self.assertEqual(len(photo_duplicates.find_exact_duplicate_groups(con)), 1)


class TheServerKeepsWaitingShort(unittest.TestCase):
    get = test_server.ServerWorkflowTests.get
    post = test_server.ServerWorkflowTests.post
    json_response = test_server.ServerWorkflowTests.json_response
    setUp = test_server.ServerWorkflowTests.setUp
    tearDown = test_server.ServerWorkflowTests.tearDown

    def test_a_scan_started_from_the_page_compares_duplicates_afterwards(self):
        with patch.object(self.photo_search, "hash_duplicate_candidates") as ahead:
            self.photo_search._run_library_scan_job(
                self.photo_search.SearchHandler, self.library.resolve(), self.database, "now")
        ahead.assert_called_once()

    def test_the_database_is_checked_once_for_many_questions(self):
        self.photo_search._integrity_answers.clear()
        checks: list[str] = []

        class Counting:
            def __init__(self, con):
                self.con = con

            def execute(self, sql, *args):
                checks.append(sql)
                return self.con.execute(sql, *args)

        handler = self.photo_search.SearchHandler
        helper = handler.__new__(handler)
        with photo_index.connect(self.database) as con:
            for _ in range(5):
                self.assertEqual(helper._integrity(Counting(con)), "ok")
        self.assertEqual(checks, ["PRAGMA quick_check"])

    def test_the_thumbnail_store_is_trimmed_without_holding_a_request(self):
        started = threading.Event()
        release = threading.Event()

        def slow_prune(*_args):
            started.set()
            release.wait(5)
            return 0

        handler = self.photo_search.SearchHandler
        handler.thumbnail_writes = self.photo_search.THUMBNAIL_PRUNE_EVERY - 1
        helper = handler.__new__(handler)
        with patch.object(self.photo_search, "prune_thumbnail_cache", slow_prune):
            helper.keep_thumbnail(self.data / "Thumbnails" / "x" / "a.jpg", b"jpeg")
            self.assertTrue(started.wait(5))
            self.assertFalse(release.is_set(), "the write returned while trimming still ran")
            release.set()


class StatementsThatStayTrue(unittest.TestCase):
    def test_no_page_or_guide_says_originals_never_change_or_ratings_stay_here(self):
        texts = {name: (REPOSITORY / name).read_text(encoding="utf-8") for name in (
            "README.md", "docs/user-manual.md", "src/photo_search.py", "web/js/viewer.js")}
        for stale in ("Ratings stay in LensLedger", "never inside your photo folders",
                      "limited to supported JPEG files", "never confirm identities automatically"):
            for name, text in texts.items():
                self.assertNotIn(stale, text, name)

    def test_the_bundled_map_libraries_are_credited(self):
        notices = (REPOSITORY / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        self.assertIn("Leaflet 1.9.4", notices)
        self.assertIn("three.js r128", notices)


if __name__ == "__main__":
    unittest.main()
