from __future__ import annotations

import isolated_data  # noqa: F401
import re
import shutil
import subprocess
import unittest
from pathlib import Path

WEB_JS = Path(__file__).resolve().parent.parent / "web" / "js"


def script(name: str) -> str:
    return (WEB_JS / name).read_text(encoding="utf-8")


class ThemeToggleIsBoundOnce(unittest.TestCase):
    def test_only_the_shared_theme_script_binds_the_toggle(self):
        """Two handlers on one button flip the theme against each other."""
        binders = [path.name for path in WEB_JS.glob("*.js")
                   if re.search(r"""querySelector(All)?\(\s*['"]\.theme-toggle""", path.read_text(encoding="utf-8"))
                   and path.name != "theme.js"]
        self.assertEqual(binders, [])
        self.assertIn(".theme-toggle", script("theme.js"))


class ScanPageHasOnePollingLoop(unittest.TestCase):
    def test_polling_is_scheduled_from_a_single_place(self):
        source = script("scan-photos.js")
        self.assertEqual(len(re.findall(r"setTimeout\(\s*refresh\b", source)), 1,
                         "every action button calls refresh(); a second timer chain multiplies requests")
        self.assertIn("pollInFlight", source)

    def test_the_costly_endpoints_are_not_fetched_on_every_tick(self):
        source = script("scan-photos.js")
        self.assertEqual(len(re.findall(r"fetch\('/api/diagnostics'\)", source)), 1)
        self.assertIn("document.hidden", source)


class RemovedSettingsStayRemoved(unittest.TestCase):
    """These controls were saved but read nowhere, so they were taken out."""

    REMOVED_IDS = ("ocrWorkers", "ocrBatchSize", "photosPerPage", "defaultSort", "filmstripSize")

    def test_the_settings_script_no_longer_collects_them(self):
        source = script("settings.js")
        for name in self.REMOVED_IDS:
            self.assertNotIn(name, source)

    def test_the_settings_page_no_longer_shows_them(self):
        import photo_search

        source = Path(photo_search.__file__).read_text(encoding="utf-8")
        for name in self.REMOVED_IDS:
            self.assertNotIn(f'id="{name}"', source)

    def test_the_defaults_no_longer_carry_them(self):
        from settings_config import DEFAULTS

        self.assertNotIn("display", DEFAULTS)
        self.assertNotIn("ocr_workers", DEFAULTS["scan"])
        self.assertNotIn("ocr_batch_size", DEFAULTS["scan"])


class EveryMenuPanelCanBeOpened(unittest.TestCase):
    """A panel with nothing to open it is a feature nobody can reach."""

    # Libraries are switched from Settings; this older panel has no button.
    NO_BUTTON = {"library"}

    def menu(self) -> str:
        import photo_search

        return photo_search.nav_menu("home", "")

    def test_the_menu_offers_trash_and_restore(self):
        self.assertRegex(self.menu(), r'data-panel="trash">.*?<span>Trash &amp; restore</span>')

    def test_every_panel_the_home_page_draws_has_a_menu_button(self):
        drawn = set(re.findall(r"name==='(\w+)'", script("viewer.js").split("async function openMenuPanel")[1]
                               .split("\nasync function ")[0]))
        offered = set(re.findall(r'data-panel="(\w+)"', self.menu()))
        self.assertIn("trash", drawn)
        self.assertEqual(drawn - offered - self.NO_BUTTON, set())

    def test_other_pages_hand_every_panel_but_about_to_the_home_page(self):
        checked = 0
        for path in sorted(WEB_JS.glob("*.js")):
            source = path.read_text(encoding="utf-8")
            if "querySelectorAll('[data-panel]')" not in source or path.name == "viewer.js":
                continue
            handler = source.split("querySelectorAll('[data-panel]')")[1][:700]
            self.assertRegex(handler, r"else window\.location='/\?panel='\+", path.name)
            self.assertNotRegex(handler, r"panel==='(guide|update|trash)'", path.name)
            checked += 1
        self.assertEqual(checked, 11)

    def test_the_review_bin_count_opens_the_trash(self):
        self.assertRegex(script("scan-photos.js"),
                         r"metric\('Review Bin', c\.review_bin, c\.review_bin \? .*?/\?panel=trash")


