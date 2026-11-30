"""Garbled copies of accented names are found and taken out of photos.

Every name here is invented.
"""

from __future__ import annotations

import isolated_data  # noqa: F401
import shutil
import sqlite3
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import garbled_keywords
import test_auto_write
from garbled_keywords import find_garbled

SUBJECT = "XMP-dc:Subject"
IPTC = "IPTC:Keywords"
LAST = "XMP-microsoft:LastKeywordXMP"
PEOPLE = "XMP-iptcExt:PersonInImage"
KEYWORD_FIELDS = (SUBJECT, IPTC, LAST)


def misread(text: str, rounds: int = 1) -> str:
    """UTF-8 read as Windows-1252, as the faulty versions did it."""
    for _ in range(rounds):
        text = "".join(bytes([byte]).decode("cp1252", errors="ignore") or chr(byte)
                       for byte in text.encode("utf-8"))
    return text


NAME = "Zoë Quill"
ONCE = misread(NAME)
TWICE = misread(NAME, 2)


class FindingGarbledCopies(unittest.TestCase):
    def test_every_round_of_a_name_on_the_photo_is_found(self):
        self.assertEqual(ONCE, "ZoÃ« Quill")
        thrice = misread(NAME, 3)
        self.assertEqual(find_garbled([ONCE, "harbour", NAME, thrice, TWICE]),
                         {ONCE: NAME, thrice: NAME, TWICE: NAME})

    def test_a_copy_without_the_original_is_kept(self):
        self.assertEqual(find_garbled([ONCE, "harbour"]), {})

    def test_a_further_copy_of_a_copy_goes_and_the_first_stays(self):
        self.assertEqual(find_garbled([ONCE, TWICE]), {TWICE: ONCE})

    def test_a_person_name_counts_as_the_original_and_is_never_listed(self):
        self.assertEqual(find_garbled([ONCE], [NAME]), {ONCE: NAME})
        self.assertEqual(find_garbled([NAME], [ONCE]), {})

    def test_only_an_exact_copy_counts(self):
        near = [ONCE.upper(), ONCE.lower(), ONCE + " ", ONCE[:-1], ONCE.replace(" ", "  "),
                "Zoe Quill", "Zo? Quill", "Zoé Quill"]
        self.assertEqual(find_garbled([NAME, *near]), {})

    def test_names_without_accents_have_no_copies(self):
        self.assertEqual(find_garbled(["harbour", "Harbour", "harbour "]), {})

    def test_unrelated_accented_keywords_are_kept(self):
        self.assertEqual(find_garbled(["São Exemplo", "Sao Exemplo", "Ångström Test", "naïve"]), {})

    def test_trimmed_copies_of_a_name_ending_in_a_grave_a(self):
        name = "Quillà"
        once = misread(name).strip()
        self.assertEqual(once, "QuillÃ")
        twice = misread(once)
        untrimmed = misread(name)
        self.assertEqual(find_garbled([name, once, twice, untrimmed]),
                         {once: name, twice: name, untrimmed: name})

    def test_characters_windows_1252_leaves_undefined(self):
        name = "Łukasz Przykład Á"
        self.assertEqual(find_garbled([name, misread(name), misread(name, 2)]),
                         {misread(name): name, misread(name, 2): name})

    def test_three_and_four_byte_characters(self):
        for name in ("東京 sample", "party 🎉"):
            self.assertEqual(find_garbled([name, misread(name, 2)]), {misread(name, 2): name})


