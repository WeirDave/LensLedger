"""A photo another program is holding is not taken for a photo with nothing in it.

A sync tool or a virus scanner can hold a file for a moment. Each reader treats a
failed read as "nothing there", so a scan that recorded that would drop the
photo's keywords and people, and the next write would remove them from the file.
"""

from __future__ import annotations

import isolated_data  # noqa: F401
import builtins
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import photo_index
from photo_index import scan_library
from test_embedded_tags import XMP, _jpeg, _segment

KEYWORDS = {"Harbour", "Rock & Roll", "Ferry"}
PEOPLE = {"Otto Brandt", "Lena Vos"}


def _with_tags(photo: Path) -> Path:
    photo.parent.mkdir(parents=True, exist_ok=True)
    photo.write_bytes(_jpeg(_segment(0xE1, b"http://ns.adobe.com/xap/1.0/\x00" + XMP)))
    return photo


@contextmanager
def held(*photos: Path):
    """Refuse to open these files, as when another program holds them."""
    refused = {os.path.normcase(str(photo.resolve())) for photo in photos}
    real = io.open

    def guarded(file, *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and os.path.normcase(os.path.abspath(file)) in refused:
            raise PermissionError(13, "The file is being used by another process", str(file))
        return real(file, *args, **kwargs)

    with patch.object(io, "open", guarded), patch.object(builtins, "open", guarded):
        yield


class UnreadableFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.library = Path(self.tmp.name).resolve() / "library"
        self.database = Path(self.tmp.name) / "catalog.sqlite3"
        self.photo = _with_tags(self.library / "first.jpg")

    def scan(self) -> dict:
        counts: dict = {}
        result = scan_library(self.library, self.database, progress=counts.update, quiet=True)
        self.assertEqual(result, 2 if counts["errors"] else 0)
        return counts

    def rows(self, sql: str, *values) -> list[tuple]:
        con = sqlite3.connect(self.database)
        try:
            with con:
                return con.execute(sql, values).fetchall()
        finally:
            con.close()

    def tags(self, source: str) -> set[str]:
        return {row[0] for row in self.rows(
            "SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id WHERE at.source=?", source)}

    def assert_file_tags_known(self):
        self.assertEqual(self.tags("embedded_xmp"), KEYWORDS)
        self.assertEqual(self.tags("embedded_people"), PEOPLE)

    def test_a_new_photo_that_cannot_be_read_is_left_for_the_next_scan(self):
        other = _with_tags(self.library / "other.jpg")
        with held(self.photo):
            counts = self.scan()

        self.assertEqual(counts["errors"], 1)
        self.assertEqual([item["path"] for item in counts["error_details"]], ["first.jpg"])
        self.assertIn("could not be read", counts["error_details"][0]["error"])
        self.assertEqual(self.rows("SELECT relative_path FROM assets"), [(other.name,)])

        self.assertEqual(self.scan()["errors"], 0)
        self.assertEqual(len(self.rows("SELECT id FROM assets")), 2)
        self.assert_file_tags_known()

    def test_a_changed_photo_that_cannot_be_read_keeps_what_was_known(self):
        self.scan()
        before = self.rows("SELECT size_bytes, mtime_ns, content_hash FROM assets")
        stamp = self.photo.stat().st_mtime_ns + 5_000_000_000
        os.utime(self.photo, ns=(stamp, stamp))

        with held(self.photo):
            self.assertEqual(self.scan()["errors"], 1)

        self.assert_file_tags_known()
        self.assertEqual(self.rows("SELECT size_bytes, mtime_ns, content_hash FROM assets"), before)
        counts = self.scan()
        self.assertEqual((counts["changed"], counts["errors"]), (1, 0))
        self.assertEqual(self.rows("SELECT mtime_ns, scan_error FROM assets"), [(stamp, "")])

    def test_a_read_that_fails_part_way_saves_nothing_for_the_photo(self):
        with patch.object(photo_index, "extract_embedded_tags", side_effect=PermissionError(13, "held")):
            self.assertEqual(self.scan()["errors"], 1)

        self.assertEqual(self.rows("SELECT id FROM assets"), [])
        self.scan()
        self.assert_file_tags_known()

    def test_a_record_saved_from_a_failed_read_is_read_again(self):
        self.scan()
        # What an earlier version left behind: current in every way but empty.
        self.rows("DELETE FROM asset_tags WHERE source IN ('embedded_xmp','embedded_people')")
        self.rows("UPDATE assets SET content_hash=''")

        self.assertEqual(self.scan()["changed"], 1)

        self.assert_file_tags_known()
        self.assertNotEqual(self.rows("SELECT content_hash FROM assets"), [("",)])
        self.assertEqual(self.scan()["unchanged"], 1)

    def test_a_catch_up_read_waits_until_the_file_can_be_read(self):
        self.scan()
        self.rows("UPDATE assets SET tags_scanned=0, visual_scanned=0, visual_hash='kept'")

        with held(self.photo):
            self.assertEqual(self.scan()["errors"], 1)

        self.assertEqual(self.rows("SELECT tags_scanned, visual_scanned, visual_hash FROM assets"),
                         [(0, 0, "kept")])
        self.assert_file_tags_known()
        self.assertEqual(self.scan()["errors"], 0)
        self.assertEqual(self.rows("SELECT tags_scanned, scan_error FROM assets"),
                         [(photo_index.EMBEDDED_TAGS_VERSION, "")])

    def test_a_moved_photo_that_cannot_be_read_keeps_its_record(self):
        self.scan()
        original = self.rows("SELECT id FROM assets")
        self.rows("INSERT INTO people(name) VALUES ('Avery Sample')")
        self.rows("INSERT INTO asset_people(asset_id,person_id,state,source,updated_at) "
                  "SELECT a.id, p.id, 'confirmed', 'manual', '2026-01-01' FROM assets a, people p")
        moved = self.library / "later" / "first.jpg"
        moved.parent.mkdir()
        self.photo.rename(moved)

        with held(moved):
            self.scan()

        self.assertEqual(self.rows("SELECT id, relative_path FROM assets"),
                         [(original[0][0], "later/first.jpg")])
        self.assertEqual(len(self.rows("SELECT 1 FROM asset_people")), 1)
        self.scan()
        self.assert_file_tags_known()


if __name__ == "__main__":
    unittest.main()
