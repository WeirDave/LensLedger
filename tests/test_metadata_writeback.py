from __future__ import annotations

import isolated_data  # noqa: F401
import array
import json
import math
import os
import sqlite3
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image


class TestXmpSidecar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.photo = Path(self.tmp.name) / "test.jpg"
        Image.new("RGB", (32, 24), (10, 20, 30)).save(self.photo, quality=92)

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_sidecar_creates_xmp_file(self):
        from xmp_sidecar import write_sidecar, sidecar_exists

        self.assertFalse(sidecar_exists(self.photo))
        path = write_sidecar(
            self.photo,
            title="Test Photo",
            description="A test description",
            keywords=["landscape", "nature", "forest"],
            people=["Alice", "Bob"],
        )
        self.assertTrue(path.exists())
        self.assertEqual(path.suffix, ".xmp")
        self.assertTrue(sidecar_exists(self.photo))

        content = path.read_text(encoding="utf-8")
        self.assertIn("Test Photo", content)
        self.assertIn("A test description", content)
        self.assertIn("landscape", content)
        self.assertIn("nature", content)
        self.assertIn("forest", content)
        self.assertIn("Alice", content)
        self.assertIn("Bob", content)
        self.assertIn("dc:subject", content)
        self.assertIn("Iptc4xmpExt:PersonInImage", content)

    def test_build_xmp_escapes_special_characters(self):
        from xmp_sidecar import build_xmp

        xmp = build_xmp(title='Photo & "Friends"', description="<test>")
        self.assertIn("&amp;", xmp)
        self.assertIn("&lt;test&gt;", xmp)
        self.assertIn("&quot;", xmp)
        self.assertNotIn("&Friends", xmp)

    def test_build_xmp_with_empty_fields(self):
        from xmp_sidecar import build_xmp

        xmp = build_xmp()
        self.assertIn("rdf:RDF", xmp)
        self.assertNotIn("dc:title", xmp)
        self.assertNotIn("dc:description", xmp)
        self.assertNotIn("dc:subject", xmp)
        self.assertNotIn("PersonInImage", xmp)

    def test_sidecar_overwrites_existing(self):
        from xmp_sidecar import write_sidecar

        write_sidecar(self.photo, keywords=["old"])
        xmp_path = self.photo.with_suffix(".xmp")
        self.assertIn("old", xmp_path.read_text(encoding="utf-8"))

        write_sidecar(self.photo, keywords=["new"])
        content = xmp_path.read_text(encoding="utf-8")
        self.assertIn("new", content)
        self.assertNotIn("old", content)

    FOREIGN_SIDECAR = ('<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
                    '<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Adobe XMP Core 7.0">\n'
                    '<crs:Exposure2012>+0.35</crs:Exposure2012>\n</x:xmpmeta>')

    def test_a_sidecar_from_another_program_is_not_replaced(self):
        from xmp_sidecar import SidecarRefused, write_sidecar

        xmp_path = self.photo.with_suffix(".xmp")
        xmp_path.write_text(self.FOREIGN_SIDECAR, encoding="utf-8")

        with self.assertRaises(SidecarRefused) as refused:
            write_sidecar(self.photo, keywords=["new"])

        self.assertIn("another program", str(refused.exception))
        self.assertEqual(xmp_path.read_text(encoding="utf-8"), self.FOREIGN_SIDECAR)

    def test_a_sidecar_that_cannot_be_read_as_text_is_treated_as_another_programs(self):
        from xmp_sidecar import SidecarRefused, write_sidecar

        xmp_path = self.photo.with_suffix(".xmp")
        xmp_path.write_bytes(b"\xff\xfe\x00\x80 not utf-8")

        with self.assertRaises(SidecarRefused):
            write_sidecar(self.photo, keywords=["new"])

        self.assertEqual(xmp_path.read_bytes(), b"\xff\xfe\x00\x80 not utf-8")

    def test_an_empty_sidecar_left_by_an_interrupted_write_is_replaced(self):
        from xmp_sidecar import write_sidecar

        xmp_path = self.photo.with_suffix(".xmp")
        xmp_path.write_bytes(b"")

        write_sidecar(self.photo, keywords=["new"])

        self.assertIn("new", xmp_path.read_text(encoding="utf-8"))

    def test_an_interrupted_sidecar_write_leaves_the_old_sidecar_whole(self):
        import xmp_sidecar

        xmp_path = self.photo.with_suffix(".xmp")
        xmp_sidecar.write_sidecar(self.photo, keywords=["old"])
        before = xmp_path.read_text(encoding="utf-8")

        with patch.object(xmp_sidecar.os, "replace", side_effect=OSError("disk went away")):
            with self.assertRaises(OSError):
                xmp_sidecar.write_sidecar(self.photo, keywords=["new"])

        self.assertEqual(xmp_path.read_text(encoding="utf-8"), before)
        self.assertEqual(sorted(path.name for path in Path(self.tmp.name).iterdir()),
                         ["test.jpg", "test.xmp"], "no half-written file is left beside the photo")

    def test_a_sidecar_is_owned_by_the_file_that_cannot_carry_tags_itself(self):
        from photo_search import sidecar_owner

        folder = Path(self.tmp.name)
        for name in ("IMG_1.jpg", "IMG_1.CR2", "IMG_1.mov", "alone.png", "pair.png", "pair.jpg", "anim.gif", "anim.jpeg"):
            (folder / name).write_bytes(b"x")

        self.assertEqual(sidecar_owner(folder / "IMG_1.jpg"), folder / "IMG_1.CR2")
        self.assertEqual(sidecar_owner(folder / "IMG_1.CR2"), folder / "IMG_1.CR2")
        self.assertEqual(sidecar_owner(folder / "alone.png"), folder / "alone.png")
        self.assertEqual(sidecar_owner(folder / "pair.png"), folder / "pair.jpg", "among equals the first name owns it")
        self.assertEqual(sidecar_owner(folder / "pair.jpg"), folder / "pair.jpg")
        self.assertEqual(sidecar_owner(folder / "anim.jpeg"), folder / "anim.gif")

    def test_a_video_of_the_same_name_does_not_take_the_sidecar(self):
        from photo_search import sidecar_owner

        folder = Path(self.tmp.name)
        (folder / "clip.mov").write_bytes(b"x")
        (folder / "clip.gif").write_bytes(b"x")
        self.assertEqual(sidecar_owner(folder / "clip.gif"), folder / "clip.gif")

    def test_sidecar_carries_a_rating_and_is_still_recognised_as_ours(self):
        import xml.etree.ElementTree as ET
        from xmp_sidecar import write_sidecar, is_lensledger_sidecar

        path = write_sidecar(self.photo, title="Test Photo", keywords=["forest"], rating=4)
        content = path.read_text(encoding="utf-8")
        namespace = {"xmp": "http://ns.adobe.com/xap/1.0/"}
        ratings = ET.fromstring(content[content.index("<x:xmpmeta"):content.index("<?xpacket end")]).findall(
            ".//xmp:Rating", namespace)
        self.assertEqual([element.text for element in ratings], ["4"])
        self.assertTrue(is_lensledger_sidecar(content),
                        "a sidecar with a rating must still be recognised as LensLedger's own")

    def test_sidecar_writes_no_rating_element_for_an_unrated_photo(self):
        from xmp_sidecar import build_xmp

        unrated = build_xmp(title="Test Photo", keywords=["forest"])
        for rating in (0, 6, -1):
            with self.subTest(rating=rating):
                self.assertEqual(build_xmp(title="Test Photo", keywords=["forest"], rating=rating), unrated)
        self.assertNotIn("Rating", unrated)


