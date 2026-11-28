from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import photo_index


class Stopped(BaseException):
    """Stands in for the program ending: the scan's own error handling does not catch it."""


def pause_from_call(number: int):
    calls: list[None] = []

    def should_cancel() -> bool:
        calls.append(None)
        return len(calls) >= number

    return should_cancel


class ScanMoveTests(unittest.TestCase):
    """Moved photos keep what is recorded about them however the scan that finds them ends."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.environment = patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": str(self.root / "data")})
        self.environment.start()
        self.library = self.root / "photos"
        (self.library / "before").mkdir(parents=True)
        self.names = [f"invented{index}.jpg" for index in range(4)]
        for index, name in enumerate(self.names):
            self.make_photo(self.library / "before" / name, index)
        self.database = self.root / "library.sqlite3"
        self.assertEqual(self.scan(), 0)
        self.ids = dict(self.query("SELECT filename, id FROM assets"))
        self.record_details()

    def tearDown(self):
        self.environment.stop()
        self.temporary.cleanup()

    def make_photo(self, path: Path, index: int):
        Image.new("RGB", (16, 16), (index * 25, 30, 40)).save(path)
        os.utime(path, ns=(10**18 + index * 10**9, 10**18 + index * 10**9))

    def record_details(self):
        con = photo_index.connect(self.database)
        person = con.execute("INSERT INTO people(name) VALUES ('Invented Person')").lastrowid
        for name, asset_id in self.ids.items():
            photo_index.set_source_tags(con, asset_id, "embedded_xmp", [f"tag {name}"])
            con.execute(
                "INSERT INTO asset_people(asset_id, person_id, state, source, updated_at) "
                "VALUES (?, ?, 'confirmed', 'test', 'now')", (asset_id, person))
            con.execute("INSERT INTO asset_annotations(relative_path, subject) VALUES (?, ?)",
                        (f"before/{name}", f"subject {name}"))
            photo_index.apply_asset_annotation(con, asset_id, f"before/{name}")
            photo_index.rebuild_search_row(con, asset_id)
        con.commit()
        con.close()

    def scan(self, **kwargs):
        return photo_index.scan_library(self.library, self.database, quiet=True, **kwargs)

    def interrupted_scan(self, **kwargs):
        opened = []
        real_connect = photo_index.connect

        def connect(path):
            opened.append(real_connect(path))
            return opened[-1]

        try:
            with patch.object(photo_index, "connect", connect), self.assertRaises(Stopped):
                self.scan(**kwargs)
        finally:
            # Whatever was not saved is lost, as it is when the program ends.
            for con in opened:
                con.close()

    def query(self, sql, values=()):
        con = sqlite3.connect(self.database)
        try:
            return con.execute(sql, values).fetchall()
        finally:
            con.close()

    def paths(self):
        return sorted(row[0] for row in self.query("SELECT relative_path FROM assets"))

    def move_folder(self, to: str = "after"):
        (self.library / "before").rename(self.library / to)

    def assert_details_kept(self, folder: str = "after"):
        for name, asset_id in self.ids.items():
            self.assertEqual(
                self.query("SELECT id FROM assets WHERE relative_path=?", (f"{folder}/{name}",)),
                [(asset_id,)], name)
            tags = {row[0] for row in self.query(
                "SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id WHERE at.asset_id=?",
                (asset_id,))}
            self.assertLessEqual({f"tag {name}", f"subject {name}"}, tags)
        self.assertEqual(
            self.query("SELECT COUNT(*) FROM asset_people WHERE state='confirmed'"), [(len(self.ids),)])
        self.assertEqual(
            self.query("SELECT asset_id, path FROM search_fts ORDER BY asset_id"),
            self.query("SELECT id, relative_path FROM assets ORDER BY id"))

    def test_a_paused_scan_after_a_folder_rename_loses_nothing(self):
        self.move_folder()

        self.assertEqual(self.scan(should_cancel=pause_from_call(3)), 3)
        self.assertEqual(self.paths(), [f"before/{name}" for name in self.names])
        self.assertEqual(self.scan(), 0)

        self.assertEqual(len(self.paths()), 4)
        self.assert_details_kept()
        self.assertEqual(self.query("SELECT changed, removed FROM runs ORDER BY id DESC LIMIT 1"), [(4, 0)])

    def test_pausing_at_any_point_of_the_walk_more_than_once_loses_nothing(self):
        self.move_folder()

        for call in (1, 4, 2):
            self.assertEqual(self.scan(should_cancel=pause_from_call(call)), 3)
        self.assertEqual(self.scan(), 0)

        self.assert_details_kept()

    def test_a_folder_renamed_only_in_letter_case_survives_a_paused_scan(self):
        self.move_folder("Before")

        self.assertEqual(self.scan(should_cancel=pause_from_call(3)), 3)
        self.assertEqual(self.scan(), 0)

        self.assertEqual(len(self.paths()), 4)
        self.assert_details_kept("Before")

    def test_a_scan_stopped_after_saving_part_of_the_walk_loses_nothing(self):
        self.move_folder()
        added = [f"added{index}.jpg" for index in range(4)]
        for index, name in enumerate(added, 5):
            self.make_photo(self.library / "after" / name, index)
        calls: list[None] = []

        def stop_before_the_last_file() -> bool:
            calls.append(None)
            if len(calls) == 8:
                raise Stopped
            return False

        with patch.object(photo_index, "SCAN_SAVE_EVERY", 2):
            self.interrupted_scan(should_cancel=stop_before_the_last_file)

        saved = self.paths()
        self.assertGreaterEqual(len(saved), 6, "new photos had been saved before the scan stopped")
        self.assertEqual([path for path in saved if "added" not in path],
                         [f"before/{name}" for name in self.names])

        self.assertEqual(self.scan(), 0)

        self.assertEqual(self.paths(), [f"after/{name}" for name in added + self.names])
        self.assert_details_kept()

    def test_a_scan_stopped_while_matching_moved_photos_changes_none_of_them(self):
        self.move_folder()
        real = photo_index.apply_asset_annotation
        calls: list[None] = []

        def stop_on_the_third(*args):
            calls.append(None)
            if len(calls) == 3:
                raise Stopped
            return real(*args)

        with patch.object(photo_index, "apply_asset_annotation", stop_on_the_third):
            self.interrupted_scan()

        self.assert_details_kept("before")

        self.assertEqual(self.scan(), 0)
        self.assert_details_kept()

    def test_a_copy_is_added_as_a_new_photo_and_the_original_is_untouched(self):
        (self.library / "aaa copies").mkdir()
        shutil.copy2(self.library / "before" / self.names[0], self.library / "aaa copies" / "copy.jpg")

        self.assertEqual(self.scan(), 0)

        self.assertEqual(len(self.paths()), 5)
        self.assert_details_kept("before")
        self.assertEqual(self.query(
            "SELECT COUNT(*) FROM asset_people WHERE asset_id IN (SELECT id FROM assets "
            "WHERE filename='copy.jpg')"), [(0,)])

    def test_pausing_while_the_unmatched_files_are_added_keeps_the_matches_and_removes_nothing(self):
        self.move_folder()
        shutil.copy2(self.library / "after" / self.names[0], self.library / "after" / "zzz copy.jpg")

        # Five files are walked, so the sixth check is before the first file is added.
        self.assertEqual(self.scan(should_cancel=pause_from_call(6)), 3)

        self.assertEqual(self.paths(), [f"after/{name}" for name in self.names])
        self.assert_details_kept()

        self.assertEqual(self.scan(), 0)
        self.assertEqual(len(self.paths()), 5)

    def test_a_photo_trashed_during_the_walk_is_not_matched_to_another_file(self):
        self.move_folder()
        name = self.names[0]
        done: list[None] = []

        def trash_during_the_walk() -> bool:
            if not done:
                done.append(None)
                con = sqlite3.connect(self.database, timeout=0)
                with con:
                    con.execute("UPDATE assets SET in_review_bin=1 WHERE filename=?", (name,))
                con.close()
            return False

        self.assertEqual(self.scan(should_cancel=trash_during_the_walk), 0)

        self.assertEqual(
            self.query("SELECT relative_path, in_review_bin FROM assets WHERE id=?", (self.ids[name],)),
            [(f"before/{name}", 1)])
        self.assertEqual(len(self.paths()), 5, "the file at the new path is added as a new photo")

    def test_a_changed_photo_trashed_while_it_is_being_read_stays_in_the_trash(self):
        photo = self.library / "before" / self.names[0]
        self.make_photo(photo, 9)
        real = photo_index.extract_gps_coordinates

        def trash_while_reading(path):
            con = sqlite3.connect(self.database, timeout=0)
            with con:
                con.execute("UPDATE assets SET in_review_bin=1 WHERE id=?", (self.ids[path.name],))
            con.close()
            path.rename(self.root / "trashed.jpg")
            return real(self.root / "trashed.jpg")

        with patch.object(photo_index, "extract_gps_coordinates", trash_while_reading):
            self.assertEqual(self.scan(), 0)

        self.assertEqual(
            self.query("SELECT in_review_bin FROM assets WHERE id=?", (self.ids[photo.name],)), [(1,)])

    def test_an_unchanged_rescan_lets_other_work_write_during_the_walk(self):
        writes: list[None] = []

        def write_during_the_walk() -> bool:
            con = sqlite3.connect(self.database, timeout=0)
            try:
                con.execute("BEGIN IMMEDIATE")
                con.rollback()
                writes.append(None)
            finally:
                con.close()
            return False

        self.assertEqual(self.scan(should_cancel=write_during_the_walk), 0)

        self.assertEqual(len(writes), 4)


if __name__ == "__main__":
    unittest.main()
