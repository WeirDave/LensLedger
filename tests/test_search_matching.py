from __future__ import annotations

import isolated_data  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import photo_index
import semantic_classify
from photo_filters import search_date
from photo_search import TOKEN_RE, search_everything_scope


class LibraryCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / "library.sqlite3"
        self.con = photo_index.connect(self.database)
        self.addCleanup(lambda: self.con.close())

    def add(self, name: str, taken: str | None = None, tags: tuple[str, ...] = ()) -> int:
        asset_id = self.con.execute(
            """INSERT INTO assets(path, relative_path, folder, filename, extension, media_type,
                                  size_bytes, mtime_ns, capture_date, indexed_at)
               VALUES (?, ?, ?, ?, '.jpg', 'image', 1, 1, ?, 'now')""",
            (f"/invented/{name}.jpg", f"Misc/{name}.jpg", "Misc", f"{name}.jpg", taken),
        ).lastrowid
        photo_index.set_source_tags(self.con, asset_id, "asset_rule", list(tags))
        photo_index.rebuild_search_row(self.con, asset_id)
        self.con.commit()
        return asset_id

    def add_person(self, name: str, asset_id: int) -> None:
        person_id = self.con.execute("INSERT INTO people(name) VALUES (?)", (name,)).lastrowid
        self.con.execute(
            """INSERT INTO asset_people(asset_id, person_id, state, source, updated_at)
               VALUES (?, ?, 'confirmed', 'test', 'now')""", (asset_id, person_id))
        photo_index.sync_person_tags(self.con, asset_id)
        photo_index.rebuild_search_row(self.con, asset_id)
        self.con.commit()

    def search(self, query: str, sort: str = "relevance") -> list[str]:
        items, total = search_everything_scope(
            self.con, "a.in_review_bin=0", [], TOKEN_RE.findall(query), query, sort,
            "a.capture_date DESC, a.relative_path DESC", 1)
        # Ends the read this connection holds, so a later search sees later writes.
        self.con.commit()
        self.assertEqual(total, len(items))
        return sorted(Path(item["filename"]).stem for item in items)


class SearchDateTests(unittest.TestCase):
    def read(self, query: str):
        found = search_date(TOKEN_RE.findall(query))
        return found and (found.year, found.month, found.day, list(found.words))

    def test_dates_are_read_from_the_search(self):
        cases = {
            "June": (0, 6, 0, []),
            "june 2025": (2025, 6, 0, []),
            "July 4": (0, 7, 4, []),
            "4 July": (0, 7, 4, []),
            "4th of July": (0, 7, 4, []),
            "21st June 2025": (2025, 6, 21, []),
            "June 21, 2025": (2025, 6, 21, []),
            "2025": (2025, 0, 0, []),
            "2025-06": (2025, 6, 0, []),
            "2025_06_21": (2025, 6, 21, []),
            "birthday in June": (0, 6, 0, ["birthday"]),
            "fireworks 2025": (2025, 0, 0, ["fireworks"]),
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                self.assertEqual(self.read(query), expected)

    def test_searches_that_name_no_single_date(self):
        for query in ("picnic", "route 66", "4th", "June July", "2024 2025", "2025-13", "June 2025-06-21"):
            with self.subTest(query=query):
                self.assertIsNone(self.read(query))


class EverythingSearchTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.add("lake-day", "2025-06-21", ("picnic", "lake"))
        self.add("night", "2025-07-04", ("fireworks",))
        self.add("kitten", "2024-06-02", ("cat",))
        self.undated = self.add("undated", None, ("cathedral",))
        self.add("sign", "2023-01-05", ("2019",))

    def test_a_month_finds_photos_taken_in_it(self):
        self.assertEqual(self.search("June"), ["kitten", "lake-day"])
        self.assertEqual(self.search("June 2025"), ["lake-day"])
        self.assertEqual(self.search("June 2025", sort="newest"), ["lake-day"])
        self.assertEqual(self.search("4th of July"), ["night"])

    def test_a_year_finds_photos_taken_in_it_and_photos_whose_text_holds_it(self):
        self.assertEqual(self.search("2025"), ["lake-day", "night"])
        self.assertEqual(self.search("2019"), ["sign"])

    def test_the_other_words_still_have_to_match(self):
        self.assertEqual(self.search("lake June"), ["lake-day"])
        self.assertEqual(self.search("picnic in June 2025"), ["lake-day"])
        self.assertEqual(self.search("fireworks June"), [])

    def test_a_month_that_is_someone_s_name_means_the_person(self):
        self.add_person("June Sample", self.undated)
        self.assertEqual(self.search("June"), ["undated"])
        self.assertEqual(self.search("June 2025"), ["lake-day"])

    def test_the_beginning_of_a_word_is_matched_when_nothing_holds_it_whole(self):
        self.assertEqual(self.search("pic"), ["lake-day"])
        self.assertEqual(self.search("cath"), ["undated"])
        self.assertEqual(self.search("lake pic"), ["lake-day"])
        self.assertEqual(self.search("cat"), ["kitten"])

    def test_very_short_beginnings_are_not_matched(self):
        self.assertEqual(self.search("pi"), [])

    def test_punctuation_standing_alone_is_ignored(self):
        self.assertEqual(self.search("lake - picnic"), ["lake-day"])
        self.assertEqual(self.search("-"), [])


class AutomaticTagSearchTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.asset_id = self.add("plain", "2025-06-21")
        self.con.execute(
            """INSERT INTO semantic_embeddings(asset_id, model, dimensions, embedding_f32, updated_at)
               VALUES (?, 'test-model', 1, x'0000803f', 'now')""", (self.asset_id,))
        self.con.commit()

    def classify(self, terms: list[str], **options):
        encoder = MagicMock()
        encoder.identity = "test-model"
        matches = [(term, 0.5) for term in terms]
        with patch.object(semantic_classify, "classify_asset", return_value=matches):
            semantic_classify.classify_library(self.database, encoder=encoder, **options)

    def test_a_tag_added_by_classification_can_be_searched_straight_away(self):
        self.classify(["lighthouse"])
        self.assertEqual(self.search("lighthouse"), ["plain"])

    def test_a_replaced_or_removed_tag_stops_matching(self):
        self.classify(["lighthouse"])
        self.classify(["harbor"], retag=True)
        self.assertEqual(self.search("lighthouse"), [])
        self.assertEqual(self.search("harbor"), ["plain"])
        self.classify([], retag=True)
        self.assertEqual(self.search("harbor"), [])
        self.classify(["harbor"], retag=True)
        semantic_classify.clear_classifications(self.database)
        self.assertEqual(self.search("harbor"), [])

    def test_opening_a_library_indexes_the_tags_an_older_version_left_out(self):
        photo_index.set_source_tags(self.con, self.asset_id, "semantic_auto", ["lighthouse"])
        self.con.execute("PRAGMA user_version=30")
        self.con.commit()
        self.assertEqual(self.search("lighthouse"), [])
        self.con.close()

        self.con = photo_index.connect(self.database)

        self.assertEqual(self.search("lighthouse"), ["plain"])
        self.assertEqual(self.con.execute("PRAGMA user_version").fetchone()[0], photo_index.SCHEMA_VERSION)


if __name__ == "__main__":
    unittest.main()
