from __future__ import annotations

import isolated_data  # noqa: F401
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


class ScanFixture(unittest.TestCase):
    """A generated library in which each photo is given details of its own."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.environment = patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": str(self.root / "data")})
        self.environment.start()
        self.library = self.root / "photos"
        self.database = self.root / "library.sqlite3"

    def tearDown(self):
        self.environment.stop()
        self.temporary.cleanup()

    def add(self, rel: str, shade: int, second: int = 0):
        """Photos of one shade have the same bytes; ``second`` sets the modification time."""
        path = self.library / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (16, 16), (shade * 25, 30, 40)).save(path)
        os.utime(path, ns=(10**18 + second * 10**9, 10**18 + second * 10**9))

    def move(self, source: str, target: str):
        (self.library / target).parent.mkdir(parents=True, exist_ok=True)
        (self.library / source).rename(self.library / target)

    def scan(self, **kwargs):
        return photo_index.scan_library(self.library, self.database, quiet=True, **kwargs)

    def query(self, sql, values=()):
        con = sqlite3.connect(self.database)
        try:
            return con.execute(sql, values).fetchall()
        finally:
            con.close()

    def scan_and_record(self):
        """Index the photos, then give each a tag, a person, a rating and a subject."""
        self.assertEqual(self.scan(), 0)
        con = photo_index.connect(self.database)
        self.ids = {}
        for asset_id, rel in con.execute("SELECT id, relative_path FROM assets ORDER BY id").fetchall():
            self.ids[rel] = asset_id
            photo_index.set_source_tags(con, asset_id, "embedded_xmp", [f"tag {rel}"])
            person = con.execute("INSERT INTO people(name) VALUES (?)", (f"Invented {asset_id}",)).lastrowid
            con.execute(
                "INSERT INTO asset_people(asset_id, person_id, state, source, updated_at) "
                "VALUES (?, ?, 'confirmed', 'test', 'now')", (asset_id, person))
            con.execute("INSERT INTO asset_ratings(relative_path, rating, updated_at) VALUES (?, ?, 'now')",
                        (rel, 1 + asset_id % 5))
            con.execute("INSERT INTO asset_annotations(relative_path, subject) VALUES (?, ?)",
                        (rel, f"subject {rel}"))
            photo_index.apply_asset_annotation(con, asset_id, rel)
            photo_index.rebuild_search_row(con, asset_id)
        con.commit()
        con.close()

    def details(self, rel: str):
        return (
            self.query("SELECT a.id, t.name FROM assets a JOIN asset_tags x ON x.asset_id=a.id "
                       "JOIN tags t ON t.id=x.tag_id WHERE a.relative_path=? "
                       "AND x.source IN ('embedded_xmp', 'subject') ORDER BY t.name", (rel,)),
            self.query("SELECT p.name FROM assets a JOIN asset_people ap ON ap.asset_id=a.id "
                       "JOIN people p ON p.id=ap.person_id WHERE a.relative_path=?", (rel,)),
            self.query("SELECT rating FROM asset_ratings WHERE relative_path=?", (rel,)),
            self.query("SELECT subject FROM asset_annotations WHERE relative_path=?", (rel,)),
        )

    def assert_kept(self, moves: dict[str, str]):
        """Each photo recorded at an old path has all its details at the new one."""
        for old, new in moves.items():
            asset_id = self.ids[old]
            self.assertEqual(self.details(new), (
                [(asset_id, f"subject {old}"), (asset_id, f"tag {old}")],
                [(f"Invented {asset_id}",)],
                [(1 + asset_id % 5,)],
                [(f"subject {old}",)],
            ), f"{old} -> {new}")
        self.assertEqual(
            self.query("SELECT asset_id, path FROM search_fts ORDER BY asset_id"),
            self.query("SELECT id, relative_path FROM assets ORDER BY id"))

    def paths(self):
        return sorted(row[0] for row in self.query("SELECT relative_path FROM assets"))


class IdenticalCopyMoveTests(ScanFixture):
    """Moved copies with the same bytes and modification time each keep their own details."""

    names = ["one.jpg", "three.jpg", "two.jpg"]

    def copies(self, folder: str = "before", names: list[str] | None = None):
        for name in names or self.names:
            self.add(f"{folder}/{name}", 1)

    def test_a_renamed_folder_of_identical_photos_keeps_every_photos_details(self):
        self.copies()
        self.scan_and_record()
        (self.library / "before").rename(self.library / "after")

        self.assertEqual(self.scan(), 0)

        self.assert_kept({f"before/{name}": f"after/{name}" for name in self.names})
        self.assertEqual(self.query("SELECT changed, removed FROM runs ORDER BY id DESC LIMIT 1"), [(3, 0)])

    def test_a_paused_scan_does_not_lose_identical_photos(self):
        self.copies()
        self.scan_and_record()
        (self.library / "before").rename(self.library / "after")

        self.assertEqual(self.scan(should_cancel=pause_from_call(3)), 3)
        self.assertEqual(self.scan(), 0)

        self.assert_kept({f"before/{name}": f"after/{name}" for name in self.names})

    def test_identical_photos_with_one_name_are_told_apart_by_the_folders_above(self):
        self.add("first/day1/same.jpg", 1)
        self.add("second/day2/same.jpg", 1)
        self.scan_and_record()
        # In path order the new locations come the other way round.
        self.move("first/day1", "year/day1")
        self.move("second/day2", "archive/day2")

        self.assertEqual(self.scan(), 0)

        self.assert_kept({
            "first/day1/same.jpg": "year/day1/same.jpg",
            "second/day2/same.jpg": "archive/day2/same.jpg",
        })

    def test_identical_photos_that_were_all_renamed_each_keep_one_set_of_details(self):
        self.copies()
        self.scan_and_record()
        renamed = ["first.jpg", "second.jpg", "third.jpg"]
        for old, new in zip(self.names, renamed):
            self.move(f"before/{old}", f"after/{new}")

        self.assertEqual(self.scan(), 0)

        self.assert_kept({f"before/{old}": f"after/{new}" for old, new in zip(self.names, renamed)})

    def test_names_pair_identical_photos_whose_modification_times_changed(self):
        self.copies()
        self.scan_and_record()
        for second, name in enumerate(self.names, 5):
            self.move(f"before/{name}", f"after/{name}")
            os.utime(self.library / "after" / name, ns=(10**18 + second * 10**9,) * 2)

        self.assertEqual(self.scan(), 0)

        self.assert_kept({f"before/{name}": f"after/{name}" for name in self.names})

    def test_names_pair_moved_photos_whose_fingerprints_are_out_of_date(self):
        self.copies()
        self.scan_and_record()
        con = sqlite3.connect(self.database)
        with con:
            con.execute("UPDATE assets SET content_hash='out of date'")
        con.close()
        (self.library / "before").rename(self.library / "after")

        self.assertEqual(self.scan(), 0)

        self.assert_kept({f"before/{name}": f"after/{name}" for name in self.names})

    def test_the_copy_that_kept_its_name_gets_the_details_of_the_one_not_deleted(self):
        self.copies()
        self.scan_and_record()
        (self.library / "before" / "one.jpg").unlink()
        (self.library / "before").rename(self.library / "after")
        self.add("after/added copy.jpg", 1)

        self.assertEqual(self.scan(), 0)

        self.assert_kept({"before/three.jpg": "after/three.jpg", "before/two.jpg": "after/two.jpg"})

    def test_different_photos_are_not_paired_by_name(self):
        self.add("before/same.jpg", 1, second=1)
        self.add("other.jpg", 3, second=3)
        self.scan_and_record()
        (self.library / "before" / "same.jpg").unlink()
        self.add("after/same.jpg", 2, second=2)

        self.assertEqual(self.scan(), 0)

        self.assertNotEqual(
            self.query("SELECT id FROM assets WHERE relative_path='after/same.jpg'"),
            [(self.ids["before/same.jpg"],)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM asset_people"), [(1,)])


class MoveDuringScanTests(ScanFixture):
    """A photo moved while the scan is walking the library keeps its details."""

    folders = ["aaa", "mmm", "zzz"]

    def setUp(self):
        super().setUp()
        for shade, folder in enumerate(self.folders, 1):
            self.add(f"{folder}/{folder}.jpg", shade, second=shade)
        self.scan_and_record()

    def during_the_walk(self, call: int, action):
        """Run ``action`` once, before the walk reads its ``call``-th file."""
        calls: list[None] = []

        def should_cancel() -> bool:
            calls.append(None)
            if len(calls) == call:
                action()
            return False

        return should_cancel

    def moves(self, source: str, target: str):
        kept = {f"{folder}/{folder}.jpg": f"{folder}/{folder}.jpg" for folder in self.folders}
        kept[source] = target
        return kept

    def check_move_during_the_walk(self, call: int, source: str, target: str):
        self.assertEqual(
            self.scan(should_cancel=self.during_the_walk(call, lambda: self.move(source, target))), 0)

        self.assert_kept(self.moves(source, target))
        self.assertEqual(self.query("SELECT removed FROM runs ORDER BY id DESC LIMIT 1"), [(0,)])
        self.assertEqual(self.scan(), 0)
        self.assert_kept(self.moves(source, target))
        self.assertEqual(len(self.paths()), 3)

    def test_a_photo_moved_from_a_listed_folder_to_one_not_yet_listed_is_kept(self):
        self.check_move_during_the_walk(2, "aaa/aaa.jpg", "zzz/aaa.jpg")

    def test_a_photo_moved_from_a_folder_not_yet_listed_to_a_listed_one_is_kept(self):
        self.check_move_during_the_walk(2, "zzz/zzz.jpg", "aaa/zzz.jpg")

    def test_a_photo_renamed_into_a_new_folder_during_the_walk_is_kept(self):
        # The folder did not exist when the walk began, so the walk never lists it.
        self.check_move_during_the_walk(2, "zzz/zzz.jpg", "new/renamed.jpg")

    def test_a_pause_after_the_move_loses_nothing(self):
        calls: list[None] = []

        def move_then_pause() -> bool:
            calls.append(None)
            if len(calls) == 2:
                self.move("aaa/aaa.jpg", "zzz/aaa.jpg")
            return len(calls) == 4

        self.assertEqual(self.scan(should_cancel=move_then_pause), 3)
        self.assertEqual(self.paths(), [f"{folder}/{folder}.jpg" for folder in self.folders])

        self.assertEqual(self.scan(), 0)

        self.assert_kept(self.moves("aaa/aaa.jpg", "zzz/aaa.jpg"))

    def test_a_pause_while_looking_again_removes_nothing(self):
        calls: list[None] = []

        def move_then_pause() -> bool:
            calls.append(None)
            if len(calls) == 2:
                self.move("zzz/zzz.jpg", "aaa/zzz.jpg")
            # Two files are walked, so the third check is in the second look.
            return len(calls) == 3

        self.assertEqual(self.scan(should_cancel=move_then_pause), 3)
        self.assertEqual(self.paths(), [f"{folder}/{folder}.jpg" for folder in self.folders])

        self.assertEqual(self.scan(), 0)

        self.assert_kept(self.moves("zzz/zzz.jpg", "aaa/zzz.jpg"))

    def test_the_second_look_lets_other_work_write(self):
        (self.library / "mmm" / "mmm.jpg").unlink()
        self.add("aaa/added.jpg", 8, second=8)
        writes: list[None] = []

        def write_during_both_looks() -> bool:
            con = sqlite3.connect(self.database, timeout=0)
            try:
                con.execute("BEGIN IMMEDIATE")
                con.rollback()
                writes.append(None)
            except sqlite3.OperationalError:
                pass
            finally:
                con.close()
            return False

        self.assertEqual(self.scan(should_cancel=write_during_both_looks), 0)

        # Three files, walked twice. The new one is saved during the first walk,
        # which holds the database until the second begins.
        self.assertGreaterEqual(len(writes), 4)

    def edit(self, rel: str):
        """Change the contents and modification time, as another program's save does."""
        self.add(rel, 7, second=9)

    def assert_edited_photo_kept(self, old: str, new: str):
        # Tags read from the file are replaced by what the edited file holds, so
        # only what LensLedger recorded about the photo is compared.
        asset_id = self.ids[old]
        _tags, people, rating, subject = self.details(new)
        self.assertEqual(
            (self.query("SELECT id FROM assets WHERE relative_path=?", (new,)), people, rating, subject),
            ([(asset_id,)], [(f"Invented {asset_id}",)], [(1 + asset_id % 5,)], [(f"subject {old}",)]))
        self.assertEqual(len(self.paths()), 3)
        self.assertEqual(
            self.query("SELECT asset_id, path FROM search_fts ORDER BY asset_id"),
            self.query("SELECT id, relative_path FROM assets ORDER BY id"))

    def test_a_photo_edited_since_the_last_scan_and_moved_during_the_walk_is_kept(self):
        self.edit("aaa/aaa.jpg")
        move = self.during_the_walk(2, lambda: self.move("aaa/aaa.jpg", "zzz/aaa.jpg"))

        self.assertEqual(self.scan(should_cancel=move), 0)

        self.assert_edited_photo_kept("aaa/aaa.jpg", "zzz/aaa.jpg")
        self.assertEqual(self.scan(), 0)
        self.assert_edited_photo_kept("aaa/aaa.jpg", "zzz/aaa.jpg")

    def test_a_pause_after_an_edited_photo_moved_loses_nothing(self):
        self.edit("aaa/aaa.jpg")
        calls: list[None] = []

        def move_then_pause() -> bool:
            calls.append(None)
            if len(calls) == 2:
                self.move("aaa/aaa.jpg", "zzz/aaa.jpg")
            return len(calls) == 4

        self.assertEqual(self.scan(should_cancel=move_then_pause), 3)
        self.assertEqual(self.scan(), 0)

        self.assert_edited_photo_kept("aaa/aaa.jpg", "zzz/aaa.jpg")

    def test_an_edited_photo_moved_while_it_is_being_read_is_kept(self):
        self.edit("aaa/aaa.jpg")
        source = (self.library / "aaa" / "aaa.jpg").resolve()
        real = photo_index.extract_gps_coordinates

        def move_while_reading(path):
            if path == source:
                self.move("aaa/aaa.jpg", "zzz/aaa.jpg")
            return real(path)

        with patch.object(photo_index, "extract_gps_coordinates", move_while_reading):
            self.assertEqual(self.scan(), 0)

        self.assert_edited_photo_kept("aaa/aaa.jpg", "zzz/aaa.jpg")
        self.assertEqual(self.scan(), 0)
        self.assert_edited_photo_kept("aaa/aaa.jpg", "zzz/aaa.jpg")

    def test_a_copy_made_during_the_walk_is_new_and_the_original_keeps_its_details(self):
        copy = self.during_the_walk(
            2, lambda: shutil.copy2(self.library / "aaa" / "aaa.jpg", self.library / "zzz" / "copy.jpg"))

        self.assertEqual(self.scan(should_cancel=copy), 0)

        self.assert_kept({f"{folder}/{folder}.jpg": f"{folder}/{folder}.jpg" for folder in self.folders})
        self.assertEqual(len(self.paths()), 4)
        self.assertEqual(self.query("SELECT COUNT(*) FROM asset_people"), [(3,)])

    def test_a_photo_trashed_during_the_walk_is_not_matched_to_a_copy(self):
        shutil.copy2(self.library / "aaa" / "aaa.jpg", self.library / "zzz" / "copy.jpg")

        def trash():
            con = sqlite3.connect(self.database, timeout=0)
            with con:
                con.execute("UPDATE assets SET in_review_bin=1 WHERE id=?", (self.ids["aaa/aaa.jpg"],))
            con.close()
            (self.library / "aaa" / "aaa.jpg").rename(self.root / "trashed.jpg")

        self.assertEqual(self.scan(should_cancel=self.during_the_walk(2, trash)), 0)

        self.assertEqual(
            self.query("SELECT relative_path, in_review_bin FROM assets WHERE id=?",
                       (self.ids["aaa/aaa.jpg"],)),
            [("aaa/aaa.jpg", 1)])
        self.assertEqual(len(self.paths()), 4)

    def test_a_deleted_photo_is_still_removed(self):
        (self.library / "mmm" / "mmm.jpg").unlink()

        self.assertEqual(self.scan(), 0)

        self.assertEqual(self.paths(), ["aaa/aaa.jpg", "zzz/zzz.jpg"])
        self.assertEqual(
            self.query("SELECT scanned, removed FROM runs ORDER BY id DESC LIMIT 1"), [(2, 1)])


if __name__ == "__main__":
    unittest.main()
