"""Moves between drives, damaged records, renamed libraries and second copies."""

from __future__ import annotations

import isolated_data  # noqa: F401
import errno
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import app_paths
import file_moves
import library_config
import photo_duplicates
import settings_config
import test_server
from photo_index import connect, scan_library


class TemporaryFolder(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()


class MovingBetweenDrives(TemporaryFolder):
    def setUp(self):
        super().setUp()
        self.source = self.root / "photo.jpg"
        self.source.write_bytes(b"picture" * 1000)
        self.destination = self.root / "elsewhere" / "photo.jpg"
        self.destination.parent.mkdir()

    def another_drive(self):
        """The first rename fails as it does when the target is on another drive."""
        real = os.rename
        calls = []

        def rename(source, destination):
            calls.append(source)
            if len(calls) == 1:
                raise OSError(errno.EXDEV, "not the same device")
            return real(source, destination)

        return patch.object(file_moves.os, "rename", rename)

    def assert_untouched(self):
        self.assertEqual(self.source.read_bytes(), b"picture" * 1000)
        self.assertEqual(list(self.destination.parent.iterdir()), [])

    def test_the_file_arrives_whole_and_the_original_goes(self):
        with self.another_drive():
            file_moves.safe_move(self.source, self.destination)
        self.assertEqual(self.destination.read_bytes(), b"picture" * 1000)
        self.assertFalse(self.source.exists())
        self.assertEqual([path.name for path in self.destination.parent.iterdir()], ["photo.jpg"])

    def test_a_full_disk_leaves_the_original_and_no_part_copy(self):
        def half(source, target, **kwargs):
            Path(target).write_bytes(b"pic")
            raise OSError(errno.ENOSPC, "disk full")

        with self.another_drive(), patch.object(file_moves.shutil, "copy2", half):
            with self.assertRaises(OSError):
                file_moves.safe_move(self.source, self.destination)
        self.assert_untouched()

    def test_a_copy_that_differs_is_thrown_away(self):
        def wrong(source, target, **kwargs):
            Path(target).write_bytes(b"other")

        with self.another_drive(), patch.object(file_moves.shutil, "copy2", wrong):
            with self.assertRaises(OSError):
                file_moves.safe_move(self.source, self.destination)
        self.assert_untouched()

    def test_nothing_already_there_is_replaced(self):
        self.destination.write_bytes(b"someone else")
        with self.assertRaises(FileExistsError):
            file_moves.safe_move(self.source, self.destination)
        self.assertEqual(self.destination.read_bytes(), b"someone else")


class TheSameFileUnderTwoNames(TemporaryFolder):
    def test_keep_best_does_not_move_the_second_name(self):
        library = self.root / "library"
        (library / "again").mkdir(parents=True)
        photo = library / "only.jpg"
        Image.new("RGB", (16, 12), (1, 2, 3)).save(photo)
        os.link(photo, library / "again" / "only.jpg")
        database = self.root / "catalog.sqlite3"
        self.assertEqual(scan_library(library, database, quiet=True), 0)
        with connect(database) as con:
            group = [dict(row) for row in con.execute("SELECT id FROM assets")]
            self.assertEqual(len(group), 2)
            self.assertEqual(photo_duplicates.plan_keep_best(con, [group]), [])


class SettingsThatCannotBeRead(TemporaryFolder):
    def setUp(self):
        super().setUp()
        patched = patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": str(self.root)})
        patched.start()
        self.addCleanup(patched.stop)
        settings_config.save_settings({"publish": {"auto_write": True, "backup_keep_days": 7}})
        self.path = settings_config.settings_file()

    def test_the_copy_from_the_last_save_stands_in(self):
        self.path.write_text("{ not finished", encoding="utf-8")
        loaded = settings_config.load_settings()
        self.assertEqual(loaded["publish"]["backup_keep_days"], 7)

    def test_with_neither_readable_nothing_is_written_to_photos_or_cleared(self):
        self.path.write_text("garbage", encoding="utf-8")
        app_paths._spare(self.path).write_text("garbage", encoding="utf-8")

        loaded = settings_config.load_settings()

        publish = loaded["publish"]
        self.assertEqual((publish["auto_write"], publish["keep_write_copies"],
                          publish["backup_keep_days"], publish["backup_max_gb"]), (False, True, 0, 0))
        self.assertFalse(loaded["ingest"]["enabled"])

    def test_a_first_run_has_the_ordinary_defaults(self):
        self.path.unlink()
        self.assertTrue(settings_config.load_settings()["publish"]["auto_write"])


class LibraryRecordsThatCannotBeRead(TemporaryFolder):
    def setUp(self):
        super().setUp()
        patched = patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": str(self.root / "data")})
        patched.start()
        self.addCleanup(patched.stop)
        self.library = self.root / "library"
        self.library.mkdir()
        library_config.save_library_state(self.library)
        self.state = library_config.library_state_file()

    def test_the_copy_keeps_the_list(self):
        self.state.write_text("", encoding="utf-8")
        self.assertEqual(library_config.load_library_state(), self.library)
        self.assertTrue(library_config.has_chosen_library())

    def test_a_damaged_record_is_set_aside_before_a_new_one_is_written(self):
        self.state.write_text("garbage", encoding="utf-8")
        app_paths._spare(self.state).write_text("garbage", encoding="utf-8")
        self.assertTrue(library_config.has_chosen_library(), "this is not a first run")

        library_config.save_library_state(self.library)

        self.assertEqual(self.state.with_suffix(".damaged").read_text(encoding="utf-8"), "garbage")
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["current_root"], str(self.library))


