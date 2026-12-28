"""The catalog is copied before anything could remove much of it, and can be put back."""

from __future__ import annotations

import isolated_data  # noqa: F401
import datetime as dt
import json
import os
import sqlite3
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import catalog_backups
import photo_index
import photo_search
import test_server
from photo_index import scan_library


class CatalogBackupTestCase(unittest.TestCase):
    """A synthetic library behind a running server."""

    get = test_server.ServerWorkflowTests.get
    post = test_server.ServerWorkflowTests.post
    json_response = test_server.ServerWorkflowTests.json_response
    setUp = test_server.ServerWorkflowTests.setUp
    tearDown = test_server.ServerWorkflowTests.tearDown

    def sql(self, statement, *values):
        con = sqlite3.connect(self.database)
        try:
            with con:
                return con.execute(statement, values).fetchall()
        finally:
            con.close()

    def people(self):
        return [row[0] for row in self.sql("SELECT name FROM people ORDER BY name")]

    def add_person(self, name="Avery Sample"):
        self.sql("INSERT INTO people(name) VALUES (?)", name)

    def listing(self):
        return self.json_response(self.get("/api/database/backups"))["backups"]

    def copies(self, kind):
        return [item for item in self.listing() if item["kind"] == catalog_backups.KIND_LABELS[kind]]


class DailyCopies(CatalogBackupTestCase):
    def test_one_copy_a_day_from_each_version(self):
        first = catalog_backups.ensure_recent(self.database)
        self.assertTrue(first.is_file())
        self.assertIsNone(catalog_backups.ensure_recent(self.database), "one is enough for a day")

        with patch.object(catalog_backups, "APP_VERSION", "999.0.0"):
            self.assertIsNotNone(catalog_backups.ensure_recent(self.database),
                                 "a new version copies the catalog before using it")

    def test_a_day_old_copy_is_followed_by_another_and_only_seven_are_kept(self):
        made = [catalog_backups.create(self.database, "daily") for _ in range(9)]

        self.assertEqual(len(self.copies("daily")), 7)
        self.assertFalse(made[0].exists())
        self.assertTrue(made[-1].exists())
        later = dt.datetime.now() + dt.timedelta(hours=25)
        with patch.object(catalog_backups.dt, "datetime", wraps=dt.datetime) as clock:
            clock.now.return_value = later
            self.assertIsNotNone(catalog_backups.ensure_recent(self.database))

    def test_opening_leaves_a_daily_copy_for_later_but_not_a_new_versions(self):
        catalog_backups.create(self.database, "daily")
        later = dt.datetime.now() + dt.timedelta(hours=25)
        with patch.object(catalog_backups.dt, "datetime", wraps=dt.datetime) as clock, \
                patch.object(photo_search, "console_log"):
            clock.now.return_value = later
            photo_search._take_due_backup(self.database, opening=True)
            self.assertEqual(len(self.copies("daily")), 1)
            photo_search._take_due_backup(self.database)
            self.assertEqual(len(self.copies("daily")), 2)
            with patch.object(catalog_backups, "APP_VERSION", "999.0.0"):
                photo_search._take_due_backup(self.database, opening=True)
            self.assertEqual(len(self.copies("daily")), 3)

    def test_unfinished_writes_are_found_without_reading_every_write(self):
        plan = self.sql("""EXPLAIN QUERY PLAN
            SELECT DISTINCT asset_id, relative_path FROM metadata_publications
            WHERE completed_at IS NULL AND restored_at IS NULL AND asset_id IS NOT NULL""")
        self.assertIn("idx_metadata_publications_unfinished", str(plan))

    def test_an_empty_or_missing_database_is_not_copied(self):
        self.assertIsNone(catalog_backups.ensure_recent(self.root / "not there.sqlite3"))
        self.sql("DELETE FROM assets")
        self.assertIsNone(catalog_backups.ensure_recent(self.database))

    def test_a_copy_cut_off_by_an_older_version_does_not_count_as_todays(self):
        cut_off = catalog_backups.create(self.database, "daily")
        cut_off.write_bytes(cut_off.read_bytes()[:4096])
        journal = cut_off.with_name(cut_off.name + "-journal")
        journal.write_bytes(b"x")

        made = catalog_backups.ensure_recent(self.database)

        self.assertIsNotNone(made)
        self.assertEqual([item["name"] for item in self.copies("daily")], [made.name])
        self.assertTrue(cut_off.exists(), "it may still be being written")
        long_ago = time.time() - 2 * catalog_backups.ABANDONED_AFTER_SECONDS
        os.utime(cut_off, (long_ago, long_ago))
        catalog_backups.create(self.database, "daily")
        self.assertFalse(cut_off.exists())
        self.assertFalse(journal.exists())
        self.assertTrue(made.exists())

    def test_a_copy_has_no_backup_name_until_it_is_whole(self):
        written = []
        copy = catalog_backups._copy_database

        def record(source, destination):
            copy(source, destination)
            written.append(destination)
            self.assertEqual(self.copies("daily"), [])

        with patch.object(catalog_backups, "_copy_database", record):
            made = catalog_backups.ensure_recent(self.database)

        self.assertTrue(written[0].name.endswith(catalog_backups.PARTIAL))
        self.assertFalse(written[0].exists())
        self.assertTrue(made.is_file())

    def test_opening_says_that_it_is_copying_before_it_copies(self):
        said = []

        def copy(*_args):
            self.assertIn("keep this window open", said[0])
            return self.database

        with patch.object(photo_search, "console_log", said.append), \
                patch.object(catalog_backups, "create", copy):
            photo_search._take_due_backup(self.database, opening=True)
        self.assertEqual(len(said), 2)


