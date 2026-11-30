from __future__ import annotations

import isolated_data  # noqa: F401
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.environment = patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": str(self.root / "data")})
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.temporary.cleanup()

    def test_initialize_creates_empty_current_database(self):
        from database_tools import initialize
        from photo_index import SCHEMA_VERSION, SQLITE_BUSY_TIMEOUT_MS, connect

        database = self.root / "library.sqlite3"
        self.assertEqual(initialize(database), 0)
        con = sqlite3.connect(database)
        self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM assets").fetchone()[0], 0)
        con.close()
        with connect(database) as configured:
            self.assertEqual(configured.execute("PRAGMA busy_timeout").fetchone()[0], SQLITE_BUSY_TIMEOUT_MS)

    def test_version_one_database_migrates_cancelled_run_history(self):
        from photo_index import SCHEMA_VERSION, connect

        database = self.root / "library.sqlite3"
        con = sqlite3.connect(database)
        con.execute(
            """CREATE TABLE runs (
                id INTEGER PRIMARY KEY,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                scanned INTEGER NOT NULL DEFAULT 0,
                changed INTEGER NOT NULL DEFAULT 0,
                unchanged INTEGER NOT NULL DEFAULT 0,
                removed INTEGER NOT NULL DEFAULT 0,
                errors INTEGER NOT NULL DEFAULT 0
            )"""
        )
        con.execute("PRAGMA user_version=1")
        con.commit()
        con.close()

        migrated = connect(database)
        columns = {row[1] for row in migrated.execute("PRAGMA table_info(runs)")}
        self.assertIn("cancelled", columns)
        asset_columns = {row[1] for row in migrated.execute("PRAGMA table_info(assets)")}
        self.assertTrue({"location_scanned", "gps_latitude", "gps_longitude"} <= asset_columns)
        face_columns = {row[1] for row in migrated.execute("PRAGMA table_info(face_embeddings)")}
        self.assertTrue({
            "box_left", "box_top", "box_right", "box_bottom",
            "localization_similarity", "localized_at",
        } <= face_columns)
        self.assertEqual(migrated.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        migrated.close()

    def test_face_import_accepts_normalized_bounds(self):
        from photo_index import import_face_db, scan_library

        library = self.root / "photos"
        library.mkdir()
        photo = library / "bounded.jpg"
        photo.write_bytes(b"synthetic")
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database), 0)
        source = self.root / "faces.tsv"
        source.write_text("7\tbounded.jpg\tF\t0.1\t0.2\t0.4\t0.6\t0.5,0.25\n", encoding="utf-8")
        self.assertEqual(import_face_db(database, source), 0)
        con = sqlite3.connect(database)
        row = con.execute(
            "SELECT box_left,box_top,box_right,box_bottom FROM face_embeddings"
        ).fetchone()
        con.close()
        self.assertEqual(row, (0.1, 0.2, 0.4, 0.6))

    def test_scan_records_embedded_gps_coordinates(self):
        from photo_index import scan_library

        library = self.root / "photos"
        library.mkdir()
        (library / "located.jpg").write_bytes(b"synthetic")
        database = self.root / "library.sqlite3"
        with patch("photo_index.extract_gps_coordinates", return_value=(33.6846, -117.8265)):
            self.assertEqual(scan_library(library, database), 0)
        con = sqlite3.connect(database)
        row = con.execute(
            "SELECT location_scanned,gps_latitude,gps_longitude FROM assets"
        ).fetchone()
        con.close()
        self.assertEqual(row, (1, 33.6846, -117.8265))

    def test_scan_infers_folder_tags_from_a_descriptive_folder_name(self):
        from photo_index import scan_library

        library = self.root / "photos"
        folder = library / "2026" / "2026_07_04 - July 4th Boat and Fireworks"
        folder.mkdir(parents=True)
        (folder / "photo.jpg").write_bytes(b"synthetic")
        database = self.root / "library.sqlite3"

        self.assertEqual(scan_library(library, database), 0)
        con = sqlite3.connect(database)
        tags = {row[0] for row in con.execute(
            """SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id
               WHERE at.source='folder_rule'"""
        )}
        con.close()
        self.assertTrue({"Boating", "Fireworks"} <= tags)

    def test_scan_falls_back_to_the_folder_name_when_no_category_matches(self):
        from photo_index import scan_library

        library = self.root / "photos"
        folder = library / "2026" / "2026_06_20 - Out with Candy"
        folder.mkdir(parents=True)
        (folder / "photo.jpg").write_bytes(b"synthetic")
        database = self.root / "library.sqlite3"

        self.assertEqual(scan_library(library, database), 0)
        con = sqlite3.connect(database)
        tags = {row[0] for row in con.execute(
            """SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id
               WHERE at.source='folder_rule'"""
        )}
        con.close()
        self.assertIn("Out with Candy", tags)

    def folder_tag_rows(self, database):
        con = sqlite3.connect(database)
        rows = (
            sorted(con.execute("SELECT folder, tag FROM folder_tags")),
            sorted(row[0] for row in con.execute(
                """SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id
                   WHERE at.source='folder_rule'""")),
            sorted(row[0] for row in con.execute("SELECT name FROM tags")),
        )
        con.close()
        return rows

    def test_a_photo_at_the_top_of_the_library_gets_no_folder_tag(self):
        from photo_index import scan_library

        library = self.root / "photos"
        library.mkdir()
        (library / "photo.jpg").write_bytes(b"synthetic")
        database = self.root / "library.sqlite3"

        self.assertEqual(scan_library(library, database), 0)
        self.assertEqual(self.folder_tag_rows(database), ([], [], []))

    def test_opening_the_database_removes_the_dot_tag_and_keeps_the_others(self):
        from photo_index import connect, scan_library, set_source_tags

        library = self.root / "photos"
        library.mkdir()
        (library / "photo.jpg").write_bytes(b"synthetic")
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database), 0)
        # As an earlier version left it, beside a tag added by hand.
        con = connect(database)
        con.executemany("INSERT INTO folder_tags(folder, tag) VALUES ('.', ?)", [(".",), ("Regatta",)])
        asset_id = con.execute("SELECT id FROM assets").fetchone()[0]
        set_source_tags(con, asset_id, "folder_rule", [".", "Regatta"])
        con.commit()
        con.close()

        connect(database).close()

        self.assertEqual(self.folder_tag_rows(database),
                         ([(".", "Regatta")], ["Regatta"], ["Regatta"]))

    def test_backfill_folder_tags_covers_folders_indexed_before_a_pattern_existed(self):
        from database_tools import backfill_folder_tags
        from photo_index import scan_library

        library = self.root / "photos"
        folder = library / "2026" / "2026_06_20 - Birthday Party"
        folder.mkdir(parents=True)
        (folder / "photo.jpg").write_bytes(b"synthetic")
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database), 0)

        # Simulate a folder that was indexed before its tag pattern was ever
        # recognized -- ordinary scans never revisit unchanged files, so
        # nothing but an explicit backfill can fix a gap like this.
        con = sqlite3.connect(database)
        con.execute("DELETE FROM folder_tags")
        con.execute("DELETE FROM asset_tags WHERE source='folder_rule'")
        con.commit()
        con.close()

        self.assertEqual(backfill_folder_tags(database), 0)
        con = sqlite3.connect(database)
        tags = {row[0] for row in con.execute(
            """SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id
               WHERE at.source='folder_rule'"""
        )}
        fts_hit = con.execute(
            "SELECT COUNT(*) FROM search_fts WHERE search_fts MATCH 'Birthday'"
        ).fetchone()[0]
        con.close()
        self.assertIn("Birthday", tags)
        self.assertEqual(fts_hit, 1)

    def test_scan_is_incremental_and_backup_is_valid(self):
        from database_tools import backup, verify
        from photo_index import scan_library

        library = self.root / "photos"
        library.mkdir()
        photo = library / "2026-08-09 sample.jpg"
        photo.write_bytes(b"not-a-real-jpeg")
        database = self.root / "library.sqlite3"

        self.assertEqual(scan_library(library, database), 0)
        self.assertEqual(scan_library(library, database), 0)
        con = sqlite3.connect(database)
        runs = con.execute("SELECT changed,unchanged,errors FROM runs ORDER BY id").fetchall()
        con.close()
        self.assertEqual(runs, [(1, 0, 0), (0, 1, 0)])

        destination = self.root / "backup.sqlite3"
        self.assertEqual(backup(database, destination), 0)
        self.assertEqual(verify(destination), 0)

    def test_a_renamed_photo_keeps_everything_recorded_against_its_path(self):
        """A rename is recognised by content; the subject, removed tags and
        the last write's record are stored by path and must follow it."""
        from PIL import Image
        from photo_index import scan_library

        library = self.root / "photos"
        library.mkdir()
        old = library / "diagram.jpg"
        Image.new("RGB", (16, 16), (200, 40, 40)).save(old, format="PNG")
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database, quiet=True), 0)
        con = sqlite3.connect(database)
        asset_id = con.execute("SELECT id FROM assets").fetchone()[0]
        con.execute("INSERT INTO asset_annotations(relative_path, subject, tags) VALUES ('diagram.jpg', 'Wiring plan', '')")
        con.execute("INSERT INTO asset_tag_exclusions(relative_path, tag) VALUES ('diagram.jpg', 'red')")
        con.execute("INSERT INTO asset_ratings(relative_path, rating, updated_at) VALUES ('diagram.jpg', 4, 'now')")
        con.execute(
            "INSERT INTO metadata_publications(asset_id, relative_path, backup_path, before_json, after_json, "
            "published_at, completed_at) VALUES (?, 'diagram.jpg', 'copy', '{}', '{}', 'now', 'now')",
            (asset_id,))
        con.commit()
        con.close()

        old.rename(old.with_suffix(".png"))
        self.assertEqual(scan_library(library, database, quiet=True), 0)

        con = sqlite3.connect(database)
        self.assertEqual(con.execute("SELECT id, relative_path, filename, extension FROM assets").fetchall(),
                         [(asset_id, "diagram.png", "diagram.png", ".png")])
        self.assertEqual(con.execute("SELECT relative_path, subject FROM asset_annotations").fetchall(),
                         [("diagram.png", "Wiring plan")])
        self.assertEqual(con.execute(
            "SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id WHERE at.source='subject'").fetchall(),
            [("Wiring plan",)], "the subject is not cleared by the rename")
        self.assertEqual(con.execute("SELECT relative_path FROM asset_tag_exclusions").fetchall(), [("diagram.png",)])
        self.assertEqual(con.execute("SELECT relative_path FROM metadata_publications").fetchall(), [("diagram.png",)])
        self.assertEqual(con.execute("SELECT relative_path, rating FROM asset_ratings").fetchall(), [("diagram.png", 4)])
        con.close()

    def test_ocr_counts_as_nothing_pending_where_it_cannot_run(self):
        from unittest.mock import patch
        from PIL import Image
        import photo_index
        from photo_index import pending_scan_counts, scan_library

        library = self.root / "photos"
        library.mkdir()
        Image.new("RGB", (16, 16), (20, 40, 200)).save(library / "sign.jpg")
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database, quiet=True), 0)
        with patch.object(photo_index, "ocr_is_available", return_value=True):
            self.assertEqual(pending_scan_counts(database)["ocr"], 1)
        with patch.object(photo_index, "ocr_is_available", return_value=False):
            self.assertEqual(pending_scan_counts(database)["ocr"], 0)

    def mixed_library(self):
        """Two photos, plus the kinds of file some scans never finish."""
        from photo_index import scan_library

        library = self.root / "photos"
        library.mkdir()
        for name in ("good.jpg", "broken.jpg", "clip.mp4", "negative.dng", "spin.gif"):
            (library / name).write_bytes(name.encode())
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database, quiet=True), 0)
        return library, database

    def test_nothing_is_pending_once_face_detection_has_done_all_it_can(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from face_scan import scan_for_faces
        from photo_index import pending_scan_counts

        library, database = self.mixed_library()
        self.assertEqual(pending_scan_counts(database)["face"], 2)

        def detect(image):
            if image.name == "broken.jpg":
                raise ValueError("damaged photo")
            return []

        cv2 = SimpleNamespace(IMREAD_COLOR=1, imdecode=lambda path, _flag: SimpleNamespace(
            shape=(10, 10, 3), name=Path(path).name))
        numpy = SimpleNamespace(uint8="uint8", fromfile=lambda path, **_kwargs: path)
        with patch("face_scan.load_insightface_runtime",
                   return_value=(cv2, numpy, SimpleNamespace(get=detect))):
            result = scan_for_faces(database, library)

        self.assertEqual((result["total"], result["errors"]), (2, 1))
        self.assertEqual(pending_scan_counts(database)["face"], 0)

    def test_nothing_is_pending_once_meaning_search_has_done_all_it_can(self):
        from semantic_index import build_index
        from photo_index import pending_scan_counts

        class Encoder:
            identity = "ViT-B-32/openai"

            def encode_images(self, paths):
                return ["damaged photo" if path.name == "broken.jpg" else (1.0, 0.0)
                        for path in paths]

        _library, database = self.mixed_library()
        self.assertEqual(pending_scan_counts(database, "ViT-B-32/openai")["semantic"], 2)

        result = build_index(database, encoder=Encoder())

        self.assertEqual((result["total"], result["errors"]), (2, 1))
        self.assertEqual(pending_scan_counts(database, "ViT-B-32/openai")["semantic"], 0)
        self.assertEqual(pending_scan_counts(database)["semantic"], 0)
        self.assertEqual(pending_scan_counts(database, "ViT-L-14/openai")["semantic"], 1,
                         "a newly chosen model still has the readable photo to index")

    def test_a_photo_text_recognition_failed_on_is_not_pending(self):
        from unittest.mock import patch
        import photo_index
        from photo_index import connect, pending_scan_counts

        _library, database = self.mixed_library()
        with patch.object(photo_index, "ocr_is_available", return_value=True):
            before = pending_scan_counts(database)["ocr"]
            con = connect(database)
            con.execute("""UPDATE text_data SET ocr_error='damaged photo' WHERE asset_id IN
                           (SELECT id FROM assets WHERE filename='broken.jpg')""")
            con.commit()
            con.close()
            self.assertEqual(pending_scan_counts(database)["ocr"], before - 1)

    def test_upgrading_clears_ocr_errors_left_by_running_it_without_windows(self):
        from PIL import Image
        from photo_index import connect, scan_library

        library = self.root / "photos"
        library.mkdir()
        Image.new("RGB", (16, 16), (20, 40, 200)).save(library / "sign.jpg")
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database, quiet=True), 0)
        con = sqlite3.connect(database)
        con.execute("UPDATE text_data SET ocr_error=?",
                    ("[Errno 2] No such file or directory: 'C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe'",))
        con.execute("PRAGMA user_version=23")
        con.commit()
        con.close()
        connect(database).close()
        con = sqlite3.connect(database)
        self.assertEqual(con.execute("SELECT ocr_error FROM text_data").fetchall(), [("",)])
        con.close()

    def test_a_renamed_photo_with_a_stale_fingerprint_is_still_recognised(self):
        """Writing tags changes the start of the file, which the fingerprint
        covers; versions before 1.12.5 did not refresh it. A rename must still
        be recognised, or the photo loses its record and all it carries."""
        from PIL import Image
        from photo_index import scan_library

        library = self.root / "photos"
        library.mkdir()
        old = library / "diagram.jpg"
        Image.new("RGB", (16, 16), (200, 40, 40)).save(old, format="PNG")
        twin_a, twin_b = library / "twin-a.jpg", library / "twin-b.jpg"
        for twin in (twin_a, twin_b):
            Image.new("RGB", (16, 16), (1, 2, 3)).save(twin)
        os.utime(twin_b, ns=(os.stat(twin_a).st_atime_ns, os.stat(twin_a).st_mtime_ns))
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database, quiet=True), 0)
        con = sqlite3.connect(database)
        ids = dict(con.execute("SELECT relative_path, id FROM assets"))
        con.execute("UPDATE assets SET content_hash='stale-after-a-tag-write'")
        con.commit()
        con.close()

        old.rename(old.with_suffix(".png"))
        self.assertEqual(scan_library(library, database, quiet=True), 0)

        con = sqlite3.connect(database)
        row = con.execute("SELECT id, extension, content_hash FROM assets WHERE relative_path='diagram.png'").fetchone()
        self.assertEqual(row[:2], (ids["diagram.jpg"], ".png"), "the photo keeps its record")
        self.assertNotEqual(row[2], "stale-after-a-tag-write", "and takes the file's current fingerprint")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM assets").fetchone()[0], 3)
        con.close()

        twin_a.rename(library / "twin-c.jpg")
        twin_b.rename(library / "twin-d.jpg")
        con = sqlite3.connect(database)
        con.execute("UPDATE assets SET content_hash='stale-after-a-tag-write' WHERE relative_path LIKE 'twin-%'")
        con.commit()
        con.close()
        self.assertEqual(scan_library(library, database, quiet=True), 0)
        con = sqlite3.connect(database)
        kept = {ids["twin-a.jpg"], ids["twin-b.jpg"]} & {r[0] for r in con.execute("SELECT id FROM assets")}
        con.close()
        self.assertEqual(kept, set(), "two moved files with the same size and time are never guessed between")

    def test_scan_keeps_a_photo_that_was_trashed_after_the_scan_listed_it_as_missing(self):
        from photo_index import scan_library

        library = self.root / "photos"
        library.mkdir()
        (library / "one.jpg").write_bytes(b"one")
        gone = library / "two.jpg"
        gone.write_bytes(b"two")
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database), 0)
        gone.unlink()

        import photo_index

        opened = []
        done: list[bool] = []
        real_connect = photo_index.connect

        def remember_connect(path):
            con = real_connect(path)
            opened.append(con)
            return con

        def trash_while_scanning(counts):
            # The scan holds the write lock, so the change is made on its own
            # connection to stand in for a trash that landed in between.
            if counts.get("removing_total") == 1 and not done:
                done.append(True)
                opened[-1].execute("UPDATE assets SET in_review_bin=1 WHERE relative_path='two.jpg'")

        with patch.object(photo_index, "connect", remember_connect):
            self.assertEqual(scan_library(library, database, quiet=True, progress=trash_while_scanning), 0)
        con = sqlite3.connect(database)
        self.assertEqual(
            con.execute("SELECT in_review_bin FROM assets WHERE relative_path='two.jpg'").fetchall(), [(1,)],
            "a trashed photo's row, with its tags and people, must outlive a scan that saw its file missing",
        )
        con.close()

    def test_scan_keeps_a_photo_whose_file_is_back_by_the_time_it_would_be_removed(self):
        from photo_index import scan_library

        library = self.root / "photos"
        library.mkdir()
        (library / "one.jpg").write_bytes(b"one")
        gone = library / "two.jpg"
        gone.write_bytes(b"two")
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database), 0)
        gone.unlink()

        def put_back_while_scanning(counts):
            if counts.get("removing_total") == 1:
                gone.write_bytes(b"two")

        self.assertEqual(scan_library(library, database, quiet=True, progress=put_back_while_scanning), 0)
        con = sqlite3.connect(database)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM assets WHERE relative_path='two.jpg'").fetchone()[0], 1)
        con.close()

    def test_cancelled_scan_is_resumable_and_does_not_remove_unseen_assets(self):
        from photo_index import scan_library

        library = self.root / "photos"
        library.mkdir()
        (library / "one.jpg").write_bytes(b"one")
        removed_before_cancel = library / "two.jpg"
        removed_before_cancel.write_bytes(b"two")
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database), 0)
        removed_before_cancel.unlink()

        progress = []
        self.assertEqual(
            scan_library(library, database, progress=progress.append, should_cancel=lambda: True), 3
        )
        con = sqlite3.connect(database)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM assets").fetchone()[0], 2)
        self.assertEqual(con.execute("SELECT cancelled FROM runs ORDER BY id DESC LIMIT 1").fetchone()[0], 1)
        con.close()
        self.assertTrue(progress[-1]["cancelled"])

        self.assertEqual(scan_library(library, database), 0)
        con = sqlite3.connect(database)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM assets").fetchone()[0], 1)
        con.close()

    def test_removing_deleted_files_reports_progress_and_uses_asset_indexes(self):
        from photo_index import scan_library

        library = self.root / "photos"
        library.mkdir()
        (library / "kept.jpg").write_bytes(b"kept")
        deleted = [library / f"gone-{number}.jpg" for number in range(3)]
        for number, path in enumerate(deleted):
            path.write_bytes(f"gone {number}".encode())
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database), 0)
        for path in deleted:
            path.unlink()

        progress = []
        self.assertEqual(scan_library(library, database, progress=progress.append), 0)
        removal_reports = [item for item in progress if item.get("removing_total")]
        self.assertTrue(removal_reports)
        self.assertEqual(removal_reports[0]["removing_total"], 3)
        self.assertEqual(progress[-1]["removed"], 3)

        con = sqlite3.connect(database)
        indexes = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        con.close()
        self.assertIn("idx_face_embeddings_asset", indexes)
        self.assertIn("idx_metadata_publications_asset", indexes)

    def test_raw_files_are_inventoried_and_wav_files_are_ignored(self):
        from photo_index import scan_library

        library = self.root / "photos"
        library.mkdir()
        (library / "camera.dng").write_bytes(b"raw")
        (library / "voice.wav").write_bytes(b"audio")
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database), 0)
        con = sqlite3.connect(database)
        rows = con.execute("SELECT filename,media_type FROM assets ORDER BY filename").fetchall()
        con.close()
        self.assertEqual(rows, [("camera.dng", "raw")])

    def test_cloud_placeholder_detection_trusts_allocation_size_not_just_attributes(self):
        from types import SimpleNamespace

        import photo_index

        recall_on_data_access = 0x00400000
        flagged_stat = SimpleNamespace(st_file_attributes=recall_on_data_access, st_size=1000)
        plain_stat = SimpleNamespace(st_file_attributes=0, st_size=1000)
        fake_path = Path("C:/fake/file.jpg")

        self.assertFalse(photo_index.is_cloud_placeholder(plain_stat, fake_path))

        # Dropbox/OneDrive set these attribute bits on fully-downloaded files
        # too, so a cluster-rounded allocation at or above the logical size
        # must not be treated as a placeholder.
        with patch.object(photo_index, "_actual_allocation_size", return_value=4096):
            self.assertFalse(photo_index.is_cloud_placeholder(flagged_stat, fake_path))

        # A real placeholder has near-zero allocation despite reporting the
        # full logical size.
        with patch.object(photo_index, "_actual_allocation_size", return_value=0):
            self.assertTrue(photo_index.is_cloud_placeholder(flagged_stat, fake_path))

        # No path given: fall back to the conservative attribute-only read.
        self.assertTrue(photo_index.is_cloud_placeholder(flagged_stat))

    def test_ocr_can_pause_resume_and_remembers_images_without_text(self):
        from photo_index import ocr_assets, scan_library

        library = self.root / "photos"
        library.mkdir()
        for name in ("one.jpg", "two.jpg", "three.jpg"):
            (library / name).write_bytes(name.encode("ascii"))
        database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(library, database), 0)

        cancel = {"value": False}

        def progress(counts):
            if counts["attempted"] >= 1:
                cancel["value"] = True

        def fake_ocr(_script, path):
            text = "recognized words" if path.endswith("one.jpg") else ""
            return path, text, None

        with patch("photo_index.run_windows_ocr", side_effect=fake_ocr) as worker:
            self.assertEqual(
                ocr_assets(
                    database, None, 1, progress=progress,
                    should_cancel=lambda: cancel["value"],
                ),
                3,
            )
            self.assertEqual(worker.call_count, 1)

        con = sqlite3.connect(database)
        self.assertEqual(con.execute("SELECT SUM(ocr_scanned) FROM text_data").fetchone()[0], 1)
        con.close()

        with patch("photo_index.run_windows_ocr", side_effect=fake_ocr) as worker:
            self.assertEqual(ocr_assets(database, None, 2), 0)
            self.assertEqual(worker.call_count, 2)
        con = sqlite3.connect(database)
        self.assertEqual(con.execute("SELECT SUM(ocr_scanned) FROM text_data").fetchone()[0], 3)
        con.close()

        with patch("photo_index.run_windows_ocr") as worker:
            self.assertEqual(ocr_assets(database, None, 2), 0)
            worker.assert_not_called()


if __name__ == "__main__":
    unittest.main()