class ARenamedLibrary(TemporaryFolder):
    def test_its_database_and_photos_are_found_under_the_new_name(self):
        old = self.root / "Old name"
        old.mkdir()
        Image.new("RGB", (16, 12), (1, 2, 3)).save(old / "a.jpg")
        database = old / ".LensLedger" / "LensLedger-Old name.sqlite3"
        self.assertEqual(scan_library(old, database, quiet=True), 0)
        new = self.root / "New name"
        shutil.move(str(old), str(new))

        found = library_config.library_db_path(new)

        self.assertEqual(found.name, database.name)
        self.assertEqual(scan_library(new, found, quiet=True), 0)
        con = sqlite3.connect(found)
        self.assertEqual(con.execute("SELECT path FROM assets").fetchall(), [(str(new / "a.jpg"),)])
        con.close()

    def test_a_new_folder_still_gets_a_database_named_after_it(self):
        fresh = self.root / "Fresh"
        fresh.mkdir()
        self.assertEqual(library_config.library_db_path(fresh).name, "LensLedger-Fresh.sqlite3")


class OneServerToAPort(unittest.TestCase):
    def test_a_second_copy_cannot_take_the_same_port(self):
        import photo_search

        first = photo_search.LensLedgerHTTPServer(("127.0.0.1", 0), photo_search.SearchHandler)
        self.addCleanup(first.server_close)
        with self.assertRaises(OSError):
            photo_search.LensLedgerHTTPServer(("127.0.0.1", first.server_port), photo_search.SearchHandler)


class EmptyingTheTrash(unittest.TestCase):
    get = test_server.ServerWorkflowTests.get
    post = test_server.ServerWorkflowTests.post
    json_response = test_server.ServerWorkflowTests.json_response
    setUp = test_server.ServerWorkflowTests.setUp
    tearDown = test_server.ServerWorkflowTests.tearDown
    bin_two_photos = test_server.ServerWorkflowTests.bin_two_photos

    def test_a_file_in_use_does_not_stop_the_rest(self):
        self.bin_two_photos()
        real = Path.unlink

        def held(path, *args, **kwargs):
            if path.name == "second.jpg":
                raise PermissionError(13, "held")
            return real(path, *args, **kwargs)

        with patch.object(Path, "unlink", held):
            result = self.json_response(self.post("/api/review-bin/empty", {}))

        self.assertEqual((result["deleted"], result["refused"]), (1, 1))
        con = sqlite3.connect(self.database)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM review_bin").fetchone()[0], 1)
        con.close()


if __name__ == "__main__":
    unittest.main()
