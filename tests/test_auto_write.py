"""Changes are queued and written into the photo shortly afterwards."""

from __future__ import annotations

import isolated_data  # noqa: F401
import json
import sqlite3
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import tag_queue
import test_server

PEOPLE = "XMP-iptcExt:PersonInImage"
KEYWORDS = "XMP-dc:Subject"


class AutoWriteTestCase(unittest.TestCase):
    """One synthetic photo in a library of its own, behind a running server."""

    get = test_server.ServerWorkflowTests.get
    post = test_server.ServerWorkflowTests.post
    json_response = test_server.ServerWorkflowTests.json_response
    save_publish_settings = test_server.ServerWorkflowTests.save_publish_settings

    def setUp(self):
        test_server.ServerWorkflowTests.setUp(self)
        self.handler = self.photo_search.SearchHandler
        self.handler.write_tags_job = {"state": "idle", "message": ""}
        self.handler.write_tags_plan = None
        self.handler.restart_requested = False
        if not self.photo_search.EXIFTOOL_PATH.is_file():
            test_server.ServerWorkflowTests.tearDown(self)
            self.skipTest("bundled ExifTool is not present")

    tearDown = test_server.ServerWorkflowTests.tearDown

    # ------------------------------------------------------------- helpers
    def write_queued(self, ahead=60):
        """What the writer's thread does once the photos have been left alone."""
        for _ in range(50):
            if self.handler.auto_write_step(now=time.time() + ahead) != 0.05:
                return
        self.fail("the queue did not empty")

    def send(self, path, **body):
        return self.json_response(self.post(path, body))

    def sql(self, statement, *values):
        con = sqlite3.connect(self.database)
        try:
            with con:
                return con.execute(statement, values).fetchall()
        finally:
            con.close()

    def queue(self):
        return self.sql("SELECT asset_id, attempts, error FROM tag_write_queue ORDER BY asset_id")

    def edits(self):
        return self.sql("SELECT kind, name, keyword, person FROM tag_write_edits ORDER BY id")

    def writes(self):
        return self.sql("SELECT COUNT(*) FROM metadata_publications")[0][0]

    def in_file(self, field, photo=None):
        values = self.photo_search._exiftool_values(photo or self.photo)
        return sorted(self.photo_search.SearchHandler._metadata_values(values.get(field)))

    def put_in_file(self, *arguments):
        """What another program does to a photo, between two scans or before one."""
        self.photo_search._run_exiftool(["-overwrite_original", *arguments, str(self.photo)])

    def scan(self):
        from photo_index import scan_library

        self.assertEqual(scan_library(self.library, self.database, quiet=True), 0)

    def person(self, name, state=None, asset_id=None):
        person_id = self.sql("SELECT id FROM people WHERE name=?", name)
        if not person_id:
            self.sql("INSERT INTO people(name) VALUES (?)", name)
            person_id = self.sql("SELECT id FROM people WHERE name=?", name)
        person_id = person_id[0][0]
        if state:
            self.sql(
                """INSERT INTO asset_people(asset_id,person_id,state,confidence,source,updated_at)
                   VALUES (?,?,?,0.9,'test','2026-01-01T00:00:00+00:00')""",
                asset_id or self.asset_id, person_id, state,
            )
        return person_id

    def face(self):
        self.sql(
            """INSERT INTO face_embeddings(source,source_face_id,asset_id,relative_path,dimensions,embedding_f32)
               VALUES ('test',1,?,?,2,?)""", self.asset_id, self.photo.name, b"12345678")
        return self.sql("SELECT id FROM face_embeddings")[0][0]

    def failing_write(self, message):
        return patch.object(self.photo_search, "_run_exiftool_write", side_effect=ValueError(message))


class PhotosThatCouldNotBeRead(AutoWriteTestCase):
    def stored_keywords(self):
        return sorted(row[0] for row in self.sql(
            "SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id WHERE at.source='embedded_xmp'"))

    def test_a_record_saved_from_a_failed_read_is_read_before_the_photo_is_written(self):
        self.put_in_file("-XMP-dc:Subject=From another program", f"-{PEOPLE}=Orla Brightwater")
        self.scan()
        # What an earlier version left behind: current in every way but empty.
        self.sql("DELETE FROM asset_tags WHERE source IN ('embedded_xmp','embedded_people')")
        self.sql("UPDATE assets SET content_hash=''")

        self.send("/api/tag/add", id=self.asset_id, tag="harbour")
        self.write_queued()

        self.assertIn("From another program", self.in_file(KEYWORDS))
        self.assertIn("harbour", self.in_file(KEYWORDS))
        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])

    def test_opening_a_photo_that_is_being_held_keeps_the_tags_on_record(self):
        self.put_in_file("-XMP-dc:Subject=From another program")
        self.scan()

        with patch.object(self.photo_search, "extract_embedded_tags",
                          side_effect=PermissionError(13, "held")):
            self.json_response(self.get(f"/api/asset?id={self.asset_id}"))

        self.assertEqual(self.stored_keywords(), ["From another program"])


