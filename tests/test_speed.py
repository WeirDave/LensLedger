"""The fixes that keep a large library responsive."""

from __future__ import annotations

import isolated_data  # noqa: F401
import random
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

import photo_index
import photo_similar
import semantic_index


def _all_pairs(hashes, limit):
    return {(i, j) for i in range(len(hashes)) for j in range(i + 1, len(hashes))
            if (hashes[i] ^ hashes[j]).bit_count() <= limit}


class LookAlikePairs(unittest.TestCase):
    def setUp(self):
        chooser = random.Random(3)
        bases = [chooser.getrandbits(64) for _ in range(40)]
        self.hashes = []
        for base in bases:
            self.hashes.append(base)
            for flips in (1, 5, 9):
                changed = base
                for bit in chooser.sample(range(64), flips):
                    changed ^= 1 << bit
                self.hashes.append(changed)
        self.buckets: dict = {}
        for index, bits in enumerate(self.hashes):
            for band in range(8):
                self.buckets.setdefault((band, (bits >> (band * 8)) & 0xFF), []).append(index)
        self.limit = photo_similar.MAX_DISTANCE

    def found(self):
        return set(photo_similar._look_alikes(self.hashes, self.buckets.values(), self.limit))

    def test_it_finds_every_close_pair_that_shares_a_band(self):
        sharing = {pair for members in self.buckets.values() for i, first in enumerate(members)
                   for pair in [(first, second) for second in members[i + 1:]]}
        expected = _all_pairs(self.hashes, self.limit) & sharing
        self.assertTrue(expected)
        self.assertEqual(self.found(), expected)

    def test_the_answer_is_the_same_without_numpy(self):
        with_numpy = self.found()
        with patch.object(photo_similar, "np", None):
            self.assertEqual(self.found(), with_numpy)

    def test_pairs_are_produced_one_at_a_time(self):
        source = Path(photo_similar.__file__).read_text(encoding="utf-8")
        self.assertNotIn("seen_pairs", source)


class PeoplePageIndexes(unittest.TestCase):
    def test_looking_up_a_persons_photos_and_faces_uses_an_index(self):
        with tempfile.TemporaryDirectory() as folder:
            con = photo_index.connect(Path(folder) / "catalog.sqlite3")
            try:
                for query in ("SELECT asset_id FROM asset_people WHERE person_id=1 AND state='confirmed'",
                              "SELECT * FROM asset_people WHERE face_id=1",
                              "SELECT id FROM face_embeddings WHERE person_id=1"):
                    plan = " ".join(str(row[3]) for row in con.execute("EXPLAIN QUERY PLAN " + query))
                    self.assertIn("INDEX idx_", plan, query)
            finally:
                con.close()


class ScansLetOtherChangesIn(unittest.TestCase):
    def test_a_scan_saves_as_it_goes_and_reads_before_it_locks(self):
        with tempfile.TemporaryDirectory() as folder:
            library = Path(folder) / "library"
            library.mkdir()
            for number in range(4):
                Image.new("RGB", (16, 12), (number * 40, 20, 90)).save(library / f"{number}.jpg")
            database = Path(folder) / "catalog.sqlite3"
            seen_while_reading: list[int] = []
            real = photo_index.visual_hash

            def reading(path):
                # Another connection can write while a file is being read.
                con = sqlite3.connect(database, timeout=0.2)
                try:
                    with con:
                        con.execute("INSERT OR REPLACE INTO library_metadata(key,value) VALUES ('probe','1')")
                    seen_while_reading.append(con.execute("SELECT COUNT(*) FROM assets").fetchone()[0])
                finally:
                    con.close()
                return real(path)

            with patch.object(photo_index, "SCAN_SAVE_SECONDS", 0.0), \
                    patch.object(photo_index, "visual_hash", reading):
                self.assertEqual(photo_index.scan_library(library, database, quiet=True), 0)

        self.assertEqual(seen_while_reading, [0, 1, 2, 3])


class TheSearchModelStaysLoaded(unittest.TestCase):
    def setUp(self):
        semantic_index.forget_search_models()
        self.addCleanup(semantic_index.forget_search_models)

    def test_one_load_serves_every_search_until_the_model_changes(self):
        with patch.object(semantic_index, "encoder_for", side_effect=lambda model: MagicMock(name=model)) as load:
            first = semantic_index.search_encoder("ViT-B-32/openai")
            self.assertIs(semantic_index.search_encoder("ViT-B-32/openai"), first)
            self.assertEqual(load.call_count, 1)
            self.assertIsNot(semantic_index.search_encoder("ViT-L-14/openai"), first)
            semantic_index.search_encoder("ViT-B-32/openai")
            self.assertEqual(load.call_count, 3, "only one model is held at a time")


if __name__ == "__main__":
    unittest.main()
