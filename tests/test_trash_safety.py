"""Trashed photos keep their records through interruptions, new files and library moves."""

from __future__ import annotations

import isolated_data  # noqa: F401
import shutil
import sqlite3
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import file_moves
import test_server
from photo_index import scan_library


class TrashSafetyTestCase(unittest.TestCase):
    """Two synthetic photos behind a running server; the first has a person and a rating."""

    get = test_server.ServerWorkflowTests.get
    post = test_server.ServerWorkflowTests.post
    json_response = test_server.ServerWorkflowTests.json_response
    tearDown = test_server.ServerWorkflowTests.tearDown

    def setUp(self):
        test_server.ServerWorkflowTests.setUp(self)
        self.other = self.library / "other.jpg"
        Image.new("RGB", (32, 24), (200, 10, 10)).save(self.other, quality=92)
        self.scan()
        self.send("/api/rating", ids=[self.asset_id], rating=5)
        self.sql("INSERT INTO people(name) VALUES ('Avery Sample')")
        self.sql("INSERT INTO asset_people(asset_id,person_id,state,source,updated_at) "
                 "SELECT ?, id, 'confirmed', 'manual', '2026-01-01' FROM people", self.asset_id)
        self.original = self.photo.read_bytes()

    def send(self, path, **body):
        return self.json_response(self.post(path, body))

    def sql(self, statement, *values):
        con = sqlite3.connect(self.database)
        try:
            with con:
                return con.execute(statement, values).fetchall()
        finally:
            con.close()

    def scan(self):
        self.assertEqual(scan_library(self.library, self.database, quiet=True), 0)

    def record(self, asset_id=None):
        """(relative path, in the bin, people, rating) for one photo."""
        asset_id = asset_id or self.asset_id
        found = self.sql("SELECT relative_path, in_review_bin FROM assets WHERE id=?", asset_id)
        if not found:
            return None
        relative, binned = found[0]
        people = self.sql("SELECT COUNT(*) FROM asset_people WHERE asset_id=?", asset_id)[0][0]
        rating = self.sql("SELECT rating FROM asset_ratings WHERE relative_path=?", relative)
        return relative, binned, people, rating[0][0] if rating else 0

    def bin_files(self):
        return [path for path in self.photo_search.review_bin_root().rglob("*") if path.is_file()]

    def refused(self, path, **body):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post(path, body)
        self.assertEqual(caught.exception.code, 400)
        caught.exception.close()


class InterruptedMoves(TrashSafetyTestCase):
    def cut_off_after_the_move(self):
        """What is left when LensLedger closes between a move and its record."""
        from photo_index import connect

        handler = self.photo_search.SearchHandler
        helper = handler.__new__(handler)
        con = connect(self.database)
        con.execute("BEGIN IMMEDIATE")
        asset = con.execute("SELECT * FROM assets WHERE id=?", (self.asset_id,)).fetchone()
        helper._move_asset_to_review_bin(con, asset, [])
        con.rollback()
        con.close()
        self.assertFalse(self.photo.exists())

    def test_the_move_is_noted_before_the_file_is_touched(self):
        with patch.object(self.photo_search.shutil, "move", side_effect=SystemExit):
            with self.assertRaises(Exception):
                self.post("/api/review-bin", {"id": self.asset_id})
        self.assertEqual([entry["from"] for entry in file_moves.pending(self.database)],
                         [str(self.photo.resolve())])

    def test_a_move_cut_off_before_its_record_is_undone(self):
        self.cut_off_after_the_move()

        report = file_moves.settle(self.database)

        self.assertEqual(self.photo.read_bytes(), self.original)
        self.assertEqual(self.record(), (self.photo.name, 0, 1, 5))
        self.assertEqual(len(report), 1)
        self.assertEqual(file_moves.pending(self.database), [])

    def test_a_scan_settles_it_before_deciding_what_is_missing(self):
        self.cut_off_after_the_move()

        self.photo_search._run_library_scan_job(
            self.photo_search.SearchHandler, self.library.resolve(), self.database, "now")

        self.assertTrue(self.photo.is_file())
        self.assertEqual(self.record(), (self.photo.name, 0, 1, 5))

    def test_a_finished_move_is_left_alone_and_crossed_off(self):
        self.send("/api/review-bin", id=self.asset_id)
        self.assertEqual(file_moves.pending(self.database), [])
        file_moves.note(self.database, self.photo, self.bin_files()[0])

        self.assertEqual(file_moves.settle(self.database), [])

        self.assertFalse(self.photo.exists())
        self.assertEqual(len(self.bin_files()), 1)

    def test_nothing_is_overwritten_when_another_file_has_taken_the_place(self):
        self.cut_off_after_the_move()
        Image.new("RGB", (8, 8), (1, 2, 3)).save(self.photo)
        newcomer = self.photo.read_bytes()

        report = file_moves.settle(self.database)

        self.assertEqual(self.photo.read_bytes(), newcomer)
        self.assertEqual(len(self.bin_files()), 1)
        self.assertIn("left in place", report[0])