class RemovingAFolderTag(AutoWriteTestCase):
    def panel(self):
        detail = self.json_response(self.get(f"/api/asset?id={self.asset_id}"))
        return {key: sorted(tag["name"] for tag in detail[key] if tag["name"] != ".")
                for key in ("image_tags", "context_tags")}

    def folder_tags_on_record(self, folder):
        return sorted({row[0] for row in self.sql(
            """SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id
               JOIN assets a ON a.id=at.asset_id WHERE a.folder=? AND at.source='folder_rule'""", folder)})

    def test_it_leaves_the_folder_and_the_saved_file_and_can_be_added_again(self):
        self.send("/api/folder-tag/add", id=self.asset_id, tag="Regatta, Harbour")
        self.write_queued()
        self.assertIn("Regatta", self.in_file(KEYWORDS))

        self.send("/api/folder-tag/remove", id=self.asset_id, tag="regatta")

        # The file still holds the word until it is written, and it must not
        # come back as a photo tag meanwhile.
        self.assertEqual(self.panel(), {"image_tags": [], "context_tags": ["Harbour"]})
        self.write_queued()
        self.assertNotIn("Regatta", self.in_file(KEYWORDS))
        self.assertIn("Harbour", self.in_file(KEYWORDS))
        self.scan()
        self.assertEqual(self.panel(), {"image_tags": [], "context_tags": ["Harbour"]})

        self.send("/api/folder-tag/add", id=self.asset_id, tag="Regatta")
        self.write_queued()

        self.assertEqual(self.panel()["context_tags"], ["Harbour", "Regatta"])
        self.assertIn("Regatta", self.in_file(KEYWORDS))
        self.assertEqual(self.sql("SELECT * FROM folder_tag_removals"), [])

    def test_the_photos_own_tag_of_the_same_name_stays(self):
        self.send("/api/tag/add", id=self.asset_id, tag="Regatta")
        self.send("/api/folder-tag/add", id=self.asset_id, tag="Regatta")
        self.write_queued()

        self.send("/api/folder-tag/remove", id=self.asset_id, tag="Regatta")
        self.write_queued()

        self.assertEqual(self.panel(), {"image_tags": ["Regatta"], "context_tags": []})
        self.assertIn("Regatta", self.in_file(KEYWORDS))

    def test_a_person_of_the_same_name_stays_in_the_file(self):
        self.send("/api/person/add", id=self.asset_id, name="Marta Quill")
        self.send("/api/folder-tag/add", id=self.asset_id, tag="Marta Quill")
        self.write_queued()

        self.send("/api/folder-tag/remove", id=self.asset_id, tag="Marta Quill")
        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Marta Quill"])

    def test_a_scan_does_not_read_a_removed_tag_back_out_of_the_folder_name(self):
        folder = "2026/2026_07_04 - Boat and Fireworks"
        (self.library / folder).mkdir(parents=True)
        Image.new("RGB", (32, 24), (200, 60, 20)).save(self.library / folder / "first.jpg")
        self.scan()
        first = self.sql("SELECT id FROM assets WHERE folder=?", folder)[0][0]
        inferred = self.folder_tags_on_record(folder)
        self.assertTrue(inferred, "the folder name suggests tags")

        for name in inferred:
            self.send("/api/folder-tag/remove", id=first, tag=name)
        Image.new("RGB", (32, 24), (20, 200, 60)).save(self.library / folder / "second.jpg")
        self.scan()

        self.assertEqual(self.folder_tags_on_record(folder), [])
        self.assertEqual(self.sql("SELECT * FROM folder_tags WHERE folder=?", folder), [])

    def test_a_tag_the_folder_does_not_have_is_refused(self):
        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.send("/api/folder-tag/remove", id=self.asset_id, tag="Regatta")

        self.assertEqual(refused.exception.code, 400)
        refused.exception.close()
        self.assertEqual(self.sql("SELECT * FROM folder_tag_removals"), [])


