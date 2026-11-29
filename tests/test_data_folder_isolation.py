from __future__ import annotations

import isolated_data  # noqa: F401
import ast
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


TESTS = Path(__file__).resolve().parent
SOURCE = TESTS.parent / "src"

# Logs a line and saves settings, with no redirection of its own.
UNREDIRECTED_WRITES = """
import isolated_data
import console_log
import settings_config
console_log.log("isolation check")
settings_config.save_settings(settings_config.load_settings())
"""


class TestTheRunStaysOutOfTheRealDataFolder(unittest.TestCase):
    """The tests once wrote their own lines into the real LensLedger log."""

    def test_every_test_module_imports_the_isolation(self):
        missing = []
        for path in sorted(TESTS.glob("test_*.py")):
            tree = ast.parse(path.read_bytes())
            imported = {
                alias.name
                for node in tree.body if isinstance(node, ast.Import)
                for alias in node.names
            }
            if "isolated_data" not in imported:
                missing.append(path.name)
        self.assertEqual(
            missing, [],
            "add `import isolated_data` at the top, or running the file can "
            "write into the real data folder",
        )

    def test_writes_with_no_redirection_of_their_own_miss_the_real_folder(self):
        """A fresh interpreter, with stand-ins for the real per-user folders."""
        with tempfile.TemporaryDirectory() as directory:
            stand_in = Path(directory) / "per-user"
            stand_in.mkdir()
            environment = {
                **os.environ,
                "LOCALAPPDATA": str(stand_in),
                "XDG_DATA_HOME": str(stand_in),
                # A data folder named in the shell must be overridden too.
                "LENSLEDGER_DATA_DIR": str(stand_in / "named-in-the-shell"),
                "PYTHONPATH": os.pathsep.join([str(TESTS), str(SOURCE)]),
            }
            completed = subprocess.run(
                [sys.executable, "-c", UNREDIRECTED_WRITES],
                env=environment, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=120,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("isolation check", completed.stdout)
            self.assertEqual([str(path) for path in stand_in.rglob("*")], [])


if __name__ == "__main__":
    unittest.main()