class ANewFileAtATrashedPhotosPath(TrashSafetyTestCase):
    def setUp(self):
        super().setUp()
        self.review_id = self.send("/api/review-bin", id=self.asset_id)["review_id"]
        Image.new("RGB", (40, 30), (9, 200, 90)).save(self.photo, quality=90)
        self.scan()
        self.new_id = self.sql("SELECT id FROM assets WHERE relative_path=?", self.photo.name)[0][0]

    def test_it_gets_a_record_of_its_own(self):
        self.assertNotEqual(self.new_id, self.asset_id)
        self.assertEqual(self.record(self.new_id), (self.photo.name, 0, 0, 0))
        relative, binned, people, rating = self.record()
        self.assertEqual((binned, people, rating), (1, 1, 5))
        self.assertNotEqual(relative, self.photo.name)
        self.scan()
        self.assertEqual(self.record(self.new_id), (self.photo.name, 0, 0, 0))

    def test_emptying_the_trash_leaves_it_alone(self):
        self.send("/api/review-bin/empty")

        self.assertTrue(self.photo.is_file())
        self.assertEqual(self.record(self.new_id), (self.photo.name, 0, 0, 0))
        self.assertIsNone(self.record())

    def test_the_old_photo_comes_back_with_its_record_once_the_place_is_free(self):
        self.refused("/api/review-bin/restore", review_id=self.review_id)
        self.photo.unlink()

        self.send("/api/review-bin/restore", review_id=self.review_id)

        self.assertEqual(self.photo.read_bytes(), self.original)
        self.assertEqual(self.record(), (self.photo.name, 0, 1, 5))
        self.assertIsNone(self.record(self.new_id))
        self.scan()
        self.assertEqual(self.record(), (self.photo.name, 0, 1, 5))

    def test_both_can_be_in_the_trash_and_come_back_one_at_a_time(self):
        second = self.send("/api/review-bin", id=self.new_id)["review_id"]

        self.send("/api/review-bin/restore", review_id=self.review_id)

        self.assertEqual(self.record(), (self.photo.name, 0, 1, 5))
        self.photo.rename(self.library / "kept.jpg")
        self.scan()
        self.send("/api/review-bin/restore", review_id=second)
        self.assertEqual(self.record(self.new_id)[:2], (self.photo.name, 0))


class RestoringElsewhere(TrashSafetyTestCase):
    def test_a_photo_moved_back_by_hand_is_listed_again_with_its_record(self):
        self.send("/api/review-bin", id=self.asset_id)
        shutil.move(str(self.bin_files()[0]), str(self.photo))

        self.scan()

        self.assertEqual(self.record(), (self.photo.name, 0, 1, 5))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM review_bin WHERE restored_at IS NULL"), [(0,)])

    def test_a_trashed_photo_is_restored_after_the_library_has_moved(self):
        review_id = self.send("/api/review-bin", id=self.asset_id)["review_id"]
        moved = self.root / "photos moved"
        shutil.move(str(self.library), str(moved))
        self.photo_search.SearchHandler.current_library = (moved.resolve(), self.database)

        self.send("/api/review-bin/restore", review_id=review_id)

        self.assertEqual((moved / self.photo.name).read_bytes(), self.original)
        self.assertEqual(self.record(), (self.photo.name, 0, 1, 5))

    def test_a_restore_that_cannot_be_recorded_puts_the_file_back_in_the_trash(self):
        review_id = self.send("/api/review-bin", id=self.asset_id)["review_id"]

        with patch.object(self.photo_search, "rebuild_search_row",
                          side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.post("/api/review-bin/restore", {"review_id": review_id})
        caught.exception.close()

        self.assertFalse(self.photo.exists())
        self.assertEqual(len(self.bin_files()), 1)
        self.assertEqual(self.record()[1], 1)
        self.assertEqual(file_moves.pending(self.database), [])


if __name__ == "__main__":
    unittest.main()