class RestoringACopy(CatalogBackupTestCase):
    def test_restoring_puts_back_what_the_copy_held_and_keeps_what_it_replaced(self):
        self.add_person()
        self.sql("UPDATE text_data SET caption='A quiet pier', caption_state=1")
        copy = self.json_response(self.post("/api/database/backup", {}))
        self.sql("DELETE FROM people")
        self.sql("INSERT INTO tag_write_queue(asset_id, token, due_at) SELECT id, 'x', 0 FROM assets")
        name = Path(copy["path"]).name
        self.assertIn(name, [item["name"] for item in self.listing()])

        done = self.json_response(self.post("/api/database/restore", {"name": name}))

        self.assertEqual(self.people(), ["Avery Sample"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM tag_write_queue"), [(0,)])
        self.assertEqual(self.sql("SELECT caption, caption_state FROM text_data"),
                         [("A quiet pier", 2)], "a copy put back forces nothing into a photo")
        self.assertIn("backed up as", done["message"])
        replaced = self.copies("restore")
        self.assertEqual(len(replaced), 1)
        self.json_response(self.post("/api/database/restore", {"name": replaced[0]["name"]}))
        self.assertEqual(self.people(), [])

    def test_only_a_listed_copy_of_this_library_can_be_restored(self):
        stranger = self.root / "elsewhere.sqlite3"
        for name in (str(stranger), "../elsewhere.sqlite3", "made-up-20260101-000000-000000.sqlite3", ""):
            with self.assertRaises(urllib.error.HTTPError) as refused:
                self.post("/api/database/restore", {"name": name})
            self.assertEqual(refused.exception.code, 400)
            refused.exception.close()

    def test_a_copy_of_another_library_is_not_offered(self):
        other = Path(self.json_response(self.post("/api/database/backup", {}))["path"])
        con = sqlite3.connect(other)
        with con:
            con.execute("UPDATE assets SET path=?", (str(self.root / "another library" / "a.jpg"),))
        con.close()

        self.assertNotIn(other.name, [item["name"] for item in self.listing()])

    def test_a_damaged_catalog_can_still_be_replaced_from_a_copy(self):
        self.add_person()
        name = Path(self.json_response(self.post("/api/database/backup", {}))["path"]).name
        copy = self.data / "Database Backups" / name
        broken = self.root / "broken.sqlite3"
        broken.write_bytes(b"this is not a database" * 400)

        self.assertEqual(catalog_backups.keep_current(broken, "restore"), "")
        catalog_backups.replace_catalog(broken, copy)

        con = sqlite3.connect(broken)
        self.assertEqual(con.execute("SELECT name FROM people").fetchall(), [("Avery Sample",)])
        con.close()
        self.assertEqual(len(list(self.root.glob("broken.sqlite3.damaged-*"))), 1)


class LargeRemovals(CatalogBackupTestCase):
    def fill(self, count):
        for number in range(count):
            Image.new("RGB", (8, 8), (number * 7 % 255, 40, 90)).save(self.library / f"extra{number:02}.jpg")
        self.assertEqual(scan_library(self.library, self.database, quiet=True), 0)

    def remove_extras(self):
        for path in self.library.glob("extra*.jpg"):
            path.unlink()

    def test_removing_many_photos_is_preceded_by_a_copy_that_still_holds_them(self):
        self.fill(photo_index.LARGE_REMOVAL)
        self.remove_extras()

        self.assertEqual(scan_library(self.library, self.database, quiet=True), 0)

        self.assertEqual(self.sql("SELECT COUNT(*) FROM assets"), [(1,)])
        copy = self.copies("removal")
        self.assertEqual([item["photos"] for item in copy], [photo_index.LARGE_REMOVAL + 1])

    def test_removing_a_few_photos_needs_no_copy(self):
        self.fill(3)
        self.remove_extras()
        self.assertEqual(scan_library(self.library, self.database, quiet=True), 0)
        self.assertEqual(self.copies("removal"), [])

    def test_photos_stay_listed_if_the_copy_cannot_be_made(self):
        self.fill(photo_index.LARGE_REMOVAL)
        self.remove_extras()

        with patch.object(catalog_backups, "create", side_effect=OSError(28, "disk full")):
            with self.assertRaises(OSError) as refused:
                scan_library(self.library, self.database, quiet=True)

        self.assertIn("left in the index", str(refused.exception))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM assets"), [(photo_index.LARGE_REMOVAL + 1,)])


class TheSettingsPage(unittest.TestCase):
    def test_import_asks_before_it_replaces_anything(self):
        script = (Path(__file__).resolve().parent.parent / "web" / "js" / "settings.js").read_text(encoding="utf-8")
        body = script.split("importBtn.onclick=async()=>{")[1].split("};")[0]
        self.assertLess(body.index("askConfirm"), body.index("/api/settings/import"))


if __name__ == "__main__":
    unittest.main()