class WhatGetsQueuedAndWritten(AutoWriteTestCase):
    def test_naming_a_face_writes_the_name_after_the_quiet_period(self):
        before = self.photo.read_bytes()
        self.send("/api/faces/name", face_id=self.face(), name="Orla Brightwater")

        self.assertEqual(self.photo.read_bytes(), before, "the request itself writes nothing")
        self.assertEqual([row[0] for row in self.queue()], [self.asset_id])
        wait = self.handler.auto_write_step(now=time.time())
        self.assertEqual(self.photo.read_bytes(), before, "the photo has only just changed")
        self.assertGreater(wait, 0)
        self.assertLessEqual(wait, tag_queue.QUIET_SECONDS)

        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])
        self.assertIn("Orla Brightwater", self.in_file(KEYWORDS))
        self.assertEqual(self.queue(), [])
        self.assertIsNotNone(self.sql("SELECT published_at FROM asset_people")[0][0])
        self.assertEqual(list((self.data / "Metadata Backups").rglob("*.jpg")), [],
                         "the copy of a photo that passes its check is removed")

    def test_several_changes_to_a_photo_are_one_write(self):
        self.send("/api/subject", id=self.asset_id, subject="Station steps")
        self.send("/api/tag/add", id=self.asset_id, tag="harbour, ferry")
        self.send("/api/rating", ids=[self.asset_id], rating=4)
        self.send("/api/person/add", id=self.asset_id, name="Marta Quill")

        self.write_queued()

        self.assertEqual(self.writes(), 1)
        values = self.photo_search._exiftool_values(self.photo)
        self.assertEqual(values["XMP-dc:Title"], "Station steps")
        self.assertEqual(str(values["XMP-xmp:Rating"]), "4")
        for name in ("harbour", "ferry", "Marta Quill"):
            self.assertIn(name, self.in_file(KEYWORDS))

    def test_each_kind_of_change_queues_the_photo(self):
        face_id = self.face()
        person_id = self.person("Casey Example", "suggested")
        other = self.person("Robin Sample")
        changes = {
            "subject": lambda: self.send("/api/subject", id=self.asset_id, subject="Pier"),
            "tag": lambda: self.send("/api/tag/add", id=self.asset_id, tag="harbour"),
            "tags in bulk": lambda: self.send("/api/tag/add-batch", ids=[self.asset_id], tag="ferry"),
            "folder tag": lambda: self.send("/api/folder-tag/add", id=self.asset_id, tag="Regatta"),
            "tag hidden": lambda: self.send("/api/tag/remove", id=self.asset_id, tag="ferry"),
            "tag shown": lambda: self.send("/api/tag/restore", id=self.asset_id, tag="ferry"),
            "rating": lambda: self.send("/api/rating", ids=[self.asset_id], rating=3),
            "review": lambda: self.send("/api/people/review/decision", asset_id=self.asset_id,
                                        person_id=person_id, action="confirmed"),
            "person removed": lambda: self.send("/api/person/state", id=self.asset_id,
                                                name="Casey Example", state="rejected"),
            "faces in bulk": lambda: self.send("/api/faces/name-batch", person_id=other, face_ids=[face_id]),
            "rename": lambda: self.send("/api/person/names", person_id=other, name="Robin Placeholder",
                                        aliases=[]),
        }
        for label, change in changes.items():
            with self.subTest(change=label):
                self.sql("DELETE FROM tag_write_queue")
                change()
                self.assertEqual([row[0] for row in self.queue()], [self.asset_id])

    def test_saving_what_is_already_there_queues_nothing(self):
        self.send("/api/subject", id=self.asset_id, subject="Pier")
        self.send("/api/rating", ids=[self.asset_id], rating=3)
        self.send("/api/tag/add", id=self.asset_id, tag="harbour")
        self.sql("DELETE FROM tag_write_queue")

        self.send("/api/subject", id=self.asset_id, subject="Pier")
        self.send("/api/rating", ids=[self.asset_id], rating=3)
        self.send("/api/tag/add", id=self.asset_id, tag="harbour")

        self.assertEqual(self.queue(), [])

    def test_with_the_setting_off_nothing_is_queued_or_written(self):
        self.save_publish_settings(auto_write=False)
        before = self.photo.read_bytes()

        self.send("/api/person/add", id=self.asset_id, name="Orla Brightwater")
        self.write_queued()

        self.assertEqual(self.queue(), [])
        self.assertEqual(self.photo.read_bytes(), before)
        self.assertIn(self.asset_id, self.handler_for_test()._write_tags_candidates("all"))
        self.assertEqual(self.json_response(self.get("/api/publish/pending"))["total_photos"], 1)

    def handler_for_test(self):
        worker = self.handler.__new__(self.handler)
        worker.library_root, worker.db_path = self.handler.current_library
        return worker

    def test_names_about_to_be_written_are_not_listed_as_waiting_for_the_button(self):
        self.send("/api/person/add", id=self.asset_id, name="Orla Brightwater")

        self.assertEqual(self.json_response(self.get("/api/publish/pending"))["total_photos"], 0)
        status = self.json_response(self.get("/api/write-queue/status"))
        self.assertEqual((status["auto"], status["waiting"], status["failed"]), (True, 1, 0))

    def test_turning_the_setting_off_holds_what_is_waiting(self):
        self.send("/api/person/add", id=self.asset_id, name="Orla Brightwater")
        self.save_publish_settings(auto_write=False)
        before = self.photo.read_bytes()

        self.write_queued()
        self.assertEqual(self.photo.read_bytes(), before)

        self.save_publish_settings(auto_write=True)
        self.write_queued()
        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])

    def test_safety_copies_are_kept_when_settings_say_so(self):
        self.save_publish_settings(keep_write_copies=True)
        self.send("/api/subject", id=self.asset_id, subject="Pier")

        self.write_queued()

        self.assertEqual(len(list((self.data / "Metadata Backups").rglob("*.jpg"))), 1)

    def test_sidecar_only_settings_leave_the_photo_alone(self):
        self.save_publish_settings(embed=False, sidecar_types={"jpeg": True})
        before = self.photo.read_bytes()
        self.send("/api/person/add", id=self.asset_id, name="Orla Brightwater")

        self.write_queued()

        self.assertEqual(self.photo.read_bytes(), before)
        self.assertIn("Orla Brightwater", self.photo.with_suffix(".xmp").read_text(encoding="utf-8"))
        self.assertEqual(self.queue(), [])

    def test_a_file_type_set_to_neither_is_not_written(self):
        self.save_publish_settings(embed=False, sidecar_types={"jpeg": False})
        before = self.photo.read_bytes()
        self.send("/api/person/add", id=self.asset_id, name="Orla Brightwater")

        self.write_queued()

        self.assertEqual(self.photo.read_bytes(), before)
        self.assertFalse(self.photo.with_suffix(".xmp").exists())
        self.assertEqual(self.queue(), [])
        self.assertIsNone(self.sql("SELECT published_at FROM asset_people")[0][0])

    def test_keywords_added_by_another_program_since_the_scan_are_kept(self):
        self.put_in_file(f"-{KEYWORDS}+=Lighthouse", f"-{PEOPLE}+=Otto Brandt")
        self.send("/api/tag/add", id=self.asset_id, tag="harbour")

        self.write_queued()

        self.assertIn("Lighthouse", self.in_file(KEYWORDS))
        self.assertIn("harbour", self.in_file(KEYWORDS))
        self.assertEqual(self.in_file(PEOPLE), ["Otto Brandt"])
        self.assertEqual(self.sql("SELECT mtime_ns FROM assets"), [(0,)],
                         "the next scan still reads what else changed in the file")

    def test_a_cleared_rating_is_taken_out_of_the_photo(self):
        self.send("/api/rating", ids=[self.asset_id], rating=5)
        self.write_queued()
        self.send("/api/rating", ids=[self.asset_id], rating=0)

        self.write_queued()

        self.assertNotIn("XMP-xmp:Rating", self.photo_search._exiftool_values(self.photo))
        self.assertEqual(self.edits(), [])
        self.scan()
        self.assertEqual(self.sql("SELECT COUNT(*) FROM asset_ratings"), [(0,)])

    def test_a_hidden_tag_leaves_the_file_and_comes_back_when_shown(self):
        self.put_in_file(f"-{KEYWORDS}+=Lighthouse")
        self.scan()

        self.send("/api/tag/remove", id=self.asset_id, tag="Lighthouse")
        self.write_queued()
        self.assertNotIn("Lighthouse", self.in_file(KEYWORDS))

        self.send("/api/tag/restore", id=self.asset_id, tag="Lighthouse")
        self.write_queued()
        self.assertIn("Lighthouse", self.in_file(KEYWORDS))
        self.assertEqual(self.edits(), [])

    def test_renaming_a_person_replaces_the_name_in_the_photo(self):
        self.send("/api/person/add", id=self.asset_id, name="Casey Example")
        self.write_queued()
        person_id = self.sql("SELECT id FROM people")[0][0]

        self.send("/api/person/names", person_id=person_id, name="Casey Placeholder", aliases=[])
        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Casey Placeholder"])
        self.assertNotIn("Casey Example", self.in_file(KEYWORDS))

    def test_changing_only_the_capitals_of_a_name_rewrites_it(self):
        self.send("/api/person/add", id=self.asset_id, name="casey example")
        self.write_queued()
        person_id = self.sql("SELECT id FROM people")[0][0]

        self.send("/api/person/names", person_id=person_id, name="Casey Example", aliases=[])
        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Casey Example"])
        self.assertEqual([name for name in self.in_file(KEYWORDS) if name.casefold() == "casey example"],
                         ["Casey Example"])

    def test_merging_people_removes_the_other_name_from_the_photo(self):
        self.send("/api/person/add", id=self.asset_id, name="C. Example")
        self.write_queued()
        source = self.sql("SELECT id FROM people")[0][0]
        target = self.person("Casey Example", "confirmed")

        with patch.object(self.photo_search, "learn_faces", return_value={"suggestions": 0}):
            self.send("/api/person/merge", target_person_id=target, source_person_ids=[source])
        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Casey Example"])
        self.assertNotIn("C. Example", self.in_file(KEYWORDS))

    def test_a_description_typed_in_publish_metadata_survives_later_writes(self):
        preview = self.send("/api/publish/preview", id=self.asset_id, description="A quiet pier")
        self.send("/api/publish", id=self.asset_id, description="A quiet pier",
                  expected_after=preview["after"])

        self.send("/api/tag/add", id=self.asset_id, tag="harbour")
        self.write_queued()

        self.assertEqual(
            self.photo_search._exiftool_values(self.photo)["XMP-dc:Description"], "A quiet pier")


    def test_face_matches_confirmed_automatically_are_queued(self):
        import struct

        from photo_index import scan_library

        second = self.library / "2026-08-10 second.jpg"
        second.write_bytes(self.photo.read_bytes() + b"\0")
        self.assertEqual(scan_library(self.library, self.database, quiet=True), 0)
        other_id = self.sql("SELECT id FROM assets WHERE relative_path=?", second.name)[0][0]
        person_id = self.person("Casey Example", "confirmed")
        vector = struct.pack("<4f", 1.0, 0.0, 0.0, 0.0)
        for number, asset_id, owner in ((1, self.asset_id, person_id), (2, other_id, None)):
            self.sql(
                """INSERT INTO face_embeddings(source,source_face_id,asset_id,relative_path,dimensions,
                       embedding_f32,person_id,box_left,box_top,box_right,box_bottom)
                   VALUES ('test',?,?,'x',4,?,?,0.1,0.1,0.5,0.5)""", number, asset_id, vector, owner)

        found = self.send("/api/faces/find-more", person_id=person_id, exclude_face_ids=[])

        self.assertEqual([match["asset_id"] for match in found["matches"]], [other_id])
        self.assertEqual(self.queue(), [], "nothing is written for a face nobody has confirmed")

    def test_publish_metadata_leaves_a_waiting_rating_to_be_written(self):
        self.send("/api/rating", ids=[self.asset_id], rating=4)
        preview = self.send("/api/publish/preview", id=self.asset_id, description="")
        self.send("/api/publish", id=self.asset_id, description="", expected_after=preview["after"])

        self.write_queued()

        self.assertEqual(str(self.photo_search._exiftool_values(self.photo)["XMP-xmp:Rating"]), "4")


