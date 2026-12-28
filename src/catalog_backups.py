"""Verified copies of a library's catalog: made automatically, listed and restored.

The catalog holds what exists nowhere else -- people, faces, captions and
recognised text -- so a copy is taken before anything that could remove a lot of
it: the first start of a new version, a large removal by a scan, an import or a
restore, and once a day besides.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

from app_paths import database_backup_root
from product import APP_VERSION

BUSY_TIMEOUT_SECONDS = 30
DAILY_EVERY_SECONDS = 24 * 3600
# A copy carries this ending until it is complete and has passed its check.
PARTIAL = ".partial"
# An unfinished copy older than this was cut off, not still being written.
ABANDONED_AFTER_SECONDS = 3600
# How many of each automatic kind are kept for one library. Copies made by hand,
# or before a merge, are never removed here.
KEEP = {"daily": 7, "removal": 3, "import": 3, "restore": 3}
KIND_LABELS = {
    "daily": "Automatic",
    "removal": "Before a scan removed photos",
    "import": "Before an import",
    "restore": "Before restoring a backup",
    "": "Made by hand or before a merge",
}
_NAME = re.compile(
    r"-(?:(?P<kind>daily|removal|import|restore)-(?P<version>v[0-9.]+)-)?"
    r"(?P<stamp>\d{8}-\d{6}-\d{6})\.sqlite3$"
)


def _prefix(db_path: Path) -> str:
    """Two libraries can have databases of the same name, so an automatic copy
    also carries a fingerprint of where its database lives."""
    resolved = Path(db_path).resolve()
    where = hashlib.sha256(str(resolved).casefold().encode("utf-8")).hexdigest()[:8]
    return f"{resolved.stem}-{where}"


def _integrity(path: Path) -> str:
    con = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS)
    try:
        return str(con.execute("PRAGMA quick_check").fetchone()[0])
    finally:
        con.close()


def _copy_database(source: Path, destination: Path) -> None:
    """SQLite's online backup: the destination changes completely or not at all,
    and other connections to it see one state or the other."""
    reader = sqlite3.connect(source, timeout=BUSY_TIMEOUT_SECONDS)
    try:
        writer = sqlite3.connect(destination, timeout=BUSY_TIMEOUT_SECONDS)
        try:
            reader.backup(writer)
        finally:
            writer.close()
    finally:
        reader.close()


def create(db_path: Path, kind: str = "", spare: Path | None = None) -> Path:
    """A verified copy of the catalog. Copies of an automatic `kind` beyond the
    number kept are removed once the new one has passed its check."""
    source = Path(db_path).resolve()
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    name = f"{_prefix(source)}-{kind}-v{APP_VERSION}-{stamp}.sqlite3" if kind else f"{source.stem}-{stamp}.sqlite3"
    destination = (database_backup_root() / name).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.relative_to(database_backup_root().resolve())
    _remove_abandoned(source)
    # Closing the window ends LensLedger with no chance to tidy up, so a copy
    # only gets a backup's name once it is whole.
    partial = destination.with_name(destination.name + PARTIAL)
    try:
        _copy_database(source, partial)
        if _integrity(partial) != "ok":
            raise ValueError("database backup verification failed")
        partial.replace(destination)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    if kind:
        for old in _automatic(source, kind)[KEEP[kind]:]:
            if spare is None or old.resolve() != Path(spare).resolve():
                old.unlink(missing_ok=True)
    return destination


def _journal(path: Path) -> Path:
    return path.with_name(path.name + "-journal")


def _remove_abandoned(source: Path) -> None:
    """Delete copies of this database that were cut off part way.

    Versions before 1.69.9 gave a copy its final name from the start; one of
    those that was cut off still has SQLite's journal beside it.
    """
    oldest = time.time() - ABANDONED_AFTER_SECONDS
    for path in list(database_backup_root().glob(f"{source.stem}-*")):
        if not (path.name.endswith(PARTIAL)
                or (path.name.startswith(_prefix(source) + "-")
                    and path.name.endswith(".sqlite3") and _journal(path).exists())):
            continue
        try:
            if path.stat().st_mtime < oldest:
                path.unlink()
                _journal(path).unlink(missing_ok=True)
        except OSError:
            pass


def is_damaged(path: Path) -> bool:
    """True for a database SQLite cannot use. One that is only busy raises."""
    try:
        return _integrity(path) != "ok"
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        return True


def keep_current(db_path: Path, kind: str, spare: Path | None = None) -> str:
    """Back the live catalog up before it is replaced, and name the copy. A
    damaged catalog cannot be copied this way; replace_catalog sets it aside."""
    path = Path(db_path)
    if not path.is_file() or is_damaged(path):
        return ""
    return create(path, kind, spare=spare).name


def _automatic(db_path: Path, kind: str) -> list[Path]:
    """This library's automatic copies of one kind, newest first."""
    root = database_backup_root()
    if not root.is_dir():
        return []
    start = f"{_prefix(db_path)}-{kind}-"
    found = [(match["stamp"], path) for path in root.iterdir()
             if path.name.startswith(start) and (match := _NAME.search(path.name))
             and not _journal(path).exists()]
    return [path for _stamp, path in sorted(found, reverse=True)]


