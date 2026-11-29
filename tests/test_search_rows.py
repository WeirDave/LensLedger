from __future__ import annotations

import isolated_data  # noqa: F401
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import photo_index

OLD_VERSION = photo_index.SEARCH_REWRITE_VERSION - 1
COLUMNS = "asset_id, path, folder, tags, ocr_text, caption"


class SearchRowTests(unittest.TestCase):
    """A photo's row in the search table is found by its rowid, which is the photo's id."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.environment = patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": str(self.root / "data")})
        self.environment.start()
        self.library = self.root / "photos"
        self.library.mkdir()
        for index in range(4):
            Image.new("RGB", (16, 16), (index * 40, 30, 40)).save(self.library / f"photo{index}.jpg")
        self.database = self.root / "library.sqlite3"
        self.assertEqual(photo_index.scan_library(self.library, self.database, quiet=True), 0)
        con = photo_index.connect(self.database)
        self.ids = [row[0] for row in con.execute("SELECT id FROM assets ORDER BY id")]
        for asset_id in self.ids:
            photo_index.set_source_tags(con, asset_id, "embedded_xmp", [f"invented{asset_id}", "hidden"])
            con.execute("UPDATE text_data SET ocr_text=?, caption=? WHERE asset_id=?",
                        (f"sign{asset_id}", f"caption{asset_id}", asset_id))
            con.execute("INSERT INTO asset_tag_exclusions(relative_path, tag) "
                        "SELECT relative_path, 'hidden' FROM assets WHERE id=?", (asset_id,))
            photo_index.rebuild_search_row(con, asset_id)
        con.commit()
        con.close()
        self.expected = self.rows()

    def tearDown(self):
        self.environment.stop()
        self.temporary.cleanup()

    def query(self, sql, values=()):
        con = sqlite3.connect(self.database)
        try:
            return con.execute(sql, values).fetchall()
        finally:
            con.close()

    def rows(self):
        return self.query(f"SELECT rowid, {COLUMNS} FROM search_fts ORDER BY rowid")

    def version(self):
        return self.query("PRAGMA user_version")[0][0]

    def matches(self, word):
        return [row[0] for row in self.query(
            "SELECT asset_id FROM search_fts WHERE search_fts MATCH ? ORDER BY asset_id", (word,))]

    def write_as_an_older_version(self, con, asset_id, tags):
        """What versions before the rowid one did: delete by asset_id, let SQLite pick the rowid."""
        con.execute("DELETE FROM search_fts WHERE asset_id=?", (asset_id,))
        con.execute(
            f"INSERT INTO search_fts({COLUMNS}) "
            "SELECT id, relative_path, folder, ?, '', '' FROM assets WHERE id=?", (tags, asset_id))

    def make_old(self):
        """Leave the database as an older version would: unrelated rowids, a twice-written
        row, a row whose photo is gone, and the older schema number."""
        con = sqlite3.connect(self.database)
        with con:
            for asset_id in reversed(self.ids):
                self.write_as_an_older_version(con, asset_id, "stale")
            con.execute(f"UPDATE search_fts SET rowid=rowid+100")
            con.execute(f"INSERT INTO search_fts({COLUMNS}) VALUES (?, 'twice.jpg', '.', 'stale', '', '')",
                        (self.ids[0],))
            con.execute(f"INSERT INTO search_fts({COLUMNS}) VALUES (9999, 'gone.jpg', '.', 'stale', '', '')")
            con.execute(f"PRAGMA user_version={OLD_VERSION}")
        con.close()

    def test_a_row_holds_the_photo_s_current_details_under_its_id(self):
        self.assertEqual([row[:2] for row in self.expected], [(i, i) for i in self.ids])
        first = self.ids[0]
        self.assertEqual(self.matches(f"invented{first}"), [first])
        self.assertEqual(self.matches(f"sign{first}"), [first])
        self.assertEqual(self.matches(f"caption{first}"), [first])
        self.assertEqual(self.matches("hidden"), [])
        self.assertEqual(self.version(), photo_index.SCHEMA_VERSION)

    def test_opening_an_older_database_rewrites_one_row_per_photo(self):
        self.make_old()

        photo_index.connect(self.database).close()

        self.assertEqual(self.rows(), self.expected)
        self.assertEqual(self.matches("stale"), [])
        self.assertEqual(self.version(), photo_index.SCHEMA_VERSION)

    def test_the_rewrite_happens_once(self):
        self.make_old()
        with patch.object(photo_index, "rewrite_search_table", wraps=photo_index.rewrite_search_table) as rewrite:
            photo_index.connect(self.database).close()
            photo_index.connect(self.database).close()

        self.assertEqual(rewrite.call_count, 1)

    def test_a_failed_rewrite_changes_nothing_and_the_next_opening_finishes_it(self):
        self.make_old()
        before = self.rows()

        with patch.object(photo_index, "INSERT_SEARCH_ROWS", "INSERT INTO no_such_table VALUES (1)"):
            with self.assertRaises(sqlite3.OperationalError):
                photo_index.connect(self.database)

        self.assertEqual(self.rows(), before)
        self.assertEqual(self.version(), OLD_VERSION)

        photo_index.connect(self.database).close()
        self.assertEqual(self.rows(), self.expected)

    def test_connections_opening_at_the_same_time_rewrite_once(self):
        self.make_old()
        count = 5
        seen: list[int] = []
        failures: list[Exception] = []
        read_version = photo_index._schema_version

        def remember(con):
            value = read_version(con)
            seen.append(value)
            return value

        def open_database():
            try:
                photo_index.connect(self.database).close()
            except Exception as exc:  # reported by the assertion below
                failures.append(exc)

        # Held until every connection has seen the old number and is waiting to write.
        blocker = sqlite3.connect(self.database)
        blocker.execute("BEGIN IMMEDIATE")
        with patch.object(photo_index, "_schema_version", remember), \
             patch.object(photo_index, "_broken_stream_cleared", True), \
             patch.object(photo_index, "rewrite_search_table",
                          wraps=photo_index.rewrite_search_table) as rewrite:
            threads = [threading.Thread(target=open_database) for _ in range(count)]
            for thread in threads:
                thread.start()
            deadline = time.monotonic() + 20
            while seen.count(OLD_VERSION) < count and time.monotonic() < deadline:
                time.sleep(0.01)
            waiting = seen.count(OLD_VERSION)
            blocker.rollback()
            blocker.close()
            for thread in threads:
                thread.join(60)

        self.assertEqual(waiting, count)
        self.assertEqual(failures, [])
        self.assertEqual(rewrite.call_count, 1)
        self.assertEqual(self.rows(), self.expected)

    def test_a_connection_already_open_sees_the_rewritten_table(self):
        self.make_old()
        other = sqlite3.connect(self.database)
        try:
            sql = "SELECT COUNT(*) FROM search_fts WHERE search_fts MATCH 'stale'"
            self.assertEqual(other.execute(sql).fetchone()[0], 6)

            photo_index.connect(self.database).close()

            self.assertEqual(other.execute(sql).fetchone()[0], 0)
        finally:
            other.close()

    def test_going_back_to_an_older_version_and_forward_again(self):
        gone, changed = self.ids[0], self.ids[1]
        con = sqlite3.connect(self.database)
        with con:
            con.execute(f"PRAGMA user_version={OLD_VERSION}")
            con.execute("DELETE FROM search_fts WHERE asset_id=?", (gone,))
            con.execute("DELETE FROM assets WHERE id=?", (gone,))
            self.write_as_an_older_version(con, changed, "written by the older version")
            con.execute(
                """INSERT INTO assets(path, relative_path, folder, filename, extension, media_type,
                                      size_bytes, mtime_ns, indexed_at)
                   VALUES ('added.jpg', 'added.jpg', '.', 'added.jpg', '.jpg', 'image', 1, 1, 'now')""")
            added = con.execute("SELECT id FROM assets WHERE filename='added.jpg'").fetchone()[0]
            self.write_as_an_older_version(con, added, "")
        con.close()
        self.assertNotEqual([r[0] for r in self.rows()], [r[1] for r in self.rows()])

        photo_index.connect(self.database).close()

        kept = [i for i in self.ids if i != gone] + [added]
        self.assertEqual([row[:2] for row in self.rows()], [(i, i) for i in kept])
        self.assertEqual(self.rows()[:-1], self.expected[1:])
        self.assertEqual(self.version(), photo_index.SCHEMA_VERSION)

    def test_rewriting_one_row_does_not_read_the_rest_of_the_table(self):
        con = photo_index.connect(self.database)
        try:
            con.executemany(
                "INSERT INTO search_fts(rowid, asset_id, path) VALUES (?, ?, 'other.jpg')",
                ((number, number) for number in range(1000, 6000)))
            steps = [0]

            def count_step():
                steps[0] += 1

            # Reading every row takes several virtual machine steps for each one.
            con.set_progress_handler(count_step, 1)
            photo_index.rebuild_search_row(con, self.ids[2])
            photo_index.delete_search_rows(con, [self.ids[3]])
            con.set_progress_handler(None, 1)
        finally:
            con.close()

        self.assertLess(steps[0], 2000)


if __name__ == "__main__":
    unittest.main()