class PeopleReviewUndo(AutoWriteTestCase):
    def decide(self, person_id, action, **extra):
        return self.send("/api/people/review/decision", asset_id=self.asset_id,
                         person_id=person_id, action=action, **extra)["action_id"]

    def undo(self, action_id):
        self.send("/api/people/review/undo", action_id=action_id)

    def test_undoing_before_the_write_leaves_the_photo_untouched(self):
        person_id = self.person("Casey Example", "suggested")
        before = self.photo.read_bytes()

        self.undo(self.decide(person_id, "confirmed"))
        self.write_queued()

        self.assertEqual(self.queue(), [])
        self.assertEqual(self.edits(), [])
        self.assertEqual(self.photo.read_bytes(), before)

    def test_undoing_a_rejection_before_the_write_forgets_the_removal(self):
        person_id = self.person("Casey Example", "suggested")

        self.undo(self.decide(person_id, "rejected"))

        self.assertEqual((self.queue(), self.edits()), ([], []))

    def test_undoing_a_written_confirmation_takes_the_name_out(self):
        self.send("/api/subject", id=self.asset_id, subject="Pier")
        self.write_queued()
        person_id = self.person("Casey Example", "suggested")
        action_id = self.decide(person_id, "confirmed")
        self.write_queued()
        self.assertEqual(self.in_file(PEOPLE), ["Casey Example"])

        self.undo(action_id)
        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), [])
        self.assertNotIn("Casey Example", self.in_file(KEYWORDS))
        self.assertEqual(self.photo_search._exiftool_values(self.photo)["XMP-dc:Title"], "Pier",
                         "undo writes forward, so later changes stay")

    def test_undoing_a_written_rejection_puts_back_another_programs_name(self):
        self.put_in_file(f"-{PEOPLE}+=Casey Example", f"-{KEYWORDS}+=Casey Example")
        self.scan()
        person_id = self.person("Casey Example", "suggested")
        action_id = self.decide(person_id, "rejected")
        self.write_queued()
        self.assertEqual(self.in_file(PEOPLE), [])

        self.undo(action_id)
        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Casey Example"])
        self.assertIn("Casey Example", self.in_file(KEYWORDS))

    def test_a_correction_and_its_undo(self):
        self.put_in_file(f"-{PEOPLE}+=Casey Example")
        self.scan()
        person_id = self.person("Casey Example", "suggested")
        action_id = self.decide(person_id, "corrected", corrected_name="Robin Sample")
        self.write_queued()
        self.assertEqual(self.in_file(PEOPLE), ["Robin Sample"])

        self.undo(action_id)
        self.write_queued()

        self.assertEqual(self.in_file(PEOPLE), ["Casey Example"])
        self.assertNotIn("Robin Sample", self.in_file(KEYWORDS))

    def test_a_rejection_with_the_setting_off_is_carried_out_by_the_button(self):
        self.put_in_file(f"-{PEOPLE}+=Casey Example", f"-{KEYWORDS}+=Casey Example")
        self.scan()
        self.save_publish_settings(auto_write=False)
        self.decide(self.person("Casey Example", "suggested"), "rejected")

        self.run_write_outstanding_tags()

        self.assertEqual(self.in_file(PEOPLE), [])
        self.assertNotIn("Casey Example", self.in_file(KEYWORDS))
        self.assertEqual(self.edits(), [])

    def run_write_outstanding_tags(self):
        self.send("/api/write-tags/check", scope="all")
        self.wait_for_job({"ready", "complete", "error"})
        if self.handler.write_tags_job["state"] == "ready":
            self.send("/api/write-tags/batch", scope="all")
            self.wait_for_job({"complete", "error"})
        self.assertEqual(self.handler.write_tags_job["state"], "complete", self.handler.write_tags_job)

    def wait_for_job(self, states):
        deadline = time.monotonic() + 60
        while self.handler.write_tags_job["state"] not in states:
            self.assertLess(time.monotonic(), deadline, self.handler.write_tags_job)
            time.sleep(0.02)