def ensure_recent(db_path: Path, on_start: Callable[[int], None] | None = None,
                  new_version_only: bool = False) -> Path | None:
    """Take the daily copy if one is due: none from this version in the last day.

    So the first start of a new version copies the catalog before that version
    changes anything in it. A library with no photos recorded is not copied.
    `on_start` is called with the database's size in bytes before copying.
    With `new_version_only`, a copy that is due only because a day has passed
    is left for later.
    """
    source = Path(db_path)
    if not source.is_file() or not _photo_count(source):
        return None
    for copy in _automatic(source, "daily")[:1]:
        match = _NAME.search(copy.name)
        made = dt.datetime.strptime(match["stamp"], "%Y%m%d-%H%M%S-%f")
        recent = (dt.datetime.now() - made).total_seconds() < DAILY_EVERY_SECONDS
        if match["version"] == f"v{APP_VERSION}" and (recent or new_version_only):
            return None
    if on_start:
        on_start(source.stat().st_size)
    return create(source, "daily")


def _photo_count(path: Path) -> int:
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=BUSY_TIMEOUT_SECONDS)
        try:
            return int(con.execute("SELECT COUNT(*) FROM assets").fetchone()[0])
        finally:
            con.close()
    except sqlite3.Error:
        return 0


def _belongs_to(copy: Path, library_root: Path) -> bool:
    """Whether the copy's photos live in this library."""
    prefix = os.path.normcase(str(Path(library_root).resolve())) + os.sep
    try:
        con = sqlite3.connect(f"{copy.resolve().as_uri()}?mode=ro", uri=True)
        try:
            rows = con.execute("SELECT path FROM assets WHERE in_review_bin=0 LIMIT 20").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return False
    return any(os.path.normcase(row[0]).startswith(prefix) for row in rows)


def listing(db_path: Path, library_root: Path) -> list[dict]:
    """The copies that can be restored into this library, newest first."""
    root = database_backup_root()
    if not root.is_dir():
        return []
    own = _prefix(db_path)
    by_hand = re.compile(re.escape(Path(db_path).stem) + r"-\d{8}-\d{6}-\d{6}\.sqlite3$")
    found = []
    for path in root.iterdir():
        match = _NAME.search(path.name)
        if not match or not path.is_file() or _journal(path).exists():
            continue
        if match["kind"]:
            if not path.name.startswith(own + "-"):
                continue
        elif not by_hand.fullmatch(path.name):
            continue
        if not _belongs_to(path, library_root):
            continue
        made = dt.datetime.strptime(match["stamp"], "%Y%m%d-%H%M%S-%f")
        found.append({
            "name": path.name,
            "made": made.isoformat(timespec="seconds"),
            "kind": KIND_LABELS[match["kind"] or ""],
            "photos": _photo_count(path),
            "bytes": path.stat().st_size,
        })
    return sorted(found, key=lambda item: item["made"], reverse=True)


def replace_catalog(db_path: Path, source: Path) -> None:
    """Make the live catalog hold exactly what `source` holds.

    Writes still waiting to go into photos are dropped from the result: they
    belong to the moment the copy was made, not to the photos as they are now.
    """
    if _integrity(source) != "ok":
        raise ValueError("that copy of the database is damaged and was not used")
    live = Path(db_path)
    if live.is_file() and is_damaged(live):
        # Kept beside the new one, in case anything can be recovered from it.
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        for suffix in ("", "-wal", "-shm"):
            part = live.with_name(live.name + suffix)
            if part.exists():
                part.replace(live.with_name(f"{live.name}.damaged-{stamp}{suffix}"))
    _copy_database(source, live)
    con = sqlite3.connect(db_path, timeout=BUSY_TIMEOUT_SECONDS)
    try:
        with con:
            tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in ("tag_write_queue", "tag_write_edits"):
                if table in tables:
                    con.execute(f"DELETE FROM {table}")
            if any(row[1] == "caption_state"
                   for row in con.execute("PRAGMA table_info(text_data)")):
                con.execute("UPDATE text_data SET caption_state=2 WHERE caption_state=1")
    finally:
        con.close()
