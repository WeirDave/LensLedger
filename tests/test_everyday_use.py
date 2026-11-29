"""First run, selecting photos, stopping classification and an empty search."""

from __future__ import annotations

import isolated_data  # noqa: F401
import unittest
from pathlib import Path
from unittest.mock import patch

import settings_config
import test_server

WEB_JS = Path(__file__).resolve().parent.parent / "web" / "js"


def script(name: str) -> str:
    return (WEB_JS / name).read_text(encoding="utf-8")


class FirstRun(unittest.TestCase):
    def test_only_a_library_chosen_before_is_filled_in(self):
        self.assertIn("if (!$('libraryPath').value && (data.known || []).length) buttons[0].click();",
                      script("onboarding.js"))

    def test_the_way_on_is_brought_into_view(self):
        self.assertIn("$('enterLibrary').scrollIntoView(", script("onboarding.js"))


class PagesBehindAServer(unittest.TestCase):
    get = test_server.ServerWorkflowTests.get
    post = test_server.ServerWorkflowTests.post
    json_response = test_server.ServerWorkflowTests.json_response
    setUp = test_server.ServerWorkflowTests.setUp
    tearDown = test_server.ServerWorkflowTests.tearDown

    def page(self, path):
        return self.get(path).read().decode("utf-8")

    def test_the_first_run_screen_says_that_later_changes_are_saved_into_photos(self):
        page = self.page("/?fresh=1")
        self.assertIn("saved into your photos", page)
        self.assertNotIn("or changing your files.</p>", page)

    def test_selected_photos_can_be_given_a_person_without_the_keyboard(self):
        page = self.page("/")
        for control in ('id="selectMode"', 'id="batchPersonInput"', 'id="batchAddPerson"'):
            self.assertIn(control, page)
        viewer = script("viewer.js")
        self.assertIn("(selecting&&!e.shiftKey)", viewer)
        adding = viewer[viewer.index("async function batchAddPerson"):viewer.index("async function batchAddTags")]
        self.assertLess(adding.index("askConfirm"), adding.index("/api/person/add"))

    def test_classification_has_a_stop_button_that_stops_it(self):
        self.assertIn('id="stopClassify"', self.page("/publish"))
        self.assertIn("/api/classify/cancel", script("publish.js"))
        handler = self.photo_search.SearchHandler
        handler.classify_cancel.clear()
        self.json_response(self.post("/api/classify/cancel", {}))
        self.assertTrue(handler.classify_cancel.is_set())
        handler.classify_cancel.clear()


class TheEmptySearch(unittest.TestCase):
    def test_it_offers_a_next_step(self):
        viewer = script("viewer.js")
        body = viewer[viewer.index("function noMatches"):viewer.index("function renderFilmstrip")]
        self.assertIn("Clear the search and filters", body)
        self.assertIn("Search everything for it instead", body)


class TheMeaningSearchBatchSetting(unittest.TestCase):
    def test_the_page_leaves_the_size_to_the_setting(self):
        self.assertNotIn("batch_size", script("scan-photos.js"))

    def test_the_setting_is_what_a_full_run_uses_within_the_models_limit(self):
        import photo_search

        for chosen, used in ((8, 8), (128, 64), (0, 1)):
            with patch.object(photo_search, "get_setting", return_value=chosen):
                self.assertEqual(photo_search._semantic_batch_size(), used)
        self.assertEqual(settings_config.DEFAULTS["scan"]["semantic_batch_size"], 16)


if __name__ == "__main__":
    unittest.main()