class CaptionsAndTitlesFromElsewhere(AutoWriteTestCase):
    """Text LensLedger never wrote stays, and is never recorded as its own --
    a record of it would let a later write erase it."""

    CAPTION = "A caption from another program"
    TITLE = "A title from another program"
    TEXT = {
        "IFD0:ImageDescription": CAPTION, "XMP-dc:Description": CAPTION,
        "IPTC:Caption-Abstract": CAPTION, "XMP-dc:Title": TITLE,
        "IPTC:ObjectName": TITLE, "XMP-photoshop:Headline": TITLE,
    }

    def setUp(self):
        super().setUp()
        self.put_in_file(*(f"-{field}={value}" for field, value in self.TEXT.items()))
        self.scan()
        # Text found in the picture, which must not replace the caption.
        self.sql("INSERT OR REPLACE INTO text_data(asset_id,ocr_text) VALUES (?,'PLATFORM 4')",
                 self.asset_id)

    def write_and_check(self):
        before = self.writes()
        self.write_queued()
        self.assertEqual((self.writes(), self.queue()), (before + 1, []), "the photo was written")
        values = self.photo_search._exiftool_values(self.photo)
        self.assertEqual({field: values.get(field) for field in self.TEXT}, self.TEXT)
        for (recorded,) in self.sql("SELECT after_json FROM metadata_publications"):
            self.assertEqual(set(json.loads(recorded)) & set(self.TEXT), set(),
                             "a field left alone must not be recorded as written")

    def test_every_people_change_leaves_them_alone_write_after_write(self):
        with self.subTest("add"):
            self.send("/api/person/add", id=self.asset_id, name="Casey Example")
            self.write_and_check()
        casey = self.sql("SELECT id FROM people")[0][0]
        with self.subTest("a second write"):
            self.send("/api/tag/add", id=self.asset_id, tag="harbour")
            self.write_and_check()
        with self.subTest("rename"):
            self.send("/api/person/names", person_id=casey, name="Casey Placeholder", aliases=[])
            self.write_and_check()
        with self.subTest("merge"):
            other = self.person("Robin Sample", "confirmed")
            with patch.object(self.photo_search, "learn_faces", return_value={"suggestions": 0}):
                self.send("/api/person/merge", target_person_id=other, source_person_ids=[casey])
            self.write_and_check()
        with self.subTest("reject"):
            self.send("/api/person/state", id=self.asset_id, name="Robin Sample", state="rejected")
            self.write_and_check()
        with self.subTest("confirm"):
            self.send("/api/person/state", id=self.asset_id, name="Robin Sample", state="confirmed")
            self.write_and_check()

    def test_people_review_and_its_undo_leave_them_alone(self):
        for action in ("confirmed", "rejected"):
            with self.subTest(action=action):
                if action == "rejected":
                    # A name the file carries gives the rejection, and then its
                    # undo, something to write.
                    self.put_in_file(f"-{PEOPLE}+=Casey rejected")
                    self.scan()
                person_id = self.person(f"Casey {action}", "suggested")
                action_id = self.send(
                    "/api/people/review/decision", asset_id=self.asset_id,
                    person_id=person_id, action=action)["action_id"]
                self.write_and_check()
                self.send("/api/people/review/undo", action_id=action_id)
                self.write_and_check()