class DatabaseCandidates(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.con.executescript(
            """CREATE TABLE assets(id INTEGER PRIMARY KEY, relative_path TEXT, in_review_bin INTEGER);
               CREATE TABLE tags(id INTEGER PRIMARY KEY, name TEXT);
               CREATE TABLE asset_tags(asset_id INTEGER, tag_id INTEGER, source TEXT);""")
        self.addCleanup(self.con.close)

    def photo(self, asset_id, keywords=(), people=(), binned=0, source="embedded_xmp"):
        self.con.execute("INSERT INTO assets VALUES (?,?,?)",
                         (asset_id, f"{asset_id:03}.jpg", binned))
        for kind, names in ((source, keywords), ("embedded_people", people)):
            for name in names:
                tag = self.con.execute("INSERT INTO tags(name) VALUES (?)", (name,)).lastrowid
                self.con.execute("INSERT INTO asset_tags VALUES (?,?,?)", (asset_id, tag, kind))

    def test_only_photos_holding_a_copy_in_their_own_keywords_are_listed(self):
        self.photo(1, [NAME, ONCE])
        self.photo(2, [ONCE])
        self.photo(3, [NAME])
        self.photo(4, [ONCE], people=[NAME])
        self.photo(5, [NAME, ONCE], binned=1)
        self.photo(6, [NAME, ONCE], source="asset_rule")
        # The database may hold another capitalisation of the original.
        self.photo(7, ["zoë quill", ONCE])
        self.assertEqual(garbled_keywords.candidate_assets(self.con), [1, 4, 7])

    def test_more_photos_than_one_query_holds(self):
        for asset_id in range(1, 1202):
            self.photo(asset_id, [NAME, ONCE])
        self.assertEqual(len(garbled_keywords.candidate_assets(self.con)), 1201)


class CleaningUpPhotos(test_auto_write.AutoWriteTestCase):
    def setUp(self):
        super().setUp()
        self.handler.keyword_cleanup_job = {"state": "idle", "message": ""}
        self.handler.keyword_cleanup_plan = None
        self.handler.keyword_cleanup_cancel.clear()

    # ------------------------------------------------------------- helpers
    def damage(self, keywords=(NAME, ONCE, "harbour", TWICE), photo=None, scan=True, **fields):
        """A photo as the faulty versions left it: the same keywords in all
        three fields unless a field is given its own."""
        values = {SUBJECT: keywords, IPTC: keywords, LAST: keywords, PEOPLE: (NAME,)}
        values.update({{"subject": SUBJECT, "iptc": IPTC, "last": LAST, "people": PEOPLE}[key]: value
                       for key, value in fields.items()})
        arguments = ["-m", "-overwrite_original", "-charset", "iptc=UTF8",
                     "-IPTC:Caption-Abstract=A quay", "-XMP-dc:Description=A quay",
                     "-XMP-dc:Title=Quay", "-XMP-xmp:Rating=4"]
        for field, names in values.items():
            arguments.extend([f"-{field}={name}" for name in names])
        self.photo_search._run_exiftool([*arguments, str(photo or self.photo)])
        if scan:
            self.scan()

    def held(self, field, photo=None):
        values = self.photo_search._exiftool_values(photo or self.photo)
        return self.photo_search.SearchHandler._values_as_stored(values.get(field))

    def status(self, count=True):
        return self.json_response(self.get(
            "/api/garbled-keywords/status" + ("?count=1" if count else "")))

    def finished(self, states=("ready", "complete", "cancelled", "error")):
        deadline = time.monotonic() + 60
        while self.handler.keyword_cleanup_job["state"] not in states:
            self.assertLess(time.monotonic(), deadline, self.handler.keyword_cleanup_job)
            time.sleep(0.02)
        return self.handler.keyword_cleanup_job

    def check(self):
        self.send("/api/garbled-keywords/check")
        return self.finished()

    def remove(self):
        self.send("/api/garbled-keywords/remove")
        return self.finished(("complete", "cancelled", "error"))

    def clean(self):
        self.assertEqual(self.check()["state"], "ready", self.handler.keyword_cleanup_job)
        job = self.remove()
        self.assertEqual((job["state"], job["failed"]), ("complete", []), job)
        return job

    def copies(self):
        root = self.data / "Metadata Backups"
        return sorted(root.rglob("*.before-keyword-cleanup-*")) if root.is_dir() else []

    def wait_for_writes(self, states):
        deadline = time.monotonic() + 60
        while self.handler.write_tags_job["state"] not in states:
            self.assertLess(time.monotonic(), deadline, self.handler.write_tags_job)
            time.sleep(0.02)
        return self.handler.write_tags_job

    def check_writes(self):
        """What "Write outstanding tags" finds still to do."""
        self.send("/api/write-tags/check", scope="all")
        return self.wait_for_writes({"ready", "complete", "error"})

    def run_write_outstanding_tags(self):
        if self.check_writes()["state"] == "ready":
            self.send("/api/write-tags/batch", scope="all")
            self.wait_for_writes({"complete", "error"})
        self.assertEqual(self.handler.write_tags_job["state"], "complete",
                         self.handler.write_tags_job)

    def embedded_tags(self):
        return {row[0] for row in self.sql(
            """SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id
               WHERE at.asset_id=? AND at.source='embedded_xmp'""", self.asset_id)}

    # --------------------------------------------------------------- tests
    def test_check_lists_the_copies_and_writes_nothing(self):
        self.damage()
        before = self.photo.read_bytes()
        self.assertEqual(self.status()["candidates"], 1)

        job = self.check()

        self.assertEqual(job["state"], "ready", job)
        self.assertEqual((job["photos"], job["keywords"]), (1, 2))
        self.assertEqual(job["items"], [{"path": self.photo.name, "remove": [
            {"keyword": ONCE, "original": NAME}, {"keyword": TWICE, "original": NAME}]}])
        self.assertTrue(job["space_ok"])
        self.assertTrue(job["required_human"])
        self.assertEqual(self.photo.read_bytes(), before)
        self.assertEqual(self.writes(), 0)
        self.assertEqual(self.copies(), [])
        self.assertNotIn("library", self.status())

    def test_removing_takes_out_the_copies_and_nothing_else(self):
        self.damage()
        before = self.photo.read_bytes()
        others = {field: self.held(field) for field in (
            PEOPLE, "IPTC:Caption-Abstract", "XMP-dc:Description", "XMP-dc:Title",
            "XMP-xmp:Rating")}
        pixels = self.photo_search._pixel_hash(self.photo)

        job = self.clean()

        self.assertEqual((job["photos"], job["keywords"]), (1, 2))
        for field in KEYWORD_FIELDS:
            self.assertEqual(self.held(field), [NAME, "harbour"], field)
        for field, values in others.items():
            self.assertEqual(self.held(field), values, field)
        self.assertEqual(self.photo_search._pixel_hash(self.photo), pixels)
        copies = self.copies()
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), before)
        self.assertEqual(
            self.sql("SELECT operation, completed_at IS NULL FROM metadata_publications"),
            [("keyword_cleanup", 0)])
        self.assertEqual(self.embedded_tags(), {NAME, "harbour"})
        self.assertEqual(self.sql("SELECT name FROM tags WHERE name IN (?,?)", ONCE, TWICE), [])
        searchable = self.sql("SELECT tags FROM search_fts WHERE asset_id=?", self.asset_id)[0][0]
        self.assertIn(NAME, searchable)
        self.assertNotIn(ONCE, searchable)
        self.assertEqual(self.status()["candidates"], 0)

    def test_the_photo_can_be_put_back(self):
        self.damage()
        before = self.photo.read_bytes()
        self.clean()

        self.send("/api/publish/restore", id=self.asset_id)

        self.assertEqual(self.photo.read_bytes(), before)
        self.assertEqual(self.status()["candidates"], 1)

    def test_the_next_write_does_not_bring_them_back(self):
        self.damage()
        self.clean()

        self.send("/api/tag/add", id=self.asset_id, tag="lighthouse")
        self.write_queued()

        keywords = self.held(SUBJECT)
        self.assertIn("lighthouse", keywords)
        self.assertNotIn(ONCE, keywords)
        self.assertNotIn(TWICE, keywords)

    def test_a_photo_that_was_up_to_date_stays_written(self):
        self.damage()
        self.run_write_outstanding_tags()
        self.assertIn(ONCE, self.held(SUBJECT))

        self.clean()

        job = self.check_writes()
        self.assertEqual((job["state"], job["up_to_date"]), ("complete", 1), job)

    def test_a_sidecar_listing_the_copies_is_written_again_without_the_photo(self):
        self.save_publish_settings(embed=True, sidecar_types={"jpeg": True})
        self.damage()
        self.run_write_outstanding_tags()
        sidecar = self.photo.with_suffix(".xmp")
        self.assertIn(ONCE, sidecar.read_text(encoding="utf-8"))

        self.clean()
        photo = self.photo.read_bytes()
        self.run_write_outstanding_tags()

        self.assertNotIn(ONCE, sidecar.read_text(encoding="utf-8"))
        self.assertIn(NAME, sidecar.read_text(encoding="utf-8"))
        self.assertEqual(self.photo.read_bytes(), photo)

    def test_a_field_left_without_the_original_is_written_by_the_next_run(self):
        self.damage((NAME, ONCE))
        self.run_write_outstanding_tags()
        # IPTC holds only a copy, in a file still recorded as written.
        self.put_in_file("-m", "-charset", "iptc=UTF8", f"-IPTC:Keywords={ONCE}")
        self.scan()
        stat = self.photo.stat()
        self.sql("UPDATE assets SET tags_written=json_set(tags_written,'$.size',?,'$.mtime_ns',?)",
                 stat.st_size, stat.st_mtime_ns)
        self.assertEqual(self.check_writes()["state"], "complete")

        self.clean()

        self.assertEqual(self.held(IPTC), [])
        self.assertEqual(self.check_writes()["state"], "ready")

    def test_a_windows_1252_keyword_keeps_its_bytes(self):
        self.damage((NAME,), scan=False)
        self.put_in_file("-m", "-IPTC:Keywords+=Möwe")
        self.assertIn(b"M\xf6we", self.photo.read_bytes())
        self.put_in_file("-m", "-charset", "iptc=UTF8", f"-IPTC:Keywords+={ONCE}",
                         f"-XMP-dc:Subject+={ONCE}")
        self.scan()

        self.clean()

        self.assertIn(b"M\xf6we", self.photo.read_bytes())
        self.assertEqual(self.held(IPTC), [NAME, "Möwe"])
        self.assertEqual(self.held(SUBJECT), [NAME])

    def test_trimmed_copies_are_removed(self):
        name = "Quillà"
        once = misread(name).strip()
        self.damage((name, once, misread(once)), people=())

        self.clean()

        for field in KEYWORD_FIELDS:
            self.assertEqual(self.held(field), [name], field)

    def test_a_png_photo(self):
        picture = self.library / "sample.png"
        Image.new("RGB", (20, 20), (10, 20, 30)).save(picture)
        arguments = [f"-{SUBJECT}={name}" for name in (NAME, ONCE)]
        self.photo_search._run_exiftool(["-overwrite_original", *arguments, str(picture)])
        self.scan()

        self.clean()

        self.assertEqual(self.held(SUBJECT, picture), [NAME])

    def test_only_what_the_check_listed_is_removed(self):
        self.damage((NAME, ONCE))
        self.check()
        other = "Renée Sample"
        self.put_in_file("-m", "-charset", "iptc=UTF8", f"-XMP-dc:Subject+={other}",
                         f"-XMP-dc:Subject+={misread(other)}")

        job = self.remove()

        self.assertEqual(job["keywords"], 1)
        self.assertEqual(self.held(SUBJECT), [NAME, other, misread(other)])
        # The rest of what changed is still there for the next scan to read.
        self.assertEqual(self.sql("SELECT mtime_ns FROM assets")[0][0], 0)

    def test_removing_needs_a_check_first(self):
        self.damage()
        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.send("/api/garbled-keywords/remove")
        self.assertEqual(refused.exception.code, 400)
        refused.exception.close()
        self.assertEqual(self.writes(), 0)

    def test_a_name_lensledger_would_write_back_is_left(self):
        self.damage((NAME, ONCE, TWICE))
        self.person(ONCE, "confirmed")

        job = self.check()

        self.assertEqual(job["items"][0]["remove"], [{"keyword": TWICE, "original": NAME}])
        self.assertEqual([item["path"] for item in job["left"]], [self.photo.name])
        self.remove()
        self.assertEqual(self.held(SUBJECT), [NAME, ONCE])

    def test_a_copy_without_its_original_in_the_file_is_not_listed(self):
        self.damage((NAME, ONCE))
        self.put_in_file("-m", "-charset", "iptc=UTF8",
                         *(f"-{field}={ONCE}" for field in KEYWORD_FIELDS), f"-{PEOPLE}=")

        job = self.check()

        self.assertEqual((job["state"], job["items"]), ("complete", []), job)
        self.assertEqual(self.held(SUBJECT), [ONCE])

    def test_a_result_that_does_not_read_back_is_undone(self):
        self.damage()
        before = self.photo.read_bytes()
        self.check()
        real = self.photo_search._run_exiftool_write

        def also_changes_the_caption(options, target):
            return real([*options, "-XMP-dc:Description=Something else"], target)

        with patch.object(self.photo_search, "_run_exiftool_write", also_changes_the_caption):
            job = self.remove()

        self.assertEqual(job["photos"], 0)
        self.assertIn("XMP-dc:Description", job["failed"][0]["error"])
        self.assertEqual(self.photo.read_bytes(), before)
        self.assertEqual(self.writes(), 0)
        self.assertIn(ONCE, self.embedded_tags())

    def test_changed_pixels_are_undone(self):
        self.damage()
        before = self.photo.read_bytes()
        self.check()

        with patch.object(self.photo_search, "_pixel_hash", side_effect=["before", "after"]):
            job = self.remove()

        self.assertEqual(len(job["failed"]), 1, job)
        self.assertEqual(self.photo.read_bytes(), before)
        self.assertEqual(self.writes(), 0)

    def test_a_cut_off_write_shows_in_the_keep_or_restore_prompt(self):
        self.damage()
        self.check()

        with patch.object(self.photo_search, "_run_exiftool_write", side_effect=KeyboardInterrupt):
            with patch.object(self.photo_search.threading, "excepthook", lambda args: None):
                self.remove()

        waiting = self.photo_search.interrupted_publications(self.database)
        self.assertEqual([item["path"] for item in waiting], [self.photo.name])
        # The write never reached the photo, so the next check clears it.
        job = self.check()
        self.assertEqual(job["skipped"], [])
        self.assertEqual(len(job["items"]), 1)
        self.assertEqual(self.photo_search.interrupted_publications(self.database), [])

    def test_a_missing_photo_is_listed_as_skipped(self):
        self.damage()
        self.photo.unlink()

        job = self.check()

        self.assertEqual(job["state"], "complete", job)
        self.assertIn("no longer on disk", job["skipped"][0]["error"])

    def test_stop_ends_after_the_current_photo(self):
        second = self.library / "2026-08-10 sample.jpg"
        shutil.copy2(self.photo, second)
        self.damage(scan=False)
        self.damage(photo=second)
        self.check()
        real = self.handler._remove_garbled_from_photo

        def then_stop(worker, con, asset_id, listed):
            count = real(worker, con, asset_id, listed)
            self.handler.keyword_cleanup_cancel.set()
            return count

        with patch.object(self.handler, "_remove_garbled_from_photo", then_stop):
            job = self.remove()

        self.assertEqual((job["state"], job["done"], job["total"]), ("cancelled", 1, 2), job)
        self.assertEqual(self.held(SUBJECT), [NAME, "harbour"])
        self.assertIn(ONCE, self.held(SUBJECT, second))

    def test_removing_waits_for_a_scan_and_can_be_stopped_while_waiting(self):
        self.damage()
        before = self.photo.read_bytes()
        self.check()
        self.handler.library_job = {"state": "scanning", "message": ""}
        self.send("/api/garbled-keywords/remove")
        deadline = time.monotonic() + 30
        while "On hold" not in self.handler.keyword_cleanup_job["message"]:
            self.assertLess(time.monotonic(), deadline, self.handler.keyword_cleanup_job)
            time.sleep(0.02)
        self.assertIn("the garbled keyword cleanup",
                      self.photo_search.running_cancellable_jobs(self.handler))
        with tempfile.TemporaryDirectory() as elsewhere:
            with self.assertRaises(urllib.error.HTTPError) as refused:
                self.post("/api/library/open", {"path": elsewhere})
            refused.exception.close()

        self.send("/api/garbled-keywords/cancel")
        job = self.finished(("complete", "cancelled", "error"))

        self.assertEqual((job["state"], job["done"]), ("cancelled", 0), job)
        self.assertEqual(self.photo.read_bytes(), before)

    def test_the_publish_page_carries_the_card_hidden(self):
        with self.get("/publish") as response:
            page = response.read().decode("utf-8")
        self.assertIn('id="garbledSection" hidden', page)
        self.assertIn("Zo&Atilde;&laquo;", page)


if __name__ == "__main__":
    unittest.main()
