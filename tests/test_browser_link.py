"""`lensledger:` links start LensLedger from a browser bookmark. Any web page
can try one, so the address must never reach a command, and a running copy must
be opened, not restarted. The registry here is a stand-in: the real entry
belongs to the installed LensLedger."""
from __future__ import annotations

import isolated_data  # noqa: F401
import contextlib
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import browser_link


class FakeRegistry:
    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1

    def __init__(self):
        self.keys: dict[str, dict[str, str]] = {}
        self.writes = 0

    def CreateKey(self, _root, path):
        parts = path.split("\\")
        for length in range(1, len(parts) + 1):
            self.keys.setdefault("\\".join(parts[:length]), {})
        return contextlib.nullcontext(path)

    def OpenKey(self, _root, path):
        if path not in self.keys:
            raise FileNotFoundError(path)
        return contextlib.nullcontext(path)

    def SetValueEx(self, key, name, _reserved, _kind, value):
        self.writes += 1
        self.keys[key][name] = value

    def QueryValueEx(self, key, name):
        if name not in self.keys[key]:
            raise FileNotFoundError(name)
        return self.keys[key][name], self.REG_SZ

    def DeleteKey(self, _root, path):
        if any(key.startswith(path + "\\") for key in self.keys):
            raise PermissionError(path)
        del self.keys[path]


class TheRegisteredLink(unittest.TestCase):
    def setUp(self):
        self.registry = FakeRegistry()

    def test_turning_it_on_registers_this_copy(self):
        browser_link.sync(True, self.registry)
        self.assertIn("URL Protocol", self.registry.keys[browser_link.KEY])
        self.assertEqual(browser_link.registered_command(self.registry), browser_link.link_command())

    def test_the_address_clicked_is_never_part_of_the_command(self):
        self.assertNotIn("%", browser_link.link_command(r"C:\Python\python.exe", Path(r"C:\App\browser_link.py")))

    def test_an_unchanged_registration_is_not_written_again(self):
        browser_link.sync(True, self.registry)
        writes = self.registry.writes
        browser_link.sync(True, self.registry)
        self.assertEqual(self.registry.writes, writes)

    def test_another_copy_takes_the_link_over(self):
        browser_link.sync(True, self.registry)
        self.registry.keys[browser_link.COMMAND_KEY][""] = '"old.exe" "old.py"'
        browser_link.sync(True, self.registry)
        self.assertEqual(browser_link.registered_command(self.registry), browser_link.link_command())

    def test_turning_it_off_removes_everything_and_can_be_repeated(self):
        browser_link.sync(True, self.registry)
        browser_link.sync(False, self.registry)
        browser_link.sync(False, self.registry)
        self.assertFalse([key for key in self.registry.keys if browser_link.SCHEME in key])
        self.assertIn(r"Software\Classes", self.registry.keys)


class ClickingTheLink(unittest.TestCase):
    def test_a_running_copy_is_opened_and_not_started_again(self):
        with patch.object(browser_link, "is_running", return_value=True), \
             patch.object(browser_link.webbrowser, "open") as opened, \
             patch.object(browser_link, "start_launcher") as started:
            browser_link.main()
        opened.assert_called_once_with(browser_link.PAGE)
        started.assert_not_called()

    def test_otherwise_it_is_started_once(self):
        with patch.object(browser_link, "is_running", side_effect=[False, True]), \
             patch.object(browser_link, "_claim_start", return_value=contextlib.nullcontext()), \
             patch.object(browser_link.webbrowser, "open") as opened, \
             patch.object(browser_link, "start_launcher") as started:
            browser_link.main()
        started.assert_called_once_with()
        opened.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows file locking")
    def test_a_second_click_while_it_starts_does_nothing(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(browser_link.tempfile, "gettempdir", return_value=folder), \
             patch.object(browser_link, "is_running", return_value=False), \
             patch.object(browser_link, "start_launcher") as started:
            with browser_link._claim_start():
                browser_link.main()
            started.assert_not_called()
            with browser_link._claim_start() as again:
                self.assertIsNotNone(again, "free again once the first click is done")

    def test_the_launcher_does_not_inherit_the_browsers_terminal(self):
        calls = []
        with patch.dict(os.environ, {"WT_SESSION": "x", "TERM_PROGRAM": "y", "KEPT": "z"}):
            browser_link.start_launcher(popen=lambda command, **options: calls.append((command, options)))
        command, options = calls[0]
        self.assertEqual(Path(command[-1]).name, "Start LensLedger.cmd")
        self.assertTrue(Path(command[-1]).is_file())
        self.assertNotIn("WT_SESSION", options["env"])
        self.assertNotIn("TERM_PROGRAM", options["env"])
        self.assertEqual(options["env"]["KEPT"], "z")

    def test_running_means_something_answers_on_the_port(self):
        with socket.create_server(("localhost", 0)) as server:
            port = server.getsockname()[1]
            self.assertTrue(browser_link.is_running(port))
        self.assertFalse(browser_link.is_running(port))


class TheSetting(unittest.TestCase):
    def test_it_is_on_by_default(self):
        from settings_config import DEFAULTS
        self.assertIs(DEFAULTS["startup"]["browser_link"], True)

    def test_only_the_copy_that_owns_the_link_changes_it(self):
        from photo_search import SearchHandler
        with patch.object(browser_link, "sync") as sync:
            SearchHandler.sync_browser_link({"startup": {}})
            sync.assert_not_called()
            with patch.object(SearchHandler, "owns_browser_link", True):
                SearchHandler.sync_browser_link({"startup": {}})
                sync.assert_called_once_with(True)
                SearchHandler.sync_browser_link({"startup": {"browser_link": False}})
                sync.assert_called_with(False)

    def test_a_registry_that_refuses_does_not_stop_lensledger(self):
        from photo_search import SearchHandler
        with patch.object(SearchHandler, "owns_browser_link", True), \
             patch.object(browser_link, "sync", side_effect=PermissionError("no")):
            SearchHandler.sync_browser_link({"startup": {}})


if __name__ == "__main__":
    unittest.main()