class PreviewAndPublishKeepsOtherText(AutoWriteTestCase):
    CAPTION = CaptionsAndTitlesFromElsewhere.CAPTION
    TITLE = CaptionsAndTitlesFromElsewhere.TITLE
    TEXT = CaptionsAndTitlesFromElsewhere.TEXT
    TITLE_FIELDS = ("XMP-dc:Title", "IPTC:ObjectName", "XMP-photoshop:Headline")
    CAPTION_FIELDS = ("IFD0:ImageDescription", "XMP-dc:Description", "IPTC:Caption-Abstract")

    def add_other_text(self):
        self.put_in_file(*(f"-{field}={value}" for field, value in self.TEXT.items()))
        self.scan()

    def publish(self, description, asset_id=None):
        asset_id = asset_id or self.asset_id
        preview = self.send("/api/publish/preview", id=asset_id, description=description)
        self.send("/api/publish", id=asset_id, description=description,
                  expected_after=preview["after"])
        return preview

    def text_in_file(self, fields, photo=None):
        values = self.photo_search._exiftool_values(photo or self.photo)
        return [values.get(field) for field in fields]

    def recorded(self):
        return json.loads(self.sql(
            "SELECT after_json FROM metadata_publications ORDER BY id DESC LIMIT 1")[0][0])

    def test_without_a_subject_another_programs_title_stays_publish_after_publish(self):
        self.add_other_text()
        for number in (1, 2):
            with self.subTest(publish=number):
                preview = self.publish(self.CAPTION)

                self.assertEqual(self.text_in_file(self.TITLE_FIELDS), [self.TITLE] * 3)
                self.assertEqual(set(preview["after"]) & set(self.TITLE_FIELDS), set())
                self.assertEqual(set(self.recorded()) & set(self.TITLE_FIELDS), set())

        self.send("/api/tag/add", id=self.asset_id, tag="harbour")
        self.write_queued()
        self.assertEqual(self.text_in_file(self.TITLE_FIELDS), [self.TITLE] * 3)

    def test_a_subject_replaces_the_title_and_removing_it_removes_that_title(self):
        self.add_other_text()
        self.send("/api/subject", id=self.asset_id, subject="Station steps")
        self.publish(self.CAPTION)
        self.assertEqual(self.text_in_file(self.TITLE_FIELDS), ["Station steps"] * 3)

        self.send("/api/subject", id=self.asset_id, subject="")
        self.publish(self.CAPTION)

        self.assertEqual(self.text_in_file(self.TITLE_FIELDS), [None] * 3)

    def test_emptying_a_caption_the_box_showed_removes_it(self):
        self.add_other_text()

        self.publish("")

        self.assertEqual(self.text_in_file(self.CAPTION_FIELDS), [None] * 3)
        self.assertEqual(self.text_in_file(self.TITLE_FIELDS), [self.TITLE] * 3)

    def test_a_heic_photos_description_is_shown_published_and_removed(self):
        photo = self.library / "2026-08-12 shore.heic"
        Image.new("RGB", (64, 48), "navy").save(photo)
        self.scan()
        asset_id = self.sql("SELECT id FROM assets WHERE relative_path=?", photo.name)[0][0]

        def shown():
            detail = self.json_response(self.get(f"/api/asset?id={asset_id}"))
            return detail["embedded_metadata"]["description"]

        self.publish(self.CAPTION, asset_id)
        self.assertEqual(shown(), self.CAPTION)

        self.publish("", asset_id)

        self.assertEqual(shown(), "")
        values = self.photo_search._exiftool_values(photo)
        self.assertEqual([values.get(field) for field in ("IFD0:ImageDescription", "XMP-dc:Description")],
                         [None, None])

    def test_a_caption_the_box_could_not_show_stays(self):
        photo = self.library / "2026-08-11 drawing.png"
        Image.new("RGB", (16, 16), "teal").save(photo)
        self.photo_search._run_exiftool(
            ["-overwrite_original", f"-XMP-dc:Description={self.CAPTION}", str(photo)])
        self.scan()
        asset_id = self.sql("SELECT id FROM assets WHERE relative_path=?", photo.name)[0][0]
        shown = self.json_response(self.get(f"/api/asset?id={asset_id}"))
        self.assertEqual(shown["embedded_metadata"]["description"], "", "the box starts empty")

        preview = self.publish("", asset_id)

        self.assertEqual(self.text_in_file(["XMP-dc:Description"], photo), [self.CAPTION])
        self.assertNotIn("XMP-dc:Description", preview["after"])