class TestSemanticClassify(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.sqlite3"
        environment = patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": self.tmp.name})
        environment.start()
        self.addCleanup(environment.stop)
        from photo_index import connect
        with connect(self.db_path) as con:
            pass

    def tearDown(self):
        self.tmp.cleanup()

    def _make_encoder(self, vocab_scores: dict[str, float]):
        """Create a mock encoder that returns predetermined scores."""
        encoder = MagicMock()
        encoder.identity = "test-model"

        def encode_text(prompt):
            for term, score in vocab_scores.items():
                if term in prompt:
                    vec = [score] + [0.0] * 511
                    length = math.sqrt(sum(v * v for v in vec))
                    return tuple(v / length for v in vec)
            return tuple([0.01] * 512)

        encoder.encode_text = encode_text
        return encoder

    def _make_embedding(self, value: float = 1.0) -> bytes:
        vec = [value] + [0.0] * 511
        length = math.sqrt(sum(v * v for v in vec))
        normalized = [v / length for v in vec]
        return array.array("f", normalized).tobytes()

    def test_classify_asset_returns_top_matches(self):
        from semantic_classify import classify_asset, _vocab_cache
        _vocab_cache.clear()

        encoder = self._make_encoder({
            "landscape": 0.9,
            "portrait": 0.1,
            "food": 0.05,
        })
        embedding = self._make_embedding(1.0)

        results = classify_asset(embedding, encoder, threshold=0.0, top_n=3)
        self.assertTrue(len(results) > 0)
        terms = [term for term, score in results]
        self.assertIn("landscape", terms)

    def test_classify_library_stores_tags(self):
        from photo_index import connect
        from semantic_classify import classify_library, _vocab_cache
        _vocab_cache.clear()

        embedding = self._make_embedding(1.0)
        with connect(self.db_path) as con:
            con.execute(
                "INSERT INTO assets(path, relative_path, folder, filename, extension, media_type, "
                "size_bytes, mtime_ns, metadata_scanned, location_scanned, face_scanned, in_review_bin, indexed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, 0, datetime('now'))",
                ("/test/photo.jpg", "photo.jpg", "test", "photo.jpg", ".jpg", "image", 1000, 0),
            )
            asset_id = con.execute("SELECT id FROM assets").fetchone()[0]
            con.execute(
                "INSERT INTO semantic_embeddings(asset_id, model, dimensions, embedding_f32, updated_at) "
                "VALUES (?, ?, ?, ?, datetime('now'))",
                (asset_id, "test-model", 512, embedding),
            )

        encoder = self._make_encoder({"landscape": 0.9})
        result = classify_library(self.db_path, encoder=encoder, threshold=0.0, top_n=5)
        self.assertEqual(result["classified"], 1)
        self.assertGreater(result["tags_added"], 0)

        with connect(self.db_path) as con:
            auto_tags = con.execute(
                "SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id "
                "WHERE at.asset_id=? AND at.source='semantic_auto'", (asset_id,)
            ).fetchall()
        self.assertGreater(len(auto_tags), 0)

    def test_clear_classifications(self):
        from photo_index import connect
        from semantic_classify import clear_classifications

        with connect(self.db_path) as con:
            con.execute(
                "INSERT INTO assets(path, relative_path, folder, filename, extension, media_type, "
                "size_bytes, mtime_ns, metadata_scanned, location_scanned, face_scanned, in_review_bin, indexed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, 0, datetime('now'))",
                ("/test/photo.jpg", "photo.jpg", "test", "photo.jpg", ".jpg", "image", 1000, 0),
            )
            asset_id = con.execute("SELECT id FROM assets").fetchone()[0]
            tag_id = con.execute("INSERT INTO tags(name) VALUES ('test_tag') RETURNING id").fetchone()[0]
            con.execute(
                "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) VALUES (?, ?, 'semantic_auto', 0.5)",
                (asset_id, tag_id),
            )

        removed = clear_classifications(self.db_path)
        self.assertEqual(removed, 1)

        with connect(self.db_path) as con:
            remaining = con.execute(
                "SELECT COUNT(*) FROM asset_tags WHERE source='semantic_auto'"
            ).fetchone()[0]
        self.assertEqual(remaining, 0)

    def _encoder_with_cosines(self, cosines: dict[str, float], identity: str = "test-model"):
        """An encoder whose text vector for each listed term has that cosine
        with the photo embedding built by _make_embedding (every other term
        scores 0.05)."""
        encoder = MagicMock()
        encoder.identity = identity
        by_prompt = {f"a photo of {term}": value for term, value in cosines.items()}

        def encode_text(prompt):
            value = by_prompt.get(prompt, 0.05)
            return tuple([value, math.sqrt(1 - value * value)] + [0.0] * 510)

        encoder.encode_text = encode_text
        return encoder

    def _add_photo(self, name: str, model: str = "test-model") -> int:
        from photo_index import connect
        with connect(self.db_path) as con:
            con.execute(
                "INSERT INTO assets(path, relative_path, folder, filename, extension, media_type, "
                "size_bytes, mtime_ns, metadata_scanned, location_scanned, face_scanned, in_review_bin, indexed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, 0, datetime('now'))",
                (f"/test/{name}", name, "test", name, ".jpg", "image", 1000, 0),
            )
            asset_id = con.execute("SELECT id FROM assets WHERE relative_path=?", (name,)).fetchone()[0]
            con.execute(
                "INSERT INTO semantic_embeddings(asset_id, model, dimensions, embedding_f32, updated_at) "
                "VALUES (?, ?, ?, ?, datetime('now'))",
                (asset_id, model, 512, self._make_embedding(1.0)),
            )
        return asset_id

    def _auto_tags(self, asset_id: int) -> list[str]:
        from photo_index import connect
        with connect(self.db_path) as con:
            return [row[0] for row in con.execute(
                "SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id "
                "WHERE at.asset_id=? AND at.source='semantic_auto' ORDER BY at.confidence DESC", (asset_id,))]

    def test_vocabulary_names_everyday_subjects(self):
        from semantic_classify import VOCABULARY

        self.assertGreaterEqual(len(VOCABULARY), 400)
        self.assertEqual(len(VOCABULARY), len(set(VOCABULARY)), "no term may be listed twice")
        for term in ("deer", "fox", "horse", "owl", "bridge", "birthday cake", "waterfall",
                     "sailboat", "pizza", "guitar", "cathedral"):
            self.assertIn(term, VOCABULARY)

    def test_only_terms_that_stand_out_for_the_photo_are_kept(self):
        from semantic_classify import classify_asset, _vocab_cache
        _vocab_cache.clear()

        encoder = self._encoder_with_cosines(
            {"deer": 0.30, "elk": 0.29, "wildlife": 0.26, "forest": 0.25, "animal": 0.20})
        results = classify_asset(self._make_embedding(1.0), encoder)
        self.assertEqual([term for term, _score in results], ["deer", "elk"])

    def test_nothing_is_tagged_when_no_term_reaches_the_floor(self):
        from semantic_classify import classify_asset, _vocab_cache
        _vocab_cache.clear()

        encoder = self._encoder_with_cosines({"deer": 0.15, "forest": 0.14})
        self.assertEqual(classify_asset(self._make_embedding(1.0), encoder), [])

    def test_a_photo_gets_at_most_top_n_terms(self):
        from semantic_classify import classify_asset, _vocab_cache
        _vocab_cache.clear()

        encoder = self._encoder_with_cosines(
            {"deer": 0.30, "elk": 0.30, "moose": 0.30, "horse": 0.30, "fox": 0.30, "wolf": 0.30})
        self.assertEqual(len(classify_asset(self._make_embedding(1.0), encoder, top_n=3)), 3)
        self.assertEqual(len(classify_asset(self._make_embedding(1.0), encoder)), 5)

    def test_classification_leaves_tagged_photos_alone_once_the_vocabulary_is_current(self):
        from semantic_classify import classify_library, _vocab_cache
        _vocab_cache.clear()

        photo = self._add_photo("a.jpg")
        encoder = self._encoder_with_cosines({"deer": 0.30})
        classify_library(self.db_path, encoder=encoder)
        self.assertEqual(self._auto_tags(photo), ["deer"])

        from photo_index import connect
        with connect(self.db_path) as con:
            tag_id = con.execute("INSERT INTO tags(name) VALUES ('kept') RETURNING id").fetchone()[0]
            con.execute("INSERT INTO asset_tags(asset_id, tag_id, source, confidence) "
                        "VALUES (?, ?, 'semantic_auto', 0.1)", (photo, tag_id))
        result = classify_library(self.db_path, encoder=encoder)
        self.assertEqual(result["total"], 0)
        self.assertIn("kept", self._auto_tags(photo))

    def test_photos_tagged_under_an_older_vocabulary_are_tagged_again(self):
        from photo_index import connect
        from semantic_classify import classify_library, _vocab_cache, VOCABULARY_VERSION_KEY
        _vocab_cache.clear()

        photo = self._add_photo("a.jpg")
        with connect(self.db_path) as con:
            tag_id = con.execute("INSERT INTO tags(name) VALUES ('landscape') RETURNING id").fetchone()[0]
            con.execute("INSERT INTO asset_tags(asset_id, tag_id, source, confidence) "
                        "VALUES (?, ?, 'semantic_auto', 0.23)", (photo, tag_id))
            con.execute("INSERT INTO library_metadata(key, value) VALUES (?, '1')", (VOCABULARY_VERSION_KEY,))

        result = classify_library(self.db_path, encoder=self._encoder_with_cosines({"deer": 0.30}))
        self.assertEqual(result["classified"], 1)
        self.assertEqual(self._auto_tags(photo), ["deer"], "the earlier tag is replaced, not added to")

    def test_retag_replaces_automatic_tags_on_every_photo(self):
        from semantic_classify import classify_library, _vocab_cache
        _vocab_cache.clear()

        photo = self._add_photo("a.jpg")
        classify_library(self.db_path, encoder=self._encoder_with_cosines({"deer": 0.30}))
        _vocab_cache.clear()
        classify_library(self.db_path, encoder=self._encoder_with_cosines({"fox": 0.30}), retag=True)
        self.assertEqual(self._auto_tags(photo), ["fox"])

    def test_an_interrupted_pass_does_not_mark_the_library_as_tagged(self):
        from semantic_classify import classify_library, _stored_vocabulary_version, _vocab_cache
        _vocab_cache.clear()

        self._add_photo("a.jpg")
        result = classify_library(self.db_path, encoder=self._encoder_with_cosines({"deer": 0.30}),
                                  should_cancel=lambda: True)
        self.assertTrue(result["cancelled"])
        self.assertEqual(_stored_vocabulary_version(self.db_path), 0)

    def test_the_model_is_not_loaded_when_no_photo_needs_tagging(self):
        from semantic_classify import classify_library

        with patch("semantic_index.encoder_for", side_effect=AssertionError("model loaded")):
            result = classify_library(self.db_path)
        self.assertEqual(result["total"], 0)

    def test_vectors_from_a_different_model_are_not_scored(self):
        from semantic_classify import classify_library, _vocab_cache
        _vocab_cache.clear()

        photo = self._add_photo("a.jpg", model="another-model")
        result = classify_library(self.db_path, encoder=self._encoder_with_cosines({"deer": 0.30}))
        self.assertEqual(result["total"], 0)
        self.assertEqual(self._auto_tags(photo), [])


class TestPublishSettings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        environment = patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": self.tmp.name})
        environment.start()
        self.addCleanup(environment.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_publish_defaults_in_settings(self):
        from settings_config import load_settings

        settings = load_settings()
        publish = settings.get("publish", {})
        self.assertEqual(publish["write_mode"], "embedded")
        self.assertTrue(publish["auto_classify"])
        self.assertAlmostEqual(publish["classify_threshold"], 0.19)
        self.assertEqual(publish["classify_top_n"], 5)

    def test_save_and_load_publish_settings(self):
        from settings_config import load_settings, save_settings

        settings = load_settings()
        settings["publish"]["write_mode"] = "sidecar"
        settings["publish"]["auto_classify"] = True
        save_settings(settings)

        reloaded = load_settings()
        self.assertEqual(reloaded["publish"]["write_mode"], "sidecar")
        self.assertTrue(reloaded["publish"]["auto_classify"])


class TestWriteTagsEndpoint(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.data = self.root / "data"
        self.library = self.root / "photos"
        self.library.mkdir()
        self.photo = self.library / "2026-08-09 sample.jpg"
        Image.new("RGB", (32, 24), (24, 80, 140)).save(self.photo, quality=92)
        self.environment = patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": str(self.data)})
        self.environment.start()

        import library_config
        import photo_search
        from photo_index import scan_library

        self.photo_search = photo_search
        self._patched_state = patch.object(library_config, "library_state_file", return_value=self.data / "library-state.json")
        self._patched_db_root = patch.object(library_config, "library_database_root", return_value=self.data / "Libraries")
        self._patched_state.start()
        self._patched_db_root.start()
        self.database = self.root / "library.sqlite3"
        self.assertEqual(scan_library(self.library, self.database), 0)
        self._patched_backup_root = patch.object(
            photo_search, "metadata_backup_root",
            return_value=self.data / "Metadata Backups",
        )
        self._patched_backup_root.start()
        photo_search.SearchHandler.current_library = (self.library.resolve(), self.database)
        photo_search.SearchHandler.csrf_token = "test-csrf"
        photo_search.SearchHandler.library_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.library_cancel.clear()
        photo_search.SearchHandler.ocr_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.ocr_cancel.clear()
        photo_search.SearchHandler.semantic_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.semantic_cancel.clear()
        photo_search.SearchHandler.semantic_install_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.face_scan_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.face_scan_cancel.clear()
        photo_search.SearchHandler.face_install_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.scan_all_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.scan_all_cancel.clear()
        photo_search.SearchHandler.classify_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.classify_cancel.clear()
        photo_search.SearchHandler.write_tags_job = {"state": "idle", "message": ""}
        photo_search.SearchHandler.write_tags_cancel.clear()
        photo_search.SearchHandler.write_tags_plan = None
        photo_search.SearchHandler.people_merge_lock = threading.Lock()
        photo_search.SearchHandler.update_job = {"state": "idle", "message": ""}
        from http.server import ThreadingHTTPServer
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), photo_search.SearchHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        con = sqlite3.connect(self.database)
        self.asset_id = int(con.execute("SELECT id FROM assets").fetchone()[0])
        con.close()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        import console_log
        console_log.shutdown()
        self._patched_backup_root.stop()
        self._patched_db_root.stop()
        self._patched_state.stop()
        self.environment.stop()
        self.temporary.cleanup()

    def post(self, path, body, *, csrf="test-csrf"):
        import urllib.request
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps({**body, "csrf": csrf}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        return urllib.request.urlopen(request, timeout=30)

    def json_response(self, response):
        with response:
            return json.loads(response.read())

    def test_write_tags_sidecar_mode(self):
        from photo_index import connect
        con = sqlite3.connect(self.database)
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('sunset')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) VALUES (?, ?, 'semantic_auto', 0.5)",
            (self.asset_id, tag_id),
        )
        con.commit()
        con.close()

        result = self.json_response(self.post(
            "/api/write-tags",
            {"id": self.asset_id, "write_mode": "sidecar"},
        ))
        self.assertTrue(result["ok"])
        self.assertTrue(result["wrote_sidecar"])
        self.assertFalse(result["wrote_embedded"])

        xmp_path = self.photo.with_suffix(".xmp")
        self.assertTrue(xmp_path.exists())
        content = xmp_path.read_text(encoding="utf-8")
        self.assertIn("sunset", content)

    def _seed_every_category(self):
        """Give the photo one of each thing "Write outstanding tags" promises to write."""
        con = sqlite3.connect(self.database)
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('sunset')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) VALUES (?, ?, 'semantic_auto', 0.5)",
            (self.asset_id, tag_id),
        )
        person_id = int(con.execute("INSERT INTO people(name) VALUES ('Marta Quill')").lastrowid)
        con.execute(
            "INSERT INTO asset_people(asset_id, person_id, state, source, updated_at) "
            "VALUES (?, ?, 'confirmed', 'test', datetime('now'))",
            (self.asset_id, person_id),
        )
        con.execute(
            "INSERT INTO text_data(asset_id, ocr_text, ocr_scanned) VALUES (?, ?, 1) "
            "ON CONFLICT(asset_id) DO UPDATE SET ocr_text=excluded.ocr_text, ocr_scanned=1",
            (self.asset_id, "PLATFORM 4 DEPARTURES"),
        )
        con.execute(
            "INSERT INTO asset_annotations(relative_path, subject, tags) VALUES (?, ?, '')",
            (self.photo.name, "Station steps"),
        )
        con.commit()
        con.close()
        return {
            "keywords": "sunset",
            "people": "Marta Quill",
            "description": "PLATFORM 4 DEPARTURES",
            "subject": "Station steps",
        }

    def _exiftool_or_skip(self):
        if not self.photo_search.EXIFTOOL_PATH.is_file():
            self.skipTest("bundled ExifTool is not present")
        try:
            return self.photo_search._exiftool_values(self.photo)
        except Exception as exc:
            self.skipTest(f"bundled ExifTool could not run: {exc}")

    def test_write_tags_embedded_writes_every_category(self):
        """Every category the button promises must reach the file itself.

        This is the regression guard: if any one of keywords, people,
        description or subject stops being embedded, the matching subTest
        fails and names the category that went missing.
        """
        self._exiftool_or_skip()
        expected = self._seed_every_category()

        result = self.json_response(self.post(
            "/api/write-tags",
            {"id": self.asset_id, "write_mode": "embedded"},
        ))
        self.assertTrue(result["ok"])
        self.assertTrue(result["wrote_embedded"])
        self.assertFalse(result["wrote_sidecar"])

        values = self.photo_search._exiftool_values(self.photo)
        category_fields = self.photo_search.SearchHandler.EMBEDDED_CATEGORY_FIELDS
        for category, needle in expected.items():
            with self.subTest(category=category):
                self.assertIn(
                    category, result["written"],
                    f"the write did not report {category} as written",
                )
                found = []
                for field in category_fields[category]:
                    found.extend(
                        self.photo_search.SearchHandler._metadata_values(values.get(field))
                    )
                self.assertTrue(
                    any(needle in value for value in found),
                    f"{category} never reached the photo — looked for {needle!r} in "
                    f"{', '.join(category_fields[category])}, found {found}",
                )

    def test_write_all_tags_keeps_what_other_software_put_in_the_file(self):
        """Tags LensLedger did not write -- IPTC-only keywords, and people it
        has not been told about yet -- survive "Write outstanding tags"."""
        self._exiftool_or_skip()
        self.photo_search._run_exiftool([
            "-overwrite_original", "-charset", "iptc=UTF8",
            "-IPTC:Keywords+=Harbour", "-XMP-microsoft:LastKeywordXMP+=Ferry",
            "-XMP-iptcExt:PersonInImage+=Otto Brandt", str(self.photo),
        ])
        from photo_index import scan_library
        scan_library(self.library, self.database, quiet=True)
        self._seed_every_category()

        result = self.json_response(self.post(
            "/api/write-tags",
            {"id": self.asset_id, "write_mode": "embedded"},
        ))
        self.assertTrue(result["ok"])

        values = self.photo_search._exiftool_values(self.photo)
        keywords = self.photo_search.SearchHandler._metadata_values(values.get("XMP-dc:Subject"))
        iptc = self.photo_search.SearchHandler._metadata_values(values.get("IPTC:Keywords"))
        people = self.photo_search.SearchHandler._metadata_values(values.get("XMP-iptcExt:PersonInImage"))
        for needle in ("Harbour", "Ferry", "sunset"):
            with self.subTest(keyword=needle):
                self.assertIn(needle, keywords)
                self.assertIn(needle, iptc)
        self.assertEqual(sorted(people), ["Marta Quill", "Otto Brandt"])
        self.assertEqual(len(keywords), len({k.casefold() for k in keywords}))

    def _add_person(self, name):
        result = self.json_response(self.post(
            "/api/person/add", {"id": self.asset_id, "name": name},
        ))
        self.assertTrue(result["ok"], result)
        # What the automatic writer's thread does a few seconds later.
        step = self.photo_search.SearchHandler.auto_write_step
        self.assertEqual(step(now=time.time() + 60), 0.05, "the photo was queued and written")

    def _list_field(self, values, field):
        return sorted(self.photo_search.SearchHandler._metadata_values(values.get(field)))

    def test_adding_people_keeps_one_copy_of_each_accented_name(self):
        """IPTC read back as Western European text was merged into the next
        write as a second, garbled name."""
        self._exiftool_or_skip()
        # "Ł" is stored as a byte that the Western European code page leaves
        # undefined, and a final "à" ends in a byte it reads as a space.
        names = ["Zoë Quill", "Łucja Brandt", "Marta Quill", "Otto Quillà"]
        for name in names:
            self._add_person(name)

        values = self.photo_search._exiftool_values(self.photo)
        for field in ("XMP-dc:Subject", "IPTC:Keywords",
                      "XMP-microsoft:LastKeywordXMP", "XMP-iptcExt:PersonInImage"):
            with self.subTest(field=field):
                self.assertEqual(self._list_field(values, field), sorted(names))
        stored = json.loads(self.photo_search._run_exiftool(
            ["-j", "-G1", "-charset", "iptc=UTF8", "-IPTC:Keywords", str(self.photo)]).stdout)[0]
        self.assertEqual(self._list_field(stored, "IPTC:Keywords"), sorted(names))
        con = sqlite3.connect(self.database)
        tags = {row[0] for row in con.execute(
            "SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id WHERE at.asset_id=?",
            (self.asset_id,))}
        con.close()
        self.assertEqual({tag for tag in tags if not tag.isascii()},
                         {"Zoë Quill", "Łucja Brandt", "Otto Quillà"})

    def test_adding_people_keeps_western_european_iptc_from_other_software(self):
        self._exiftool_or_skip()
        self.photo_search._run_exiftool([
            "-overwrite_original", "-charset", "iptc=Latin",
            "-IPTC:Keywords+=Café", "-IPTC:Keywords+=Zoë Quill",
            "-IPTC:Caption-Abstract=Fête at the harbour", str(self.photo),
        ])
        from metadata_reader import read_embedded_metadata
        self.assertEqual(read_embedded_metadata(self.photo)["description"], "Fête at the harbour")

        self._add_person("Zoë Quill")
        self._add_person("Marta Quill")

        values = self.photo_search._exiftool_values(self.photo)
        for field in ("XMP-dc:Subject", "IPTC:Keywords"):
            with self.subTest(field=field):
                self.assertEqual(self._list_field(values, field),
                                 ["Café", "Marta Quill", "Zoë Quill"])
        self.assertEqual(values.get("IPTC:Caption-Abstract"), "Fête at the harbour")
        self.assertIn("Fête at the harbour".encode("cp1252"), self.photo.read_bytes(),
                      "a caption that was not rewritten keeps its stored bytes")
        self.assertEqual(read_embedded_metadata(self.photo)["description"], "Fête at the harbour")

    def test_iptc_that_declares_utf8_is_read_as_declared(self):
        self._exiftool_or_skip()
        # A keyword that really does contain these two characters, in a file
        # that says it is UTF-8, is not decoded a second time.
        self.photo_search._run_exiftool([
            "-overwrite_original", "-charset", "iptc=UTF8", "-IPTC:CodedCharacterSet=UTF8",
            "-IPTC:Keywords+=Zoë Quill", "-IPTC:Keywords+=Ã«", str(self.photo),
        ])

        values = self.photo_search._exiftool_values(self.photo)

        self.assertEqual(self._list_field(values, "IPTC:Keywords"), ["Zoë Quill", "Ã«"])
        self.assertNotIn("IPTC:CodedCharacterSet", values)

    def _save_with_displaced_maker_note(self):
        """Rewrite the photo so its maker note sits later in the file than its
        own value offsets claim -- what an editor that moves the EXIF block
        without fixing the maker note leaves behind. ExifTool reports that as
        a "[minor]" error and, without -m, refuses every EXIF write."""
        import struct
        marker = b"NOTEHERE"

        def maker_note(claimed_start):
            data_offset = claimed_start + 2 + 12 + 4
            return (struct.pack("<H", 1) + struct.pack("<HHII", 0x0006, 2, 32, data_offset)
                    + struct.pack("<I", 0) + b"Examplecam Model 1\0".ljust(48, b"\0"))

        placeholder = marker + b"\0" * (len(maker_note(0)) - len(marker))
        exif = Image.Exif()
        exif[0x010F] = "Examplecam"
        exif[0x0110] = "Examplecam Model 1"
        exif.get_ifd(0x8769)[0x927C] = placeholder
        blob = exif.tobytes()
        tiff = blob[6:] if blob.startswith(b"Exif\0\0") else blob
        blob = blob.replace(placeholder, maker_note(8))
        self.assertGreater(tiff.index(marker), 40, "the maker note must sit well past its claimed start")
        Image.new("RGB", (32, 24), (24, 80, 140)).save(self.photo, quality=92, exif=blob)

    def test_write_all_tags_writes_a_photo_with_displaced_maker_note_offsets(self):
        self._exiftool_or_skip()
        self._save_with_displaced_maker_note()
        from photo_index import scan_library
        scan_library(self.library, self.database, quiet=True)
        expected = self._seed_every_category()
        maker_note_before = self.photo_search._run_exiftool(
            ["-a", "-G1", "-s", "-MakerNotes:all", str(self.photo)]).stdout
        pixels_before = Image.open(self.photo).tobytes()

        result = self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"},
        ))

        self.assertTrue(result["ok"], result)
        self.assertTrue(result["wrote_embedded"])
        values = self.photo_search._exiftool_values(self.photo)
        self.assertEqual(values.get("IFD0:ImageDescription"), expected["description"])
        self.assertIn(expected["keywords"], self.photo_search.SearchHandler._metadata_values(
            values.get("XMP-dc:Subject")))
        self.assertEqual(Image.open(self.photo).tobytes(), pixels_before)
        self.assertEqual(self.photo_search._run_exiftool(
            ["-a", "-G1", "-s", "-MakerNotes:all", str(self.photo)]).stdout, maker_note_before,
            "the maker note should be carried over unchanged")

    def _asset_id_for(self, path):
        from photo_index import scan_library
        scan_library(self.library, self.database, quiet=True)
        con = sqlite3.connect(self.database)
        self.asset_id = int(con.execute(
            "SELECT id FROM assets WHERE filename=?", (path.name,)).fetchone()[0])
        con.close()

    def test_write_all_tags_handles_names_outside_the_windows_code_page(self):
        """A file name carrying U+F03A (what some tools put in place of ":")
        reached ExifTool as a "?" wildcard and failed with "No matching
        files"; keywords outside the code page were written as "?"."""
        self._exiftool_or_skip()
        renamed = self.library / "2026-08-09 clock 1234 PM (estimated).jpg"
        self.photo.rename(renamed)
        self.photo = renamed
        self._asset_id_for(renamed)
        con = sqlite3.connect(self.database)
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('Zoë ā 日本')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) VALUES (?, ?, 'asset_rule', 1)",
            (self.asset_id, tag_id),
        )
        con.execute(
            "INSERT INTO asset_annotations(relative_path, subject, tags) VALUES (?, ?, '')",
            (renamed.name, "Line one\nC:\\path $x @y"),
        )
        con.commit()
        con.close()

        job = self._run_write_all_tags("embedded")

        self.assertEqual(job["failed"], [])
        values = self.photo_search._exiftool_values(self.photo)
        self.assertIn("Zoë ā 日本", self.photo_search.SearchHandler._metadata_values(
            values.get("XMP-dc:Subject")))
        self.assertEqual(values.get("XMP-dc:Title"), "Line one\nC:\\path $x @y")

    def _write_all_through(self, photo):
        from metadata_reader import pixel_hash
        self.photo.unlink()
        self.photo = photo
        self._asset_id_for(photo)
        expected = self._seed_every_category()
        before = pixel_hash(photo)

        job = self._run_write_all_tags("embedded")

        self.assertEqual((job["failed"], job["fell_back"]), ([], []))
        values = self.photo_search._exiftool_values(photo)
        self.assertEqual(values.get("XMP-dc:Description"), expected["description"])
        self.assertIn(expected["keywords"], self.photo_search.SearchHandler._metadata_values(
            values.get("XMP-dc:Subject")))
        self.assertEqual(pixel_hash(photo), before)
        self.assertEqual([p.name for p in self.library.iterdir()], [photo.name],
                         "no working copy is left beside the photo")

    def test_write_all_tags_writes_a_png_saved_with_a_jpg_extension(self):
        """ExifTool refuses a file whose contents do not match its extension."""
        self._exiftool_or_skip()
        misnamed = self.library / "2026-08-15 screenshot.jpg"
        Image.new("RGB", (32, 24), (24, 80, 140)).save(misnamed, format="PNG")
        self._write_all_through(misnamed)
        with Image.open(misnamed) as image:
            self.assertEqual(image.format, "PNG", "the file is still the same PNG")

    def test_write_all_tags_writes_a_photo_whose_name_leaves_no_room_for_a_temporary_file(self):
        """A name within 13 characters of the 255 limit cannot take ExifTool's
        "_exiftool_tmp" suffix, so ExifTool cannot create its temporary file."""
        self._exiftool_or_skip()
        long_name = self.library / ("2026-08-16 " + "n" * 235 + ".jpg")
        try:
            Image.new("RGB", (32, 24), (24, 80, 140)).save(long_name, quality=92)
        except OSError as exc:
            self.skipTest(f"this system cannot create a {len(str(long_name))}-character path: {exc}")
        self.assertEqual(len(long_name.name), 250)
        self._write_all_through(long_name)

    def test_write_all_tags_writes_a_photo_whose_exif_block_has_a_broken_offset(self):
        """An IFD0 image pointer past the end of the file stops ExifTool
        rebuilding EXIF; everything else is still written."""
        import struct
        self._exiftool_or_skip()
        entries = [(0x010F, 2, 4, 0x00414141), (0x0201, 4, 1, 900000), (0x0202, 4, 1, 4000)]
        tiff = b"II*\0" + struct.pack("<IH", 8, len(entries))
        tiff += b"".join(struct.pack("<HHII", *entry) for entry in entries) + struct.pack("<I", 0)
        Image.new("RGB", (32, 24), (24, 80, 140)).save(self.photo, quality=92, exif=b"Exif\0\0" + tiff)
        self._asset_id_for(self.photo)
        expected = self._seed_every_category()
        pixels_before = Image.open(self.photo).tobytes()

        job = self._run_write_all_tags("embedded")

        self.assertEqual(job["failed"], [])
        values = self.photo_search._exiftool_values(self.photo)
        self.assertEqual(values.get("XMP-dc:Description"), expected["description"])
        self.assertIn(expected["keywords"], self.photo_search.SearchHandler._metadata_values(
            values.get("IPTC:Keywords")))
        self.assertEqual(Image.open(self.photo).tobytes(), pixels_before)

    def _remove_end_marker(self):
        """Image data that never reaches an end marker, followed by a maker
        trailer: ExifTool cannot rewrite the file."""
        import struct
        data = self.photo.read_bytes()
        self.assertTrue(data.endswith(b"\xff\xd9"))
        trailer = b"SEFH" + struct.pack("<III", 101, 0, 0)
        self.photo.write_bytes(data[:-2] + trailer + struct.pack("<I", len(trailer)) + b"SEFT")
        self._asset_id_for(self.photo)

    def test_write_all_tags_falls_back_to_a_sidecar_for_a_jpeg_with_no_end_marker(self):
        self._exiftool_or_skip()
        self._remove_end_marker()
        self._seed_every_category()
        before = self.photo.read_bytes()

        job = self._run_write_all_tags("embedded")

        self.assertEqual(job["failed"], [])
        self.assertEqual([item["path"] for item in job["fell_back"]], [self.photo.name])
        self.assertIn("sidecar", job["fell_back"][0]["error"])
        self.assertEqual(self.photo.read_bytes(), before)
        self.assertIn("sunset", self.photo.with_suffix(".xmp").read_text(encoding="utf-8"))
        for rescan in (False, True):
            if rescan:
                self._asset_id_for(self.photo)
            again = self._check_write_tags("embedded")
            self.assertEqual((again["state"], again["needs_writing"]), ("complete", 0),
                             "the sidecar holds these tags, so there is nothing to write")

    def test_a_damaged_jpeg_is_written_again_when_there_is_something_new_to_do(self):
        self._exiftool_or_skip()
        self._remove_end_marker()
        self._seed_every_category()
        sidecar = self.photo.with_suffix(".xmp")
        self._run_write_all_tags("embedded")

        con = sqlite3.connect(self.database)
        con.execute("UPDATE asset_annotations SET subject='Another subject'")
        con.commit()
        con.close()
        changed_tags = self._run_write_all_tags("embedded")
        self.assertEqual(len(changed_tags["fell_back"]), 1)
        self.assertIn("Another subject", sidecar.read_text(encoding="utf-8"))

        sidecar.unlink()
        self.assertEqual(len(self._run_write_all_tags("embedded")["fell_back"]), 1)
        self.assertTrue(sidecar.is_file())

        Image.new("RGB", (32, 24), (24, 80, 140)).save(self.photo, quality=92)
        repaired = self._run_write_all_tags("embedded")
        self.assertEqual((repaired["fell_back"], repaired["written"]), ([], 1))

    def test_a_saved_description_waits_for_a_damaged_jpeg_without_rewriting_its_sidecar(self):
        self._exiftool_or_skip()
        self._remove_end_marker()
        self._seed_every_category()
        con = sqlite3.connect(self.database)
        con.execute("DELETE FROM text_data")
        con.execute("INSERT INTO text_data(asset_id,caption,caption_state) VALUES (?,?,1)",
                    (self.asset_id, "A typed description"))
        con.commit()
        con.close()

        self._run_write_all_tags("embedded")

        self.assertEqual(self._check_write_tags("embedded")["needs_writing"], 0)
        Image.new("RGB", (32, 24), (24, 80, 140)).save(self.photo, quality=92)
        self._run_write_all_tags("embedded")
        self.assertEqual(self.photo_search._exiftool_values(self.photo).get("XMP-dc:Description"),
                         "A typed description")

    def test_write_all_tags_embeds_in_png_webp_and_tiff(self):
        self._exiftool_or_skip()
        from metadata_reader import pixel_hash
        original = self.photo
        for suffix, options in ((".png", {}), (".webp", {"lossless": True}), (".tif", {}),
                                (".tiff", {"compression": "tiff_lzw"})):
            with self.subTest(format=suffix):
                for leftover in self.library.iterdir():
                    leftover.unlink()
                self.photo = original.with_suffix(suffix)
                Image.new("RGB", (32, 24), (24, 80, 140)).save(self.photo, **options)
                self._asset_id_for(self.photo)
                con = sqlite3.connect(self.database)
                con.execute("DELETE FROM asset_annotations")
                con.execute("DELETE FROM asset_people")
                con.execute("DELETE FROM people")
                con.execute("DELETE FROM asset_tags")
                con.execute("DELETE FROM tags")
                con.commit()
                con.close()
                expected = self._seed_every_category()
                before = pixel_hash(self.photo)

                job = self._run_write_all_tags("embedded")

                self.assertEqual((job["failed"], job["fell_back"], job["incomplete"]), ([], [], []))
                self.assertFalse(self.photo.with_suffix(".xmp").exists())
                values = self.photo_search._exiftool_values(self.photo)
                self.assertIn(expected["keywords"], self.photo_search.SearchHandler._metadata_values(
                    values.get("XMP-dc:Subject")))
                self.assertEqual(self.photo_search.SearchHandler._metadata_values(
                    values.get("XMP-iptcExt:PersonInImage")), [expected["people"]])
                self.assertEqual(values.get("XMP-dc:Description"), expected["description"])
                self.assertEqual(values.get("XMP-dc:Title"), expected["subject"])
                self.assertEqual(pixel_hash(self.photo), before)

    def test_write_all_tags_keeps_keywords_another_program_put_in_a_png(self):
        """A PNG scanned before LensLedger read tags from PNGs has its own
        keywords unknown to the library; the write must read them first
        rather than replace them."""
        self._exiftool_or_skip()
        self.photo.unlink()
        self.photo = self.library / "2026-08-11 chart.png"
        Image.new("RGB", (32, 24), (24, 80, 140)).save(self.photo)
        self.photo_search._run_exiftool([
            *self.photo_search.EXIFTOOL_WRITE_OPTIONS, "-XMP-dc:Subject=Lighthouse", str(self.photo)])
        self._asset_id_for(self.photo)
        con = sqlite3.connect(self.database)
        con.execute("DELETE FROM asset_tags WHERE source='embedded_xmp'")
        con.execute("UPDATE assets SET tags_scanned=2")
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('sunset')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) VALUES (?, ?, 'asset_rule', 1)",
            (self.asset_id, tag_id),
        )
        con.commit()
        con.close()

        self._run_write_all_tags("embedded")

        keywords = self.photo_search.SearchHandler._metadata_values(
            self.photo_search._exiftool_values(self.photo).get("XMP-dc:Subject"))
        self.assertEqual(sorted(keywords), ["Lighthouse", "sunset"])

    def _save_publish(self, **values):
        from settings_config import load_settings, save_settings
        settings = load_settings()
        settings["publish"] = {**settings.get("publish", {}), **values}
        save_settings(settings)

    def _run_write_all_tags_from_settings(self):
        return self._run_write_all_tags(None)

    def _tag_every_photo(self):
        con = sqlite3.connect(self.database)
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('sunset')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) "
            "SELECT id, ?, 'asset_rule', 1 FROM assets", (tag_id,))
        con.commit()
        con.close()

    def test_sidecars_default_to_off_for_embeddable_types_and_on_for_the_rest(self):
        plan = self.photo_search.write_plan
        for suffix in (".jpg", ".JPEG", ".heic", ".png", ".webp", ".tif", ".tiff"):
            with self.subTest(suffix=suffix):
                self.assertEqual(plan(suffix), (True, False))
        for suffix in (".gif", ".bmp"):
            with self.subTest(suffix=suffix):
                self.assertEqual(plan(suffix), (False, True))

    def test_the_older_write_mode_setting_is_read_as_the_choice_it_stood_for(self):
        settings = self.photo_search.publish_write_settings
        self._save_publish(write_mode="both")
        self.assertEqual(settings()["embed"], True)
        self.assertTrue(all(settings()["sidecar_types"].values()))
        self._save_publish(write_mode="sidecar")
        self.assertEqual(settings()["embed"], False)
        self.assertTrue(all(settings()["sidecar_types"].values()))
        self._save_publish(sidecar_types={"png": True, "gif": False}, embed=True)
        chosen = settings()["sidecar_types"]
        self.assertEqual((chosen["png"], chosen["gif"], chosen["jpeg"], chosen["bmp"]),
                         (True, False, False, True), "unsaved types keep their defaults")

    def test_write_all_tags_moves_lensledger_sidecars_aside_for_types_set_to_off(self):
        self._exiftool_or_skip()
        from xmp_sidecar import build_xmp
        png = self.library / "2026-08-12 map.png"
        Image.new("RGB", (32, 24), (24, 80, 140)).save(png)
        gif = self.library / "2026-08-12 anim.gif"
        Image.new("RGB", (16, 16), (200, 40, 40)).save(gif)
        shared = self.library / "2026-08-13 pair.png"
        Image.new("RGB", (32, 24), (24, 80, 140)).save(shared)
        (self.library / "2026-08-13 pair.cr2").write_bytes(b"raw placeholder")
        foreign = self.library / "2026-08-14 other.png"
        Image.new("RGB", (32, 24), (24, 80, 140)).save(foreign)
        ours = build_xmp(keywords=["old"])
        png.with_suffix(".xmp").write_text(ours, encoding="utf-8")
        shared.with_suffix(".xmp").write_text(ours, encoding="utf-8")
        lightroom = ('<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
                     '<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Adobe XMP Core 7.0">\n</x:xmpmeta>')
        foreign.with_suffix(".xmp").write_text(lightroom, encoding="utf-8")
        from photo_index import scan_library
        scan_library(self.library, self.database, quiet=True)
        self._tag_every_photo()

        job = self._run_write_all_tags_from_settings()

        self.assertEqual((job["failed"], job["fell_back"], job["skipped"]), ([], [], []))
        self.assertEqual(job["sidecars_removed"], 1)
        self.assertFalse(png.with_suffix(".xmp").exists(), "LensLedger's own sidecar is moved aside")
        moved = list(self.photo_search.metadata_backup_root().rglob("*.before-sidecar-removal-*.xmp"))
        self.assertEqual([path.read_text(encoding="utf-8") for path in moved], [ours])
        self.assertEqual(shared.with_suffix(".xmp").read_text(encoding="utf-8"), ours,
                         "a sidecar the .cr2 of the same name also answers to stays")
        self.assertEqual(foreign.with_suffix(".xmp").read_text(encoding="utf-8"), lightroom,
                         "another program's sidecar is never touched")
        self.assertIn("sunset", gif.with_suffix(".xmp").read_text(encoding="utf-8"))
        self.assertIn("sunset", self.photo_search.SearchHandler._metadata_values(
            self.photo_search._exiftool_values(png).get("XMP-dc:Subject")))

    def test_turning_sidecars_off_after_both_moves_them_without_rewriting_the_photos(self):
        """A library written under "Both" and then switched to the defaults
        must not be re-embedded -- that is a safety copy of every photo --
        when the tags inside the photos are already current."""
        self._exiftool_or_skip()
        self._seed_every_category()
        self._save_publish(write_mode="both")
        self._run_write_all_tags_from_settings()
        settled = self._run_write_all_tags_from_settings()
        self.assertEqual(settled["written"] + settled["up_to_date"], 1)
        self.assertEqual(self._run_write_all_tags_from_settings()["up_to_date"], 1,
                         "a library that has been written before is up to date")
        self.assertTrue(self.photo.with_suffix(".xmp").exists())
        photo_bytes = self.photo.read_bytes()
        copies = lambda: list(self.photo_search.metadata_backup_root().rglob("*.before-write-tags-*"))
        copies_before = copies()

        self._save_publish(embed=True, sidecar_types={})
        second = self._run_write_all_tags_from_settings()

        self.assertEqual((second["written"], second["up_to_date"], second["sidecars_removed"]), (0, 1, 1))
        self.assertFalse(self.photo.with_suffix(".xmp").exists())
        self.assertEqual(self.photo.read_bytes(), photo_bytes, "the photo is not rewritten")
        self.assertEqual(copies(), copies_before, "no new safety copy is taken")
        third = self._run_write_all_tags_from_settings()
        self.assertEqual((third["written"], third["up_to_date"], third["sidecars_removed"]), (0, 1, 0))

    def test_a_type_with_sidecars_off_and_no_embedding_is_skipped_and_said_so(self):
        gif = self.library / "2026-08-12 anim.gif"
        Image.new("RGB", (16, 16), (200, 40, 40)).save(gif)
        from photo_index import scan_library
        scan_library(self.library, self.database, quiet=True)
        self._tag_every_photo()
        self._save_publish(embed=False, sidecar_types={"gif": False, "jpeg": True})

        job = self._run_write_all_tags_from_settings()

        self.assertEqual([item["path"] for item in job["skipped"]], [gif.name])
        self.assertFalse(gif.with_suffix(".xmp").exists())
        self.assertTrue(self.photo.with_suffix(".xmp").exists())
        con = sqlite3.connect(self.database)
        gif_id = int(con.execute("SELECT id FROM assets WHERE filename=?", (gif.name,)).fetchone()[0])
        con.close()
        import urllib.error
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/write-tags", {"id": gif_id})
        self.assertIn("Nothing is set to be written", json.loads(caught.exception.read())["error"])

    def test_writing_tags_refreshes_the_fingerprint_a_rename_is_recognised_by(self):
        self._exiftool_or_skip()
        self._seed_every_category()
        from photo_index import content_hash
        before = content_hash(self.photo)

        self.json_response(self.post("/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"}))

        con = sqlite3.connect(self.database)
        stored = con.execute("SELECT content_hash FROM assets WHERE id=?", (self.asset_id,)).fetchone()[0]
        con.close()
        self.assertNotEqual(content_hash(self.photo), before, "the write changed the start of the file")
        self.assertEqual(stored, content_hash(self.photo))

    def test_write_tags_embedded_keeps_a_restorable_backup(self):
        self._exiftool_or_skip()
        self._seed_every_category()
        before = self.photo.read_bytes()

        self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"},
        ))

        backups = list(self.photo_search.metadata_backup_root().rglob("*.before-write-tags-*.jpg"))
        self.assertEqual(len(backups), 1, "exactly one safety copy should exist")
        self.assertEqual(backups[0].read_bytes(), before,
                         "the safety copy must match the file as it was before the write")

        con = sqlite3.connect(self.database)
        recorded = con.execute(
            "SELECT backup_path, operation FROM metadata_publications WHERE asset_id=?",
            (self.asset_id,),
        ).fetchone()
        con.close()
        self.assertIsNotNone(recorded, "the write must be recorded so it can be undone")
        self.assertEqual(recorded[1], "write_tags")
        self.assertTrue(Path(recorded[0]).is_file())

    def test_write_tags_embedded_leaves_the_picture_untouched(self):
        self._exiftool_or_skip()
        self._seed_every_category()
        from metadata_reader import pixel_hash

        before = pixel_hash(self.photo)
        self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"},
        ))
        self.assertEqual(pixel_hash(self.photo), before)

    def test_write_tags_batch_reports_files_it_could_not_embed(self):
        """A file that cannot carry embedded tags is reported, not silently dropped."""
        self._exiftool_or_skip()
        self._seed_every_category()

        from photo_index import scan_library
        unsupported = self.library / "note.txt"
        unsupported.write_text("not a photo", encoding="utf-8")
        png = self.library / "2026-08-10 diagram.gif"
        Image.new("RGB", (16, 16), (200, 40, 40)).save(png)
        scan_library(self.library, self.database)

        con = sqlite3.connect(self.database)
        png_id = int(con.execute(
            "SELECT id FROM assets WHERE filename=?", (png.name,)
        ).fetchone()[0])
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('diagram')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) VALUES (?, ?, 'semantic_auto', 0.6)",
            (png_id, tag_id),
        )
        con.commit()
        con.close()

        job = self._run_write_all_tags("embedded")

        fell_back_paths = [item["path"] for item in job["fell_back"]]
        self.assertIn(png.name, fell_back_paths,
                      "a GIF cannot carry embedded tags, so the run must say so by name")
        for item in job["fell_back"]:
            self.assertTrue(item.get("error"), "every reported file needs a reason")

    def test_write_all_tags_handles_more_photos_than_sqlite_variables(self):
        """A library-wide run must not bind one SQL variable per photo."""
        import urllib.error
        con = sqlite3.connect(self.database)
        columns = [row[1] for row in con.execute("PRAGMA table_info(assets)") if row[1] != "id"]
        for n in range(1, 1201):
            con.execute(
                f"INSERT INTO assets({','.join(columns)}) SELECT "
                + ",".join(f"'copy-{n}-' || {name}" if name in ("path", "relative_path") else name for name in columns)
                + " FROM assets WHERE id=?",
                (self.asset_id,),
            )
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('sunset')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) "
            "SELECT id, ?, 'semantic_auto', 0.5 FROM assets",
            (tag_id,),
        )
        con.commit()
        con.close()

        real_connect = self.photo_search.connect

        def limited_connect(*args, **kwargs):
            connection = real_connect(*args, **kwargs)
            connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999)
            return connection

        estimated = []

        def estimate(paths):
            estimated.append(len(paths))
            return 1

        with patch.object(self.photo_search, "connect", limited_connect), \
             patch.object(self.photo_search.metadata_backups, "largest_file_bytes", estimate), \
             patch.object(self.photo_search.metadata_backups, "space_check",
                          return_value={"ok": False, "free_bytes": 0, "shortfall_bytes": 1}):
            checked = self._check_write_tags("embedded")
            self.assertEqual((checked["state"], checked["space_ok"]), ("ready", False))
            self.assertIn("Not enough disk space", checked["message"])
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.post("/api/write-tags/batch", {"scope": "all", "write_mode": "embedded"})
            message = json.loads(caught.exception.read())["error"]
        self.assertIn("Not enough disk space", message)
        self.assertEqual(estimated, [1201])

    def _wait_for_tag_job(self):
        import time
        deadline = time.monotonic() + 60
        job = {}
        while time.monotonic() < deadline:
            job = dict(self.photo_search.SearchHandler.write_tags_job)
            if job.get("state") != "running":
                break
            time.sleep(0.05)
        return job

    def _tag_request(self, write_mode):
        return {"scope": "all", **({"write_mode": write_mode} if write_mode else {})}

    def _check_write_tags(self, write_mode):
        self.json_response(self.post("/api/write-tags/check", self._tag_request(write_mode)))
        return self._wait_for_tag_job()

    def _run_write_all_tags(self, write_mode):
        """Check, then confirm the run when the check found anything to write."""
        job = self._check_write_tags(write_mode)
        if job.get("state") == "ready":
            self.json_response(self.post("/api/write-tags/batch", self._tag_request(write_mode)))
            job = self._wait_for_tag_job()
        self.assertEqual(job.get("state"), "complete", f"batch did not finish: {job}")
        return job

    def _batch_refusal(self, write_mode):
        import urllib.error
        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.post("/api/write-tags/batch", self._tag_request(write_mode))
        self.assertEqual(refused.exception.code, 400)
        return json.loads(refused.exception.read())["error"]

    def test_checking_which_photos_need_writing_changes_no_file(self):
        self._seed_every_category()
        before = self.photo.read_bytes()

        job = self._check_write_tags("embedded")

        self.assertEqual((job["state"], job["total"], job["needs_writing"], job["up_to_date"]),
                         ("ready", 1, 1, 0))
        self.assertTrue(job["required_human"])
        self.assertEqual(self.photo.read_bytes(), before)
        self.assertEqual(self._tag_count(), 0)
        self.assertEqual(list(self.photo_search.metadata_backup_root().rglob("*.before-write-tags-*")), [])
        self.assertEqual(self.photo_search.SearchHandler.write_tags_job["state"], "ready")

    def test_only_the_photos_the_check_found_are_written(self):
        self._seed_every_category()
        self._add_tagged_photo()
        self._run_write_all_tags("sidecar")
        second = self.library / "2026-08-12 third.jpg"
        con = sqlite3.connect(self.database)
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('harbour')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) "
            "SELECT id, ?, 'semantic_auto', 0.5 FROM assets WHERE filename=?", (tag_id, second.name))
        con.commit()
        con.close()

        checked = self._check_write_tags("sidecar")
        self.assertEqual((checked["total"], checked["needs_writing"], checked["up_to_date"]), (2, 1, 1))

        job = self._run_write_all_tags("sidecar")
        self.assertEqual((job["total"], job["written"], job["up_to_date"]), (1, 1, 1))

    def test_the_space_estimate_counts_photos_that_have_been_written_before(self):
        self._exiftool_or_skip()
        self._seed_every_category()
        self._run_write_all_tags("embedded")
        con = sqlite3.connect(self.database)
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('harbour')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) VALUES (?, ?, 'semantic_auto', 0.5)",
            (self.asset_id, tag_id))
        con.commit()
        con.close()
        estimated = []

        def estimate(paths):
            estimated.extend(Path(item).name for item in paths)
            return 1

        with patch.object(self.photo_search.metadata_backups, "largest_file_bytes", estimate):
            self._check_write_tags("embedded")

        self.assertEqual(estimated, [self.photo.name])

    def test_writing_without_a_check_is_refused(self):
        self._seed_every_category()

        self.assertIn("check the photos again", self._batch_refusal("sidecar"))
        self.assertEqual(self._tag_count(), 0)

    def test_declining_the_run_discards_the_check_and_writes_nothing(self):
        self._seed_every_category()
        self._check_write_tags("sidecar")

        self.json_response(self.post("/api/write-tags/cancel", {}))

        self.assertEqual(self.photo_search.SearchHandler.write_tags_job["state"], "idle")
        self.assertIn("check the photos again", self._batch_refusal("sidecar"))
        self.assertEqual(self._tag_count(), 0)

    def test_a_check_made_for_other_settings_cannot_be_used(self):
        self._seed_every_category()
        self._check_write_tags(None)
        self._save_publish(embed=False, sidecar_types={"jpeg": True})

        self.assertIn("check the photos again", self._batch_refusal(None))
        self.assertEqual(self._tag_count(), 0)

    def test_stopping_a_check_leaves_nothing_to_confirm(self):
        self._seed_every_category()
        handler = self.photo_search.SearchHandler
        real_plan = handler._plan_tag_write

        def stop_during_the_first(handler_self, *args):
            handler.write_tags_cancel.set()
            return real_plan(handler_self, *args)

        self._add_tagged_photo()
        with patch.object(handler, "_plan_tag_write", stop_during_the_first):
            job = self._check_write_tags("sidecar")

        self.assertEqual(job["state"], "cancelled")
        self.assertIn("Nothing was written", job["message"])
        self.assertIn("check the photos again", self._batch_refusal("sidecar"))

    def _add_tagged_photo(self):
        from photo_index import scan_library
        Image.new("RGB", (20, 20), (90, 30, 30)).save(self.library / "2026-08-12 third.jpg")
        scan_library(self.library, self.database, quiet=True)
        con = sqlite3.connect(self.database)
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('pier')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) "
            "SELECT id, ?, 'semantic_auto', 0.5 FROM assets WHERE filename='2026-08-12 third.jpg'",
            (tag_id,))
        con.commit()
        con.close()

    TEXT_FIELDS = ("XMP-dc:Description", "IPTC:Caption-Abstract", "XMP-dc:Title",
                   "IPTC:ObjectName", "XMP-photoshop:Headline")

    def _caption_and_title_in_the_file(self):
        self._exiftool_or_skip()
        self.photo_search._run_exiftool([
            "-overwrite_original", "-charset", "iptc=UTF8",
            "-EXIF:ImageDescription=Camera caption", "-XMP-dc:Description=Camera caption",
            "-IPTC:Caption-Abstract=Camera caption", "-XMP-dc:Title=Camera title",
            "-IPTC:ObjectName=Camera title", "-XMP-photoshop:Headline=Camera title",
            str(self.photo)])
        from photo_index import scan_library
        scan_library(self.library, self.database, quiet=True)

    def _file_text(self):
        values = self.photo_search._exiftool_values(self.photo)
        return {field: values.get(field) for field in ("IFD0:ImageDescription", *self.TEXT_FIELDS)}

    def _sql(self, statement, *values):
        con = sqlite3.connect(self.database)
        rows = con.execute(statement, values).fetchall()
        con.commit()
        con.close()
        return rows

    def _add_tag(self, name="harbour", source="semantic_auto"):
        con = sqlite3.connect(self.database)
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES (?)", (name,)).lastrowid)
        con.execute("INSERT INTO asset_tags(asset_id,tag_id,source,confidence) VALUES (?,?,?,0.5)",
                    (self.asset_id, tag_id, source))
        con.commit()
        con.close()

    def _set_text(self, ocr_text):
        self._sql("INSERT INTO text_data(asset_id,ocr_text,ocr_scanned) VALUES (?,?,1) "
                  "ON CONFLICT(asset_id) DO UPDATE SET ocr_text=excluded.ocr_text",
                  self.asset_id, ocr_text)

    def _set_subject(self, subject):
        self._sql("INSERT INTO asset_annotations(relative_path,subject,tags) VALUES (?,?,'') "
                  "ON CONFLICT(relative_path) DO UPDATE SET subject=excluded.subject",
                  self.photo.name, subject)
        # Saving a subject records it as a tag too.
        from photo_index import set_source_tags
        con = sqlite3.connect(self.database)
        set_source_tags(con, self.asset_id, "subject", [subject] if subject else [])
        con.commit()
        con.close()

    def _copies(self):
        return list(self.photo_search.metadata_backup_root().rglob("*.before-write-tags-*"))

    def test_a_caption_and_title_already_in_the_photo_are_not_erased(self):
        self._caption_and_title_in_the_file()
        self._add_tag()
        before = self._file_text()

        job = self._run_write_all_tags("embedded")

        self.assertEqual((job["written"], job["incomplete"]), (1, []))
        self.assertEqual(self._file_text(), before)

    def test_text_found_in_a_picture_does_not_replace_a_caption_it_already_has(self):
        self._caption_and_title_in_the_file()
        self._add_tag()
        self._set_text("EXIT ONLY")

        self._run_write_all_tags("embedded")

        self.assertEqual(self._file_text()["XMP-dc:Description"], "Camera caption")

    def test_a_subject_typed_here_replaces_the_title(self):
        self._caption_and_title_in_the_file()
        self._set_subject("Station steps")

        self._run_write_all_tags("embedded")

        found = self._file_text()
        self.assertEqual(found["XMP-dc:Title"], "Station steps")
        self.assertEqual(found["XMP-dc:Description"], "Camera caption")

    def test_text_lensledger_wrote_is_updated_and_cleared_when_it_changes_here(self):
        """Long and multi-line values are still recognised as LensLedger's own."""
        self._exiftool_or_skip()
        subject = "A very long subject about the harbour wall at dusk " * 2
        self._set_subject(subject.strip())
        self._set_text("PLATFORM 4\nDEPARTURES — Zürich")
        self._add_tag()
        self._run_write_all_tags("embedded")
        self.assertIn("PLATFORM 4", self._file_text()["XMP-dc:Description"])

        self._set_text("PLATFORM 5")
        self._set_subject("")
        self._run_write_all_tags("embedded")
        found = self._file_text()
        self.assertEqual(found["XMP-dc:Description"], "PLATFORM 5")
        self.assertEqual([found["XMP-dc:Title"], found["IPTC:ObjectName"]], [None, None])

        self._set_text("")
        self._run_write_all_tags("embedded")
        self.assertIsNone(self._file_text()["XMP-dc:Description"])

    def test_writing_removes_each_safety_copy_once_the_photo_checks_out(self):
        self._exiftool_or_skip()
        self._seed_every_category()

        job = self._run_write_all_tags("embedded")

        self.assertEqual((job["written"], job["failed"], job["incomplete"]), (1, [], []))
        self.assertEqual(self._copies(), [])
        self.assertEqual(list(self.photo_search.metadata_backup_root().rglob("*")), [],
                         "the folders made for the copy go with it")
        detail = self.json_response(self._get(f"/api/asset?id={self.asset_id}"))
        self.assertFalse(detail["can_restore_publish"])
        self.assertEqual(self._sql("SELECT COUNT(*) FROM metadata_publications "
                                   "WHERE completed_at IS NOT NULL"), [(1,)],
                         "the record of the previous values stays")

    def test_safety_copies_are_kept_when_settings_say_so(self):
        self._exiftool_or_skip()
        self._seed_every_category()
        self._keep_copies()

        self._run_write_all_tags("embedded")

        self.assertEqual(len(self._copies()), 1)

    def test_a_safety_copy_is_kept_when_the_tags_cannot_be_confirmed(self):
        self._exiftool_or_skip()
        self._seed_every_category()
        unconfirmed = {"read_back": True, "written": [],
                       "not_written": [{"category": "keywords", "reason": "not carried"}]}
        with patch.object(self.photo_search.SearchHandler, "_verify_embedded_categories",
                          return_value=unconfirmed):
            self._run_write_all_tags("embedded")

        self.assertEqual(len(self._copies()), 1)

    def test_a_check_made_before_the_copy_setting_changed_cannot_be_used(self):
        self._seed_every_category()
        self._check_write_tags("sidecar")
        self._keep_copies()

        self.assertIn("check the photos again", self._batch_refusal("sidecar"))

    def test_the_check_opens_no_photo(self):
        self._seed_every_category()
        self._run_write_all_tags("sidecar")
        self._add_tag()
        self._add_tagged_photo()
        opened = []
        with patch.object(self.photo_search, "extract_embedded_rating",
                          side_effect=opened.append), \
             patch.object(self.photo_search, "refresh_embedded_tags",
                          side_effect=lambda *args: opened.append(args)):
            job = self._check_write_tags("sidecar")

        self.assertEqual((job["needs_writing"], job["up_to_date"]), (2, 0))
        self.assertEqual(opened, [])

    def test_newly_named_photos_are_written_first_and_stop_waiting(self):
        self._add_tagged_photo()
        self._seed_every_category()
        named_last = self._sql("SELECT id FROM assets ORDER BY id")
        self.assertEqual(len(named_last), 2)
        self._sql("UPDATE asset_people SET published_at=NULL")

        checked = self._check_write_tags("sidecar")

        self.assertEqual(checked["new_names"], 1)
        self.assertEqual(self.photo_search.SearchHandler.write_tags_plan["ids"][0], self.asset_id)
        self.json_response(self.post("/api/write-tags/batch",
                                     {"scope": "all", "write_mode": "sidecar"}))
        self._wait_for_tag_job()
        self.assertEqual(self._sql("SELECT COUNT(*) FROM asset_people WHERE published_at IS NULL"),
                         [(0,)])

    def test_a_name_already_in_an_up_to_date_photo_stops_waiting(self):
        self._seed_every_category()
        self._run_write_all_tags("sidecar")
        self._sql("UPDATE asset_people SET published_at=NULL")

        job = self._check_write_tags("sidecar")

        self.assertEqual(job["up_to_date"], 1)
        self.assertEqual(self._sql("SELECT COUNT(*) FROM asset_people WHERE published_at IS NULL"),
                         [(0,)])

    def test_a_photo_with_only_a_typed_tag_is_written(self):
        self._sql("DELETE FROM asset_tags WHERE asset_id=?", self.asset_id)
        self._add_tag("typed by hand", "asset_rule")

        self.assertEqual(self._run_write_all_tags("sidecar")["written"], 1)

    def _get(self, path):
        import urllib.request
        return urllib.request.urlopen(self.base_url + path, timeout=30)

    def _keep_copies(self):
        from settings_config import save_settings
        save_settings({"publish": {"keep_write_copies": True}})

    def test_write_all_tags_skips_photos_already_written_and_rewrites_changed_ones(self):
        """A second run carries on where the first stopped instead of starting over."""
        self._seed_every_category()

        first = self._run_write_all_tags("sidecar")
        self.assertEqual((first["written"], first["up_to_date"]), (1, 0))

        second = self._run_write_all_tags("sidecar")
        self.assertEqual((second["written"], second["up_to_date"]), (0, 1),
                         "unchanged tags on an unchanged file must not be written again")
        self.assertIn("already had these tags", second["message"])

        con = sqlite3.connect(self.database)
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('harbour')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) VALUES (?, ?, 'semantic_auto', 0.5)",
            (self.asset_id, tag_id),
        )
        con.commit()
        con.close()
        third = self._run_write_all_tags("sidecar")
        self.assertEqual((third["written"], third["up_to_date"]), (1, 0),
                         "a photo whose tags changed must be written again")

        switched = self._run_write_all_tags("both")
        self.assertEqual(switched["up_to_date"], 0,
                         "a different write mode is a different write")

    def _rate(self, rating):
        con = sqlite3.connect(self.database)
        relative = con.execute("SELECT relative_path FROM assets WHERE id=?", (self.asset_id,)).fetchone()[0]
        con.execute("DELETE FROM asset_ratings WHERE relative_path=?", (relative,))
        if rating:
            con.execute("INSERT INTO asset_ratings(relative_path,rating,updated_at) VALUES (?,?,?)",
                        (relative, rating, "2026-01-01T00:00:00Z"))
        con.commit()
        con.close()

    def _file_rating(self):
        values = self.photo_search._exiftool_values(self.photo)
        return values.get("XMP-xmp:Rating")

    def test_write_all_tags_writes_the_star_rating_and_replaces_a_different_one(self):
        self._exiftool_or_skip()
        self.photo_search._run_exiftool(["-overwrite_original", "-XMP-xmp:Rating=2", str(self.photo)])
        from photo_index import scan_library
        scan_library(self.library, self.database, quiet=True)
        self._seed_every_category()
        self._rate(5)

        result = self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"}))
        self.assertTrue(result["ok"])
        self.assertIn("rating", result["written"])
        self.assertEqual(str(self._file_rating()), "5")

        con = sqlite3.connect(self.database)
        before, after = con.execute(
            "SELECT before_json, after_json FROM metadata_publications WHERE operation='write_tags'"
        ).fetchone()
        con.close()
        self.assertEqual(str(json.loads(before).get("XMP-xmp:Rating")), "2",
                         "the rating being replaced must be kept in the undo record")
        self.assertEqual(str(json.loads(after).get("XMP-xmp:Rating")), "5")

    def test_write_all_tags_leaves_the_rating_in_the_file_when_the_photo_is_unrated_here(self):
        self._exiftool_or_skip()
        self.photo_search._run_exiftool(["-overwrite_original", "-XMP-xmp:Rating=3", str(self.photo)])
        from photo_index import scan_library
        scan_library(self.library, self.database, quiet=True)
        self.assertEqual(self._ledger_rating(), 3, "scanning imports the rating the file already holds")
        self._rate(0)
        self._seed_every_category()

        result = self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"}))
        self.assertTrue(result["ok"])
        self.assertNotIn("rating", result["written"])
        self.assertEqual(str(self._file_rating()), "3",
                         "no rating in LensLedger must leave the file's rating alone, not clear it or set 0")

    def test_write_all_tags_does_not_add_a_rating_to_an_unrated_photo_with_none_in_the_file(self):
        self._exiftool_or_skip()
        self._seed_every_category()
        self.json_response(self.post("/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"}))
        self.assertIsNone(self._file_rating())

    def test_a_photo_with_only_a_rating_is_picked_up_by_write_all_tags(self):
        con = sqlite3.connect(self.database)
        con.execute("DELETE FROM asset_tags WHERE asset_id=?", (self.asset_id,))
        con.commit()
        con.close()
        unrated = self._check_write_tags("sidecar")
        self.assertEqual(unrated["total"], 0, "with nothing to write the photo must not qualify")
        self._rate(4)
        job = self._run_write_all_tags("sidecar")
        self.assertEqual(job["written"], 1)
        sidecar = self.photo.with_suffix(".xmp").read_text(encoding="utf-8")
        self.assertIn(">4</xmp:Rating>", sidecar)

    FOREIGN_SIDECAR = ('<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
                    '<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Adobe XMP Core 7.0">\n'
                    '<crs:Exposure2012>+0.35</crs:Exposure2012>\n</x:xmpmeta>')

    def _tag_count(self):
        con = sqlite3.connect(self.database)
        try:
            return con.execute("SELECT COUNT(*) FROM assets WHERE tags_written IS NOT NULL").fetchone()[0]
        finally:
            con.close()

    def test_write_all_tags_leaves_another_programs_sidecar_alone_and_reports_the_photo(self):
        self._seed_every_category()
        xmp_path = self.photo.with_suffix(".xmp")
        xmp_path.write_text(self.FOREIGN_SIDECAR, encoding="utf-8")

        job = self._run_write_all_tags("sidecar")

        self.assertEqual(job["written"], 0)
        self.assertEqual([item["path"] for item in job["incomplete"]], [self.photo.name])
        self.assertIn("another program", job["incomplete"][0]["error"])
        self.assertEqual(xmp_path.read_text(encoding="utf-8"), self.FOREIGN_SIDECAR)
        self.assertEqual(self._tag_count(), 0, "nothing was written, so the photo is not recorded as written")

    def test_writing_one_photo_refuses_when_another_programs_sidecar_is_there(self):
        import urllib.error

        self._seed_every_category()
        xmp_path = self.photo.with_suffix(".xmp")
        xmp_path.write_text(self.FOREIGN_SIDECAR, encoding="utf-8")

        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.post("/api/write-tags", {"id": self.asset_id, "write_mode": "sidecar"})

        self.assertEqual(refused.exception.code, 400)
        self.assertIn("another program", json.loads(refused.exception.read())["error"])
        self.assertEqual(xmp_path.read_text(encoding="utf-8"), self.FOREIGN_SIDECAR)

    def test_a_jpeg_does_not_overwrite_the_sidecar_its_raw_file_keeps_its_tags_in(self):
        import urllib.error
        from photo_index import scan_library

        raw = self.library / "2026-08-09 sample.cr2"
        raw.write_bytes(b"raw placeholder")
        scan_library(self.library, self.database, quiet=True)
        con = sqlite3.connect(self.database)
        raw_id = int(con.execute("SELECT id FROM assets WHERE filename=?", (raw.name,)).fetchone()[0])
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('harbour')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) VALUES (?, ?, 'semantic_auto', 0.5)",
            (raw_id, tag_id))
        con.commit()
        con.close()
        self._seed_every_category()

        written = self.json_response(self.post("/api/write-tags", {"id": raw_id, "write_mode": "sidecar"}))
        shared = self.photo.with_suffix(".xmp")
        self.assertTrue(written["wrote_sidecar"])
        self.assertIn("harbour", shared.read_text(encoding="utf-8"))

        job = self._run_write_all_tags("sidecar")

        self.assertEqual(job["written"], 0)
        self.assertEqual([item["path"] for item in job["incomplete"]], [self.photo.name])
        self.assertIn(raw.name, job["incomplete"][0]["error"])
        content = shared.read_text(encoding="utf-8")
        self.assertIn("harbour", content, "the raw file's tags are still there")
        self.assertNotIn("sunset", content, "the jpeg did not write over them")
        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.post("/api/write-tags", {"id": self.asset_id, "write_mode": "sidecar"})
        self.assertIn(raw.name, json.loads(refused.exception.read())["error"])

    def test_the_photo_is_still_embedded_when_only_its_sidecar_is_refused_and_the_sidecar_follows_later(self):
        self._exiftool_or_skip()
        self._seed_every_category()
        xmp_path = self.photo.with_suffix(".xmp")
        xmp_path.write_text(self.FOREIGN_SIDECAR, encoding="utf-8")

        first = self._run_write_all_tags("both")

        self.assertEqual(first["written"], 1)
        self.assertEqual([item["path"] for item in first["incomplete"]], [self.photo.name])
        self.assertEqual(xmp_path.read_text(encoding="utf-8"), self.FOREIGN_SIDECAR)
        self.assertIn("sunset", self.photo_search.SearchHandler._metadata_values(
            self.photo_search._exiftool_values(self.photo).get("XMP-dc:Subject")))

        # The first run settles what the photo itself carries; once it has,
        # a run changes nothing in the photo.
        self._run_write_all_tags("both")
        xmp_path.unlink()
        embedded = self.photo.read_bytes()
        later = self._run_write_all_tags("both")

        self.assertIn("sunset", xmp_path.read_text(encoding="utf-8"), "the sidecar is tried again on the next run")
        self.assertEqual(later["incomplete"], [])
        self.assertEqual(self.photo.read_bytes(), embedded, "the photo itself is not rewritten for it")

    def test_a_tag_run_that_crashes_ends_as_an_error_instead_of_staying_running(self):
        import time

        self._seed_every_category()
        handler = self.photo_search.SearchHandler
        self._check_write_tags("sidecar")
        with patch.object(self.photo_search, "prune_metadata_backups", side_effect=RuntimeError("disk vanished")):
            self.json_response(self.post("/api/write-tags/batch", {"scope": "all", "write_mode": "sidecar"}))
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and handler.write_tags_job.get("state") == "running":
                time.sleep(0.05)

        job = dict(handler.write_tags_job)
        self.assertEqual(job["state"], "error")
        self.assertIn("disk vanished", job["message"])
        self.assertEqual(job["total"], 1, "what had been done is kept in the status")
        self.assertEqual(self._run_write_all_tags("sidecar")["state"], "complete", "a new run can start")

    def test_writing_one_photo_to_a_sidecar_carries_its_rating(self):
        self._seed_every_category()
        self._rate(2)
        result = self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "sidecar"}))
        self.assertTrue(result["wrote_sidecar"])
        self.assertIn(">2</xmp:Rating>", self.photo.with_suffix(".xmp").read_text(encoding="utf-8"))

    def test_the_sidecar_written_when_a_jpeg_cannot_be_embedded_carries_its_rating(self):
        import struct
        self._exiftool_or_skip()
        data = self.photo.read_bytes()
        trailer = b"SEFH" + struct.pack("<III", 101, 0, 0)
        self.photo.write_bytes(data[:-2] + trailer + struct.pack("<I", len(trailer)) + b"SEFT")
        self._asset_id_for(self.photo)
        self._seed_every_category()
        self._rate(5)
        job = self._run_write_all_tags("embedded")
        self.assertEqual([item["path"] for item in job["fell_back"]], [self.photo.name])
        self.assertIn(">5</xmp:Rating>", self.photo.with_suffix(".xmp").read_text(encoding="utf-8"))

    def _save_with_file_rating(self, rating):
        from test_rating_import import xmp_packet
        Image.new("RGB", (32, 24), (24, 80, 140)).save(self.photo, "JPEG", xmp=xmp_packet(rating))
        later = self.photo.stat().st_mtime_ns + 10_000_000_000
        os.utime(self.photo, ns=(later, later))

    def _ledger_rating(self):
        con = sqlite3.connect(self.database)
        row = con.execute("SELECT rating FROM asset_ratings WHERE relative_path=?",
                          (self.photo.name,)).fetchone()
        con.close()
        return row[0] if row else 0

    def test_write_all_tags_takes_a_rating_changed_in_another_program_instead_of_overwriting_it(self):
        from photo_index import scan_library
        self._save_with_file_rating(4)
        scan_library(self.library, self.database, quiet=True)
        self.assertEqual(self._ledger_rating(), 4, "imported by the scan")
        self._save_with_file_rating(2)
        self._seed_every_category()

        self._run_write_all_tags("sidecar")

        self.assertEqual(self._ledger_rating(), 2, "the file changed since the last scan and nothing here did")
        self.assertIn(">2</xmp:Rating>", self.photo.with_suffix(".xmp").read_text(encoding="utf-8"))

    def test_write_all_tags_keeps_a_rating_set_here_when_the_file_changed_too(self):
        from photo_index import scan_library
        self._save_with_file_rating(4)
        scan_library(self.library, self.database, quiet=True)
        self._rate(5)
        self._save_with_file_rating(2)
        self._seed_every_category()

        self._run_write_all_tags("sidecar")

        self.assertEqual(self._ledger_rating(), 5)
        self.assertIn(">5</xmp:Rating>", self.photo.with_suffix(".xmp").read_text(encoding="utf-8"))

    def test_a_rating_written_into_the_file_is_remembered_so_clearing_it_here_sticks(self):
        from photo_index import scan_library
        self._exiftool_or_skip()
        self._seed_every_category()
        self._rate(5)
        self.json_response(self.post("/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"}))
        con = sqlite3.connect(self.database)
        self.assertEqual(con.execute("SELECT file_rating FROM asset_rating_sync").fetchall(), [(5,)])
        con.close()

        self._rate(0)
        scan_library(self.library, self.database, quiet=True)

        self.assertEqual(self._ledger_rating(), 0,
                         "the file holds the 5 that was written, which is not a change made elsewhere")

    def test_changing_a_rating_makes_a_written_photo_stale_again(self):
        self._seed_every_category()
        self._rate(3)
        self.assertEqual(self._run_write_all_tags("sidecar")["written"], 1)
        self.assertEqual(self._run_write_all_tags("sidecar")["up_to_date"], 1)
        self._rate(4)
        again = self._run_write_all_tags("sidecar")
        self.assertEqual((again["written"], again["up_to_date"]), (1, 0))
        self.assertIn(">4</xmp:Rating>", self.photo.with_suffix(".xmp").read_text(encoding="utf-8"))

    def test_unrated_photos_keep_the_fingerprint_they_were_written_with_before_ratings_travelled(self):
        import hashlib
        fingerprint = self.photo_search.SearchHandler._write_tags_fingerprint
        data = {"subject": "Station steps", "description": "PLATFORM 4", "keywords": ["sunset"], "people": []}
        earlier = hashlib.sha1(json.dumps(
            ["embedded", "Station steps", "PLATFORM 4", ["sunset"], []], ensure_ascii=False,
        ).encode("utf-8")).hexdigest()
        self.assertEqual(fingerprint(data, "embedded"), earlier)
        self.assertEqual(fingerprint({**data, "rating": 0}, "embedded"), earlier)
        self.assertNotEqual(fingerprint({**data, "rating": 4}, "embedded"), earlier)
        self.assertNotEqual(fingerprint({**data, "rating": 4}, "embedded"),
                            fingerprint({**data, "rating": 5}, "embedded"))

    def test_write_records_completion_so_an_interrupted_write_is_visible(self):
        self._exiftool_or_skip()
        self._seed_every_category()

        self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"},
        ))

        con = sqlite3.connect(self.database)
        con.row_factory = sqlite3.Row
        row = con.execute(
            "SELECT completed_at FROM metadata_publications WHERE asset_id=?",
            (self.asset_id,),
        ).fetchone()
        con.close()
        self.assertIsNotNone(row["completed_at"],
                             "a finished write must record that it finished")

        self.assertEqual(
            self.photo_search.interrupted_publications(self.database), [],
            "a write that completed must not be reported as interrupted",
        )

    def test_a_write_that_never_completed_is_reported(self):
        con = sqlite3.connect(self.database)
        con.execute(
            """INSERT INTO metadata_publications
               (asset_id, relative_path, backup_path, before_json, after_json,
                operation, published_at, completed_at)
               VALUES (?, ?, ?, '{}', '{}', 'write_tags', datetime('now'), NULL)""",
            (self.asset_id, self.photo.name, str(self.photo)),
        )
        con.commit()
        con.close()

        interrupted = self.photo_search.interrupted_publications(self.database)
        self.assertEqual(len(interrupted), 1)
        self.assertEqual(interrupted[0]["path"], self.photo.name)
        self.assertTrue(interrupted[0]["backup_exists"])

    def _record_interrupted_write(self, operation="write_tags"):
        backup = self.photo_search.metadata_backup_root() / f"interrupted-{operation}.jpg"
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(self.photo.read_bytes())
        con = sqlite3.connect(self.database)
        con.execute(
            """INSERT INTO metadata_publications
               (asset_id, relative_path, backup_path, before_json, after_json,
                operation, published_at, completed_at)
               VALUES (?, ?, ?, '{}', '{}', ?, datetime('now'), NULL)""",
            (self.asset_id, self.photo.name, str(backup), operation),
        )
        con.commit()
        con.close()
        return backup

    def test_keep_as_they_are_clears_the_interrupted_list(self):
        self._record_interrupted_write()
        result = self.json_response(self.post("/api/publish/interrupted", {"action": "keep"}))
        self.assertEqual(result["kept"], 1)
        self.assertEqual(self.photo_search.interrupted_publications(self.database), [])

    def test_put_back_the_originals_restores_each_photo_from_its_safety_copy(self):
        backup = self._record_interrupted_write()
        original = backup.read_bytes()
        Image.new("RGB", (16, 16), (10, 200, 10)).save(self.photo)
        self.assertNotEqual(self.photo.read_bytes(), original)

        result = self.json_response(self.post("/api/publish/interrupted", {"action": "restore"}))
        self.assertEqual(result["restored"], 1)
        self.assertEqual(self.photo.read_bytes(), original)
        self.assertEqual(self.photo_search.interrupted_publications(self.database), [])

    def test_upgrade_clears_publishes_that_were_wrongly_left_unfinished(self):
        """Publishing people recorded its writes without completed_at."""
        self._record_interrupted_write(operation="people")
        self._record_interrupted_write(operation="write_tags")
        con = sqlite3.connect(self.database)
        con.execute("PRAGMA user_version=19")
        con.commit()
        con.close()
        from photo_index import connect
        connect(self.database).close()

        interrupted = self.photo_search.interrupted_publications(self.database)
        self.assertEqual(len(interrupted), 1,
                         "only the genuinely unfinished Write outstanding tags record should remain")

    def test_a_failed_write_leaves_nothing_recorded(self):
        """A rolled-back write must not linger as an interrupted one."""
        self._exiftool_or_skip()
        self._seed_every_category()

        original = self.photo.read_bytes()
        with patch.object(self.photo_search, "_run_exiftool",
                          side_effect=ValueError("exiftool exploded")):
            with self.assertRaises(Exception):
                self.json_response(self.post(
                    "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"},
                ))

        self.assertEqual(self.photo.read_bytes(), original,
                         "the photo must be put back exactly as it was")
        self.assertEqual(
            self.photo_search.interrupted_publications(self.database), [],
            "a write that was rolled back is not an interrupted write",
        )

    def test_backup_verification_uses_contents_not_size(self):
        """A same-size but different copy must be rejected."""
        self._exiftool_or_skip()
        self._seed_every_category()

        real_copy = shutil.copy2

        def corrupting_copy(source, destination, *args, **kwargs):
            result = real_copy(source, destination, *args, **kwargs)
            target = Path(destination)
            if ".before-write-tags-" in target.name:
                size = target.stat().st_size
                target.write_bytes(b"\0" * size)
            return result

        with patch.object(self.photo_search.shutil, "copy2", side_effect=corrupting_copy):
            with self.assertRaises(Exception):
                self.json_response(self.post(
                    "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"},
                ))

    def test_bulk_write_refuses_when_there_is_no_room_for_copies(self):
        self._seed_every_category()

        impossible = {"ok": False, "free_bytes": 1000, "required_bytes": 1 << 50,
                      "margin_bytes": 0, "shortfall_bytes": 1 << 50}
        with patch.object(self.photo_search.metadata_backups, "space_check",
                          return_value=impossible):
            self._check_write_tags("embedded")
            error = self._batch_refusal("embedded")

        self.assertIn("Not enough disk space", error)
        self.assertIn("sidecar", error,
                      "the refusal should point at the option that needs no copies")
        self.assertEqual(
            self.photo_search.SearchHandler.write_tags_job.get("state"), "ready",
            "nothing should have started",
        )
        self.assertEqual(self._tag_count(), 0)

    def test_online_only_photos_are_refused_with_a_plain_reason(self):
        self._exiftool_or_skip()
        self._seed_every_category()

        with patch.object(self.photo_search, "is_cloud_placeholder", return_value=True):
            import urllib.error
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.post("/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"})
            body = json.loads(caught.exception.read())

        self.assertIn("online only", body["error"])

    def test_a_written_photo_can_be_restored_byte_for_byte(self):
        """The safety copy is only worth having if restoring really works."""
        self._exiftool_or_skip()
        self._seed_every_category()
        original = self.photo.read_bytes()

        self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"},
        ))
        self.assertNotEqual(self.photo.read_bytes(), original,
                            "the write should have changed the file")

        self.json_response(self.post("/api/publish/restore", {"id": self.asset_id}))

        self.assertEqual(
            self.photo.read_bytes(), original,
            "restoring must put the photo back exactly as it was, byte for byte",
        )

    def test_restoring_twice_is_refused_rather_than_silently_doing_nothing(self):
        self._exiftool_or_skip()
        self._seed_every_category()

        self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"},
        ))
        self.json_response(self.post("/api/publish/restore", {"id": self.asset_id}))

        import urllib.error
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/publish/restore", {"id": self.asset_id})
        self.assertIn("no published version", json.loads(caught.exception.read())["error"])

    def test_restore_says_so_when_the_safety_copy_has_been_cleared(self):
        """Clearing old copies is allowed; restoring afterwards must explain itself."""
        self._exiftool_or_skip()
        self._seed_every_category()

        self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"},
        ))
        self.json_response(self.post("/api/photo-backups/clear", {"scope": "all"}))

        import urllib.error
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/publish/restore", {"id": self.asset_id})
        self.assertIn("missing", json.loads(caught.exception.read())["error"])

    def asset_detail(self):
        import urllib.request

        with urllib.request.urlopen(
            f"{self.base_url}/api/asset?id={self.asset_id}", timeout=10
        ) as response:
            return json.loads(response.read())

    def test_restore_is_not_offered_before_anything_has_been_written(self):
        self.assertFalse(self.asset_detail()["can_restore_publish"])

    def test_restore_is_offered_once_a_write_has_a_safety_copy(self):
        self._exiftool_or_skip()
        self._seed_every_category()

        self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"},
        ))

        self.assertTrue(self.asset_detail()["can_restore_publish"])

    def test_restore_stops_being_offered_once_the_copy_is_cleared(self):
        """Retention clears old copies; the button must not outlive them."""
        self._exiftool_or_skip()
        self._seed_every_category()

        self.json_response(self.post(
            "/api/write-tags", {"id": self.asset_id, "write_mode": "embedded"},
        ))
        self.assertTrue(self.asset_detail()["can_restore_publish"])

        self.json_response(self.post("/api/photo-backups/clear", {"scope": "all"}))

        self.assertFalse(
            self.asset_detail()["can_restore_publish"],
            "offering to restore from a copy that has gone is a button that can only fail",
        )

    def test_asset_detail_includes_auto_tags_and_write_mode(self):
        import urllib.request
        con = sqlite3.connect(self.database)
        tag_id = int(con.execute("INSERT INTO tags(name) VALUES ('mountain')").lastrowid)
        con.execute(
            "INSERT INTO asset_tags(asset_id, tag_id, source, confidence) VALUES (?, ?, 'semantic_auto', 0.85)",
            (self.asset_id, tag_id),
        )
        con.commit()
        con.close()

        response = urllib.request.urlopen(
            f"{self.base_url}/api/asset?id={self.asset_id}", timeout=10
        )
        detail = self.json_response(response)
        self.assertIn("auto_tags", detail)
        self.assertEqual(len(detail["auto_tags"]), 1)
        self.assertEqual(detail["auto_tags"][0]["name"], "mountain")
        self.assertAlmostEqual(detail["auto_tags"][0]["confidence"], 0.85, places=2)
        self.assertIn("write_mode", detail)

    def test_classify_status_endpoint(self):
        import urllib.request
        response = urllib.request.urlopen(
            f"{self.base_url}/api/classify/status", timeout=10
        )
        status = self.json_response(response)
        self.assertEqual(status["state"], "idle")