class FacesStillWaitingAreNotReportedAsNone(unittest.TestCase):
    def test_the_empty_notice_waits_for_every_counted_face(self):
        source = script("faces-review.js")
        body = source.split("function checkEmpty()")[1].split("async function autoLearn")[0]
        self.assertIn("remaining <= pending.size", body)

    def test_settling_a_group_fetches_the_faces_still_waiting(self):
        source = script("faces-review.js")
        confirm_all = source.split("group.querySelector('.confirm-all').onclick")[1]
        confirm_remaining = source.split("confirmRemBtn.onclick")[1].split("const thumbs = group.querySelector")[0]
        self.assertEqual(confirm_all.split("$('matchGroups').prepend(group)")[0].count("refill();"), 2)
        self.assertIn("refill();", confirm_remaining)


class NoFaceIsConfirmedAgainstTheTicks(unittest.TestCase):
    def test_confirm_all_remaining_asks_then_sets_unticked_faces_aside_first(self):
        body = script("faces-review.js").split("confirmRemBtn.onclick")[1].split("const thumbs = group.querySelector")[0]
        asked = body.index("await askConfirm(")
        aside = body.index("/api/faces/skip")
        confirmed = body.index("/api/faces/confirm-remaining")
        self.assertLess(asked, aside)
        self.assertLess(aside, confirmed)


class MeaningSearchCanShowTheRest(unittest.TestCase):
    def test_the_button_is_offered_at_the_end_and_when_nothing_is_strong(self):
        source = script("viewer.js")
        empty = source.split("function noMatches()")[1].split("function watchFilmstripEnd")[0]
        self.assertIn("showRestButton()", empty)
        more = source.split("async function loadMoreFilmstripItems")[1].split("\nfunction markSets")[0]
        self.assertIn("placeShowRest()", more)
        shown = source.split("async function showTheRest()")[1].split("function noMatches()")[0]
        self.assertIn("url.searchParams.set('rest','1')", shown)


class SettingsAreSavedAsTheyChange(unittest.TestCase):
    def test_a_changed_control_saves_the_page(self):
        source = script("settings.js")
        self.assertRegex(source, r"addEventListener\('change',e=>\{\s*if\(e\.target\.matches\('input,select'\)"
                                 r"&&e\.target\.closest\('\.card'\)\)saveSettings\(\)")


class DuplicateCardsSayWhereEachCopyIs(unittest.TestCase):
    def test_a_photo_in_a_set_shows_its_folder_and_size(self):
        source = script("viewer.js")
        body = source[source.index("function buildThumb"):]
        self.assertIn("if(item.set_size){", body)
        self.assertIn("thumb-folder", body)
        self.assertIn("fileSize(item.size_bytes)", body)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class EveryPageScriptParses(unittest.TestCase):
    def test_no_script_has_a_syntax_error(self):
        for path in sorted(WEB_JS.glob("*.js")):
            done = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, f"{path.name}: {done.stderr[:500]}")


class MenuIconsAreDrawn(unittest.TestCase):
    def test_menu_entries_use_svg_icons_not_emoji(self):
        import photo_search

        menu = photo_search.nav_menu("home", "")
        self.assertGreaterEqual(menu.count('class="menu-icon"'), 19)
        self.assertEqual([c for c in menu if ord(c) > 0x2000 and ord(c) not in (0x2014, 0x00b7, 0x2026)], [])


if __name__ == "__main__":
    unittest.main()


class TrashDoesNotDependOnBrowserDialogs(unittest.TestCase):
    """A browser that has blocked a page's dialogs answers confirm() with
    Cancel and says nothing, which made the Trash buttons look dead."""

    def test_viewer_trash_asks_inside_the_page(self):
        source = script("viewer.js")
        self.assertNotRegex(source, r"confirm\(\s*'Move ")
        self.assertIn("askConfirm(", source)
        self.assertGreaterEqual(len(re.findall(r"await askConfirm\(", source)), 2)

    def test_viewer_trash_says_so_when_the_photo_has_not_loaded(self):
        source = script("viewer.js")
        start = source.index("async function moveToBin")
        body = source[start:source.index("\n", start)]
        self.assertIn("has not finished loading", body)

    def test_review_pages_trash_asks_inside_the_page(self):
        for name, expected in (("faces-review.js", 3), ("people-review.js", 1)):
            source = script(name)
            self.assertNotRegex(source, r"confirm\(\s*'Move ", name)
            self.assertEqual(len(re.findall(r"await askConfirm\(", source)), expected, name)

    def test_every_page_loads_the_shared_dialog_before_its_own_scripts(self):
        server = (Path(__file__).resolve().parent.parent / "src" / "photo_search.py").read_text(encoding="utf-8")
        theme_tag = "<script src=\"{asset_url('js/theme.js')}\"></script>"
        pages = server.count(theme_tag)
        self.assertGreater(pages, 10)
        shared = ("<link rel=\"stylesheet\" href=\"{asset_url('css/confirm-dialog.css')}\">"
                  "<script src=\"{asset_url('js/confirm-dialog.js')}\"></script>" + theme_tag)
        self.assertEqual(server.count(shared), pages)
        self.assertEqual(server.count("js/confirm-dialog.js"), pages)

    def test_no_page_script_uses_the_browsers_own_dialogs(self):
        for path in sorted(WEB_JS.glob("*.js")):
            if path.name in ("three-min.js", "leaflet.js"):
                continue
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?<![\w.])(confirm|alert|prompt)\(", path.name)

    def test_shared_dialog_offers_confirm_notice_and_choice(self):
        source = script("confirm-dialog.js")
        for name in ("function askConfirm(", "function askNotice(", "function askChoice("):
            self.assertIn(name, source)

    def test_only_the_shared_script_defines_the_dialog_functions(self):
        for path in WEB_JS.glob("*.js"):
            if path.name == "confirm-dialog.js":
                continue
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"function (askConfirm|askNotice|askChoice)\(", path.name)

    def test_shared_dialog_does_not_use_browser_dialogs(self):
        source = script("confirm-dialog.js")
        self.assertIn("showModal()", source)
        self.assertNotRegex(source, r"(?<![\w.])(confirm|alert|prompt)\(")