class SavedDescriptions(AutoWriteTestCase):
    """A description typed in the side panel is saved, then written like a tag."""

    CAPTION = CaptionsAndTitlesFromElsewhere.CAPTION
    CAPTION_FIELDS = PreviewAndPublishKeepsOtherText.CAPTION_FIELDS
    text_in_file = PreviewAndPublishKeepsOtherText.text_in_file
    publish = PreviewAndPublishKeepsOtherText.publish
    run_write_outstanding_tags = PeopleReviewUndo.run_write_outstanding_tags
    wait_for_job = PeopleReviewUndo.wait_for_job

    def describe(self, text, asset_id=None):
        return self.send("/api/description", id=asset_id or self.asset_id, description=text)

    def panel(self, asset_id=None):
        detail = self.json_response(self.get(f"/api/asset?id={asset_id or self.asset_id}"))
        return detail["description"], detail["description_pending"]

    def saved(self):
        return self.sql("SELECT caption, caption_state FROM text_data WHERE asset_id=?",
                        self.asset_id)

    def test_it_is_saved_at_once_and_written_a_little_later(self):
        answer = self.describe("  A quiet pier\r\nat dusk  ")

        self.assertEqual(answer["description"], "A quiet pier\nat dusk")
        self.assertEqual(self.panel(), ("A quiet pier\nat dusk", True))
        self.assertEqual(len(self.queue()), 1)

        self.write_queued()

        self.assertEqual(self.text_in_file(self.CAPTION_FIELDS), ["A quiet pier\nat dusk"] * 3)
        self.assertEqual(self.panel(), ("A quiet pier\nat dusk", False))
        self.assertEqual(self.saved(), [("A quiet pier\nat dusk", 2)])

    def test_search_finds_it_straight_away(self):
        self.describe("A xylophone on the pier")

        self.assertEqual(self.sql(
            "SELECT asset_id FROM search_fts WHERE search_fts MATCH 'xylophone'"), [(self.asset_id,)])

    def test_it_replaces_another_programs_caption_and_text_found_in_the_picture(self):
        self.put_in_file(*(f"-{field}={self.CAPTION}" for field in self.CAPTION_FIELDS))
        self.scan()
        self.sql("INSERT OR REPLACE INTO text_data(asset_id,ocr_text) VALUES (?,'PLATFORM 4')",
                 self.asset_id)

        self.describe("A quiet pier")
        self.write_queued()

        self.assertEqual(self.text_in_file(self.CAPTION_FIELDS), ["A quiet pier"] * 3)

    def test_a_caption_changed_elsewhere_afterwards_is_kept(self):
        self.describe("A quiet pier")
        self.write_queued()
        self.put_in_file(*(f"-{field}={self.CAPTION}" for field in self.CAPTION_FIELDS))
        self.scan()

        self.send("/api/tag/add", id=self.asset_id, tag="harbour")
        self.write_queued()

        self.assertEqual(self.text_in_file(self.CAPTION_FIELDS), [self.CAPTION] * 3)
        self.assertEqual(self.panel(), (self.CAPTION, False))

    def test_removing_it_takes_it_out_and_found_text_does_not_stand_in(self):
        self.sql("INSERT OR REPLACE INTO text_data(asset_id,ocr_text) VALUES (?,'PLATFORM 4')",
                 self.asset_id)
        self.describe("A quiet pier")
        self.write_queued()

        self.describe("")
        self.write_queued()
        self.send("/api/tag/add", id=self.asset_id, tag="harbour")
        self.write_queued()

        self.assertEqual(self.text_in_file(self.CAPTION_FIELDS), [None] * 3)
        self.assertEqual(self.panel(), ("", False))

    def test_a_failed_write_leaves_it_waiting(self):
        self.describe("A quiet pier")
        with self.failing_write("not a valid photo"):
            self.handler.auto_write_step(now=time.time() + 60)

        self.assertEqual(self.saved(), [("A quiet pier", 1)])
        self.assertEqual(self.panel(), ("A quiet pier", True))

    def test_one_saved_while_the_photo_is_being_written_is_written_next(self):
        self.describe("First wording")
        real = self.photo_search._run_exiftool_write

        def change_midway(*arguments):
            result = real(*arguments)
            if not later:
                later.append(True)
                self.sql("UPDATE text_data SET caption='Second wording' WHERE asset_id=?",
                         self.asset_id)
                self.sql("UPDATE tag_write_queue SET token='newer'")
            return result

        later = []
        with patch.object(self.photo_search, "_run_exiftool_write", side_effect=change_midway):
            self.handler.auto_write_step(now=time.time() + 60)

        self.assertEqual(self.saved(), [("Second wording", 1)])
        self.write_queued()
        self.assertEqual(self.text_in_file(self.CAPTION_FIELDS), ["Second wording"] * 3)

    def test_with_the_setting_off_write_outstanding_tags_writes_it(self):
        self.save_publish_settings(auto_write=False)
        self.describe("A quiet pier")
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.text_in_file(self.CAPTION_FIELDS), [None] * 3)

        self.run_write_outstanding_tags()

        self.assertEqual(self.text_in_file(self.CAPTION_FIELDS), ["A quiet pier"] * 3)
        self.assertEqual(self.panel(), ("A quiet pier", False))

    def test_with_the_setting_off_preview_and_publish_writes_it(self):
        self.save_publish_settings(auto_write=False)
        self.describe("A quiet pier")

        self.publish("A quiet pier")

        self.assertEqual(self.text_in_file(self.CAPTION_FIELDS), ["A quiet pier"] * 3)
        self.assertEqual(self.saved(), [("A quiet pier", 2)])

    def test_publishing_without_a_description_records_none(self):
        self.publish("")

        self.assertEqual(self.sql(
            "SELECT caption_state FROM text_data WHERE asset_id=? AND caption_state<>0",
            self.asset_id), [])

    def test_restoring_the_safety_copy_takes_the_description_back_too(self):
        self.save_publish_settings(keep_write_copies=True)
        self.describe("A quiet pier")
        self.write_queued()

        self.send("/api/publish/restore", id=self.asset_id)

        self.assertEqual(self.text_in_file(self.CAPTION_FIELDS), [None] * 3)
        self.assertEqual(self.panel(), ("", False))
        self.assertEqual(self.saved(), [("", 0)])

    def test_a_sidecar_keeps_it_through_later_writes(self):
        self.save_publish_settings(embed=False, sidecar_types={"jpeg": True})
        self.describe("A quiet pier")
        self.write_queued()
        self.assertEqual(self.panel(), ("A quiet pier", False))

        self.send("/api/tag/add", id=self.asset_id, tag="harbour")
        self.write_queued()

        sidecar = self.photo.with_suffix(".xmp").read_text(encoding="utf-8")
        self.assertIn("A quiet pier", sidecar)
        self.assertEqual(self.panel(), ("A quiet pier", False))


