"""Restoring, publishing and clearing safety copies never destroy the only copy."""

from __future__ import annotations

import isolated_data  # noqa: F401
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import metadata_backups
from test_auto_write import KEYWORDS, PEOPLE, AutoWriteTestCase


class SafeRestoreTestCase(AutoWriteTestCase):
    def setUp(self):
        super().setUp()
        self.put_in_file("-XMP-dc:Subject=From another program", f"-{PEOPLE}=Orla Brightwater")
        self.scan()
        self.original = self.photo.read_bytes()

    def publish(self, description="Typed by hand"):
        preview = self.send("/api/publish/preview", id=self.asset_id, description=description)
        return self.send("/api/publish", id=self.asset_id, description=description,
                         expected_after=preview["after"])

    def copies(self, label="before-"):
        root = self.data / "Metadata Backups"
        return sorted(path for path in root.rglob("*") if path.is_file() and f".{label}" in path.name)

    def records(self):
        return self.sql("SELECT completed_at IS NOT NULL, written_digest FROM metadata_publications ORDER BY id")

    def change_elsewhere(self):
        Image.new("RGB", (40, 30), (9, 200, 90)).save(self.photo, quality=90)
        return self.photo.read_bytes()


class RestoringAPhoto(SafeRestoreTestCase):
    def test_an_unchanged_photo_is_restored_without_a_question(self):
        self.publish()
        before = self.copies()

        result = self.send("/api/publish/restore", id=self.asset_id)

        self.assertTrue(result["ok"])
        self.assertEqual(self.photo.read_bytes(), self.original)
        self.assertEqual(self.copies(), before, "nothing extra needs saving")

    def test_a_photo_changed_since_the_write_is_only_replaced_after_a_yes(self):
        self.publish()
        newer = self.change_elsewhere()

        asked = self.send("/api/publish/restore", id=self.asset_id)

        self.assertTrue(asked["changed"])
        self.assertIn("has changed", asked["message"])
        self.assertEqual(self.photo.read_bytes(), newer, "asking changes nothing")

        done = self.send("/api/publish/restore", id=self.asset_id, confirm_changed=True)

        self.assertEqual(self.photo.read_bytes(), self.original)
        saved = self.copies("before-restore-")
        self.assertEqual([path.read_bytes() for path in saved], [newer])
        self.assertIn(saved[0].name, done["message"])
        self.assertEqual(list(self.library.glob(".lensledger-*")), [])

    def test_a_write_from_an_earlier_version_is_asked_about(self):
        self.publish()
        self.sql("UPDATE metadata_publications SET written_digest=''")

        asked = self.send("/api/publish/restore", id=self.asset_id)

        self.assertTrue(asked["changed"])
        self.assertIn("cannot tell", asked["message"])

    def test_putting_back_an_interrupted_write_saves_what_was_there(self):
        self.publish()
        self.sql("UPDATE metadata_publications SET completed_at=NULL, written_digest=''")
        newer = self.change_elsewhere()

        self.send("/api/publish/interrupted", action="restore")

        self.assertEqual(self.photo.read_bytes(), self.original)
        self.assertEqual([path.read_bytes() for path in self.copies("before-restore-")], [newer])

    def test_a_photo_that_cannot_be_replaced_is_left_as_it_is(self):
        self.publish()
        published = self.photo.read_bytes()

        with patch.object(self.photo_search.os, "replace", side_effect=PermissionError(13, "held")):
            with self.assertRaises(Exception) as caught:
                self.send("/api/publish/restore", id=self.asset_id)
        getattr(caught.exception, "close", lambda: None)()

        self.assertEqual(self.photo.read_bytes(), published)
        self.assertEqual(list(self.library.glob(".lensledger-*")), [])


class PublishingAPhoto(SafeRestoreTestCase):
    def test_publishing_is_a_single_write_that_keeps_every_tag(self):
        real = self.photo_search._run_exiftool_write
        with patch.object(self.photo_search, "_run_exiftool_write", wraps=real) as write:
            self.publish()

        self.assertEqual(write.call_count, 1)
        self.assertEqual(self.in_file(KEYWORDS), ["From another program"])
        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])
        self.assertEqual(self.records(), [(1, metadata_backups.file_digest(self.photo))])

    def test_publishing_replaces_lists_rather_than_adding_to_them(self):
        self.send("/api/tag/add", id=self.asset_id, tag="harbour")
        self.publish()
        self.publish("Typed again")

        self.assertEqual(self.in_file(KEYWORDS), ["From another program", "harbour"])

    def test_a_publish_cut_off_is_reported_with_its_safety_copy(self):
        preview = self.send("/api/publish/preview", id=self.asset_id, description="")
        with patch.object(self.photo_search, "_run_exiftool_write", side_effect=SystemExit):
            with self.assertRaises(Exception):
                self.post("/api/publish", {"id": self.asset_id, "description": "",
                                           "expected_after": preview["after"]})

        found = self.photo_search.interrupted_publications(self.database)
        self.assertEqual([item["path"] for item in found], [self.photo.name])
        self.assertTrue(found[0]["backup_exists"])

    def test_a_write_that_never_touched_the_photo_leaves_no_record_behind(self):
        preview = self.send("/api/publish/preview", id=self.asset_id, description="")
        with patch.object(self.photo_search, "_run_exiftool_write",
                          side_effect=ValueError("the file is in use")), \
                patch.object(self.photo_search, "_replace_file",
                             side_effect=PermissionError(13, "held")) as replace:
            with self.assertRaises(Exception) as caught:
                self.post("/api/publish", {"id": self.asset_id, "description": "",
                                           "expected_after": preview["after"]})
        getattr(caught.exception, "close", lambda: None)()

        replace.assert_not_called()
        self.assertEqual(self.records(), [])
        self.assertEqual(self.photo.read_bytes(), self.original)


class ClearingOldSafetyCopies(SafeRestoreTestCase):
    def test_the_copy_of_an_unfinished_write_outlives_the_limits(self):
        self.publish()
        self.publish("Second")
        first, second = [Path(row[0]) for row in self.sql(
            "SELECT backup_path FROM metadata_publications ORDER BY id")]
        self.sql("UPDATE metadata_publications SET completed_at=NULL "
                 "WHERE id=(SELECT MIN(id) FROM metadata_publications)")
        self.assertTrue(first.is_file() and second.is_file())

        with patch.object(self.photo_search, "backup_retention_settings", return_value=(None, 0)):
            result = self.photo_search.prune_metadata_backups()

        self.assertEqual(result["removed"], 1)
        self.assertTrue(first.is_file())
        self.assertFalse(second.is_file())


if __name__ == "__main__":
    unittest.main()
