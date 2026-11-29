"""Keeps the tests out of the real LensLedger data folder.

Every test module imports this. It points the data folder, and the per-user
folder it is derived from when there is no override, at a temporary directory
that is removed when the run ends. A test can still choose its own folder; one
that does not writes here instead of into the real settings, library state or
log. It is imported by each module, not once for the run, so that running a
single test file is covered too.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path


ROOT = Path(tempfile.mkdtemp(prefix="lensledger-tests-")).resolve()
DATA_DIR = ROOT / "data"

# Set unconditionally: a data folder already named in the shell is a real one.
os.environ["LENSLEDGER_DATA_DIR"] = str(DATA_DIR)
# The fallbacks as well, for a test that clears the override, and for the
# managed install folder, which is found the same way.
os.environ["LOCALAPPDATA"] = str(ROOT / "local")
os.environ["XDG_DATA_HOME"] = str(ROOT / "share")


def _remove() -> None:
    console_log = sys.modules.get("console_log")
    if console_log is not None:
        console_log.shutdown()  # Windows cannot delete the log while it is open.
    shutil.rmtree(ROOT, ignore_errors=True)


atexit.register(_remove)