class WaitingAndFailing(AutoWriteTestCase):
    def add_person(self):
        self.send("/api/person/add", id=self.asset_id, name="Orla Brightwater")

    def test_a_busy_file_is_tried_again_and_then_listed(self):
        self.add_person()
        now = time.time() + 60
        with self.failing_write("Error renaming temporary file"):
            for attempt, delay in enumerate(tag_queue.RETRY_DELAYS, 1):
                self.handler.auto_write_step(now=now)
                self.assertEqual(self.queue(), [(self.asset_id, attempt, "")])
                self.assertAlmostEqual(
                    self.handler.auto_write_step(now=now), delay, delta=0.5)
                now += delay + 1
            self.handler.auto_write_step(now=now)

        [(_asset, attempts, error)] = self.queue()
        self.assertEqual(attempts, len(tag_queue.RETRY_DELAYS) + 1)
        self.assertIn("renaming", error)
        status = self.json_response(self.get("/api/write-queue/status?detail=1"))
        self.assertEqual((status["waiting"], status["failed"]), (0, 1))
        [failure] = status["failures"]
        self.assertEqual((failure["path"], failure["kind"]), (self.photo.name, "file_in_use"))
        self.assertIsNone(self.handler.auto_write_step(now=now + 3600), "nothing is left to try")
        self.assertEqual(self.json_response(self.get("/api/publish/pending"))["total_photos"], 1)

    def test_a_failure_that_will_not_pass_is_listed_at_once_and_the_name_is_saved(self):
        self.add_person()
        with self.failing_write("Not a valid JPG"):
            self.write_queued()

        [(_asset, attempts, error)] = self.queue()
        self.assertEqual((attempts, error), (1, "Not a valid JPG"))
        self.assertEqual(self.sql("SELECT state FROM asset_people"), [("confirmed",)])
        self.assertTrue(self.json_response(
            self.get("/api/write-queue/status?detail=1"))["failures"][0]["repairable"])

    def test_a_new_change_tries_a_listed_photo_again(self):
        self.add_person()
        with self.failing_write("Not a valid JPG"):
            self.write_queued()

        self.send("/api/tag/add", id=self.asset_id, tag="harbour")

        self.assertEqual(self.queue(), [(self.asset_id, 0, "")])
        self.write_queued()
        self.assertEqual(self.queue(), [])

    def test_another_programs_sidecar_is_listed_and_left_alone(self):
        self.save_publish_settings(embed=False, sidecar_types={"jpeg": True})
        foreign = self.photo.with_suffix(".xmp")
        foreign.write_text("<x:xmpmeta xmlns:x='adobe:ns:meta/'>another program</x:xmpmeta>",
                           encoding="utf-8")
        self.add_person()

        self.write_queued()

        self.assertIn("sidecar", self.queue()[0][2])
        self.assertIn("another program", foreign.read_text(encoding="utf-8"))

    def test_a_missing_photo_gets_no_sidecar(self):
        self.save_publish_settings(embed=False, sidecar_types={"jpeg": True})
        self.add_person()
        self.photo.unlink()

        self.write_queued()

        self.assertIn("no longer on disk", self.queue()[0][2])
        self.assertFalse(self.photo.with_suffix(".xmp").exists())

    def test_a_write_cut_off_earlier_is_not_written_over(self):
        self.sql(
            """INSERT INTO metadata_publications
               (asset_id,relative_path,backup_path,before_json,after_json,published_at)
               VALUES (?,?,'copy.jpg','{}','{}','2026-01-01T00:00:00+00:00')""",
            self.asset_id, self.photo.name)
        before = self.photo.read_bytes()
        self.add_person()

        self.write_queued()

        self.assertEqual(self.photo.read_bytes(), before)
        self.assertIn("cut off", self.queue()[0][2])

        self.send("/api/publish/interrupted", action="keep")
        self.write_queued()
        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])

    def test_writing_waits_for_scans_and_for_write_outstanding_tags(self):
        self.add_person()
        before = self.photo.read_bytes()
        for attribute, job in (("write_tags_job", {"state": "running"}),
                               ("library_job", {"state": "scanning"})):
            with self.subTest(job=attribute), patch.object(self.handler, attribute, job):
                self.assertEqual(self.handler.auto_write_step(now=time.time() + 60), 1.0)
                self.assertEqual(self.photo.read_bytes(), before)
                self.assertTrue(self.json_response(self.get("/api/write-queue/status"))["paused"])

    def test_writing_carries_on_during_the_other_scans(self):
        self.add_person()
        with patch.object(self.handler, "ocr_job", {"state": "running"}), \
             patch.object(self.handler, "face_scan_job", {"state": "running"}):
            self.write_queued()

        self.assertEqual(self.queue(), [])

    def test_a_change_made_during_a_write_is_written_next(self):
        self.add_person()
        real = self.photo_search._run_exiftool_write
        added = []

        def write_while_tagging(options, target):
            if not added:
                added.append(True)
                self.send("/api/tag/add", id=self.asset_id, tag="harbour")
            return real(options, target)

        with patch.object(self.photo_search, "_run_exiftool_write", write_while_tagging):
            self.assertEqual(self.handler.auto_write_step(now=time.time() + 60), 0.05)
            self.assertEqual([row[0] for row in self.queue()], [self.asset_id])
            self.assertNotIn("harbour", self.in_file(KEYWORDS))
            self.write_queued()

        self.assertIn("harbour", self.in_file(KEYWORDS))
        self.assertEqual(self.queue(), [])

    def test_a_photo_in_the_review_bin_waits_there(self):
        self.add_person()
        self.sql("UPDATE assets SET in_review_bin=1")
        before = self.photo.read_bytes()

        self.write_queued()

        self.assertEqual(self.photo.read_bytes(), before)
        self.assertEqual(len(self.queue()), 1)

    def test_restoring_a_safety_copy_takes_the_photo_off_the_queue(self):
        self.save_publish_settings(keep_write_copies=True)
        self.add_person()
        self.write_queued()
        self.send("/api/tag/add", id=self.asset_id, tag="harbour")

        self.send("/api/publish/restore", id=self.asset_id)

        self.assertEqual(self.queue(), [])

    def test_write_outstanding_tags_writes_a_listed_photo_and_clears_it(self):
        self.add_person()
        with self.failing_write("Not a valid JPG"):
            self.write_queued()

        PeopleReviewUndo.run_write_outstanding_tags(self)

        self.assertEqual(self.in_file(PEOPLE), ["Orla Brightwater"])
        self.assertEqual(self.queue(), [])

    wait_for_job = PeopleReviewUndo.wait_for_job

    def test_the_queue_outlives_the_photo_it_names_no_longer(self):
        from photo_index import connect

        self.add_person()
        with connect(Path(self.database)) as con:
            con.execute("DELETE FROM assets")

        self.assertEqual(self.queue(), [])


class TheWriterThread(unittest.TestCase):
    def test_it_calls_the_step_until_stopped_and_survives_an_error(self):
        called, twice = [], threading.Event()

        def step():
            called.append(True)
            if len(called) == 1:
                writer.wake()
                raise RuntimeError("catalog unavailable")
            twice.set()
            return None

        writer = tag_queue.TagWriter(step)
        writer.IDLE_SECONDS = 0.01
        writer.start()
        self.assertTrue(twice.wait(5))
        writer.stop(5)
        count = len(called)
        time.sleep(0.05)

        self.assertEqual(len(called), count, "nothing runs after stop")


if __name__ == "__main__":
    unittest.main()
