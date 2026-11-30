"""A write that never recorded finishing is cleared when the photo checks out,
and otherwise offers its choice beside the photo."""

from __future__ import annotations

import isolated_data  # noqa: F401
import shutil
import unittest

from PIL import Image

from test_auto_write import PEOPLE, AutoWriteTestCase


class UnfinishedWriteTestCase(AutoWriteTestCase):
    def add_person(self):
        self.send("/api/person/add", id=self.asset_id, name="Orla Brightwater")

    def unfinished(self, copy=True):
        """Record a write that never finished, with a safety copy of the photo
        as it is now. Returns where that copy is, or would be."""
        path = self.data / "Metadata Backups" / "unfinished.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        if copy:
            shutil.copy2(self.photo, path)
        self.sql(
            """INSERT INTO metadata_publications
               (asset_id,relative_path,backup_path,before_json,after_json,operation,published_at)
               VALUES (?,?,?,'{}','{}','write_tags','2026-01-01T00:00:00+00:00')""",
            self.asset_id, self.photo.name, str(path))
        return path

    def open_records(self):
        return self.sql("SELECT COUNT(*) FROM metadata_publications "
                        "WHERE completed_at IS NULL AND restored_at IS NULL")[0][0]

    def damage_picture(self):
        Image.new("RGB", (40, 30), (9, 200, 90)).save(self.photo, quality=90)
        return self.photo.read_bytes()

    def listed(self):
        return self.json_response(self.get("/api/write-queue/status?detail=1"))["failures"]

    def sweep(self):
        self.photo_search._settle_unfinished_writes(self.database, self.library)


class ClearedWithoutAsking(UnfinishedWriteTestCase):
    def test_a_write_that_never_reached_the_photo(self):
        self.unfinished()
        self.add_person()

        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])
        self.assertEqual(self.open_records(), 0)
        self.assertEqual(self.queue(), [])

    def test_a_write_that_changed_tags_and_left_the_picture_alone(self):
        self.unfinished()
        self.put_in_file("-XMP-dc:Subject=harbour")
        self.add_person()

        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])
        self.assertEqual(self.open_records(), 0)

    def test_a_write_whose_safety_copy_is_gone(self):
        self.unfinished(copy=False)
        self.add_person()

        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])
        self.assertEqual(self.open_records(), 0)

    def test_a_photo_already_listed_is_written_after_a_restart(self):
        self.add_person()
        self.unfinished(copy=False)
        self.sql("UPDATE tag_write_queue SET error='an earlier write was cut off'")

        self.sweep()
        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])
        self.assertEqual(self.listed(), [])


class LeftForThePerson(UnfinishedWriteTestCase):
    def setUp(self):
        super().setUp()
        self.original = self.photo.read_bytes()
        self.unfinished()
        self.changed = self.damage_picture()

    def test_a_changed_picture_is_listed_with_both_choices(self):
        self.sweep()

        item = self.listed()[0]
        self.assertTrue(item["unfinished"])
        self.assertTrue(item["can_restore"])
        self.assertFalse(item["repairable"])
        self.assertIn("no longer matches", item["error"])
        self.assertEqual(self.photo.read_bytes(), self.changed)

    def test_it_is_not_written_over(self):
        self.add_person()

        self.write_queued()

        self.assertEqual(self.photo.read_bytes(), self.changed)
        self.assertEqual(self.open_records(), 1)

    def test_keeping_the_photo_writes_it(self):
        self.add_person()
        self.sweep()

        self.send("/api/publish/interrupted", action="keep", id=self.asset_id)
        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])
        self.assertEqual(self.listed(), [])

    def test_putting_back_the_safety_copy(self):
        self.sweep()

        self.send("/api/publish/interrupted", action="restore", id=self.asset_id)

        self.assertEqual(self.photo.read_bytes(), self.original)
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.open_records(), 0)

    def test_a_choice_for_another_photo_leaves_this_one(self):
        self.send("/api/publish/interrupted", action="keep", id=self.asset_id + 1000)

        self.assertEqual(self.open_records(), 1)

    def test_a_missing_photo_can_be_put_back(self):
        self.photo.unlink()
        self.sweep()
        self.assertIn("no longer in its folder", self.listed()[0]["error"])

        self.send("/api/publish/interrupted", action="restore", id=self.asset_id)

        self.assertEqual(self.photo.read_bytes(), self.original)


class TryingAgain(UnfinishedWriteTestCase):
    def test_a_listed_photo_is_queued_again(self):
        self.add_person()
        with self.failing_write("Not a valid JPG"):
            self.write_queued()
        self.assertNotIn("unfinished", self.listed()[0])

        self.send("/api/write-queue/retry", id=self.asset_id)
        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])
        self.assertEqual(self.listed(), [])


if __name__ == "__main__":
    unittest.main()