class SidePanelTagEntry(unittest.TestCase):
    def test_one_field_adds_tags_to_the_photo_or_its_folder(self):
        source = script("viewer.js")
        self.assertIn("/api/tag/add", source)
        self.assertIn("/api/folder-tag/add", source)
        self.assertNotIn("newContextTag", source)
        self.assertNotIn("addContextTag", source)
        start = source.index("async function addTag")
        body = source[start:source.index("\n", start)]
        self.assertIn("tagScope", body)

    def test_adding_to_the_folder_is_never_the_remembered_choice(self):
        source = script("viewer.js")
        start = source.index("async function addTag")
        body = source[start:source.index("\n", start)]
        self.assertIn("$('tagScope').value='photo'", body)


class FaceNamesAreNeverParsedAsHtml(unittest.TestCase):
    """A person's name is typed text. Put into markup, a name like <b>x</b>
    would be drawn as HTML on the photo instead of shown as typed."""

    def test_the_viewer_sets_a_face_name_as_text(self):
        source = script("viewer.js")
        self.assertNotRegex(source, r"innerHTML\s*=[^;\n]*person_name")
        self.assertRegex(source, r"label\.textContent\s*=\s*face\.person_name")


class VersionBadgeIsTheUpdateButton(unittest.TestCase):
    def test_the_shared_script_wires_the_badge_on_every_page(self):
        source = script("theme.js")
        self.assertIn("header .version", source)
        self.assertIn("/api/update/status", source)
        self.assertIn("update-available", source)

    def test_one_click_checks_even_when_no_update_is_known(self):
        source = script("theme.js")
        self.assertIn("pill.addEventListener('click', openUpdates)", source)
        self.assertIn("openMenuPanel('update', { check: true })", source)

    def test_a_pending_restart_shows_the_dot(self):
        source = script("theme.js")
        self.assertIn("if (s.restart_ready) {", source)
        self.assertIn("'Restart needed to run v' + s.on_disk_version", source)
        self.assertNotIn("!s.restart_ready) {", source)

    def test_the_badge_has_no_double_click_action(self):
        # The open panel covers the badge, so a second click would close it.
        self.assertNotIn("'dblclick'", script("theme.js"))

    def test_other_pages_hand_over_to_the_home_page_panel(self):
        self.assertIn("/?panel=update&check=1", script("theme.js"))
        self.assertIn("get('check')==='1'", script("viewer.js"))

    def test_the_home_page_starts_a_check_when_asked(self):
        source = script("viewer.js")
        self.assertIn("openUpdatePanel(forceCheck)", source)
        self.assertIn("if(forceCheck)check.onclick()", source)

    def test_no_page_script_binds_the_badge_itself(self):
        binders = [path.name for path in WEB_JS.glob("*.js")
                   if path.name != "theme.js"
                   and re.search(r"""querySelector(All)?\(\s*['"][^'"]*\.version\b""", path.read_text(encoding="utf-8"))]
        self.assertEqual(binders, [])

    def test_the_badge_has_hover_and_update_styles(self):
        css = (WEB_JS.parent / "css" / "theme.css").read_text(encoding="utf-8")
        self.assertIn(".version.update-available", css)
        self.assertIn('.version[role="button"]', css)
