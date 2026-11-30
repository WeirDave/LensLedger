"""The queue of photos whose changes are waiting to be written into them.

A change made in LensLedger adds the photo here, in the same transaction as the
change, and a background writer takes it once the photo has been left alone for
a few seconds. A photo holds one row however many changes it has had. The queue
is kept in the library database, so it survives a restart.

``tag_write_edits`` records what a write has to take out of a photo, or put
back, that the rest of the database no longer says: a name that was rejected,
renamed or merged away, and a star rating that was cleared. Those rows are kept
until a write carries them out, whichever button or writer does it.
"""

from __future__ import annotations

import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable, Iterable

from publish_failures import explain_failure

# How long a photo is left alone after its latest change.
QUIET_SECONDS = 5.0
# How long after each failed try a photo that may only be busy is tried again.
RETRY_DELAYS = (30.0, 120.0, 600.0)


# ---------------------------------------------------------------- the queue


def add(con: sqlite3.Connection, asset_ids: Iterable[int], now: float | None = None) -> dict[int, str]:
    """Queue these photos. Returns {asset id: token} for those not already queued.

    Only pictures are queued. A photo already waiting, or listed as not written,
    starts again from the beginning with its new change.
    """
    due = (time.time() if now is None else now) + QUIET_SECONDS
    fresh: dict[int, str] = {}
    for asset_id in dict.fromkeys(int(value) for value in asset_ids):
        asset = con.execute("SELECT media_type FROM assets WHERE id=?", (asset_id,)).fetchone()
        if not asset or asset[0] != "image":
            continue
        token = secrets.token_hex(8)
        if not con.execute("SELECT 1 FROM tag_write_queue WHERE asset_id=?", (asset_id,)).fetchone():
            fresh[asset_id] = token
        con.execute(
            """INSERT INTO tag_write_queue(asset_id,token,due_at,attempts,error) VALUES (?,?,?,0,'')
               ON CONFLICT(asset_id) DO UPDATE SET
                   token=excluded.token,due_at=excluded.due_at,attempts=0,error=''""",
            (asset_id, token, due),
        )
    return fresh


def token_for(con: sqlite3.Connection, asset_id: int) -> str:
    row = con.execute("SELECT token FROM tag_write_queue WHERE asset_id=?", (asset_id,)).fetchone()
    return row[0] if row else ""


def next_due(con: sqlite3.Connection, now: float) -> sqlite3.Row | None:
    return con.execute(
        """SELECT q.asset_id, q.token, q.attempts FROM tag_write_queue q
           JOIN assets a ON a.id=q.asset_id
           WHERE q.error='' AND q.due_at<=? AND a.in_review_bin=0
           ORDER BY q.due_at, q.asset_id LIMIT 1""", (now,),
    ).fetchone()


def seconds_until_next(con: sqlite3.Connection, now: float) -> float | None:
    """How long until a queued photo is due, or None when nothing is waiting."""
    row = con.execute(
        """SELECT MIN(q.due_at) FROM tag_write_queue q JOIN assets a ON a.id=q.asset_id
           WHERE q.error='' AND a.in_review_bin=0"""
    ).fetchone()
    return None if row[0] is None else max(0.0, row[0] - now)


def unchanged(con: sqlite3.Connection, asset_id: int, token: str) -> bool:
    """Whether the photo has had no further change since it was taken up."""
    return token_for(con, asset_id) in ("", token)


def finished(con: sqlite3.Connection, asset_id: int, token: str | None = None) -> None:
    """Take a written photo off the queue. With a token, only if it has had no
    further change since the write that carried that token began."""
    if token is None:
        con.execute("DELETE FROM tag_write_queue WHERE asset_id=?", (asset_id,))
    else:
        con.execute("DELETE FROM tag_write_queue WHERE asset_id=? AND token=?", (asset_id, token))


def may_pass(reason: str) -> bool:
    """Whether a failure is likely to clear by itself: something else had the
    photo or the catalog open."""
    text = (reason or "").casefold()
    if "database is locked" in text or "database is busy" in text:
        return True
    return explain_failure(reason, "")["kind"] == "file_in_use"


def failed(con: sqlite3.Connection, asset_id: int, token: str, reason: str,
           now: float | None = None) -> bool:
    """Record a failed try. Returns True when the photo will be tried again.

    Nothing is recorded if the photo has changed since the try began: the new
    change gets its own tries.
    """
    row = con.execute(
        "SELECT attempts FROM tag_write_queue WHERE asset_id=? AND token=?", (asset_id, token)
    ).fetchone()
    if not row:
        return False
    attempts = int(row[0])
    if may_pass(reason) and attempts < len(RETRY_DELAYS):
        due = (time.time() if now is None else now) + RETRY_DELAYS[attempts]
        con.execute("UPDATE tag_write_queue SET attempts=?, due_at=? WHERE asset_id=?",
                    (attempts + 1, due, asset_id))
        return True
    con.execute("UPDATE tag_write_queue SET attempts=?, error=? WHERE asset_id=?",
                (attempts + 1, reason or "the write failed", asset_id))
    return False


def note_failure(con: sqlite3.Connection, asset_id: int, reason: str) -> None:
    """A write made some other way failed for a photo that is queued."""
    con.execute("UPDATE tag_write_queue SET error=? WHERE asset_id=?",
                (reason or "the write failed", asset_id))


def counts(con: sqlite3.Connection) -> dict[str, int]:
    row = con.execute(
        """SELECT COALESCE(SUM(q.error=''),0), COALESCE(SUM(q.error<>''),0)
           FROM tag_write_queue q JOIN assets a ON a.id=q.asset_id WHERE a.in_review_bin=0"""
    ).fetchone()
    return {"waiting": int(row[0]), "failed": int(row[1])}


def failures(con: sqlite3.Connection, limit: int = 200) -> list[dict]:
    rows = con.execute(
        """SELECT q.asset_id, q.error, a.relative_path FROM tag_write_queue q
           JOIN assets a ON a.id=q.asset_id
           WHERE q.error<>'' AND a.in_review_bin=0 ORDER BY a.relative_path LIMIT ?""", (limit,),
    ).fetchall()
    return [{
        "asset_id": int(row["asset_id"]), "path": row["relative_path"], "error": row["error"],
        **explain_failure(row["error"], row["relative_path"]),
        **cut_off_state(con, int(row["asset_id"])),
    } for row in rows]


def cut_off_state(con: sqlite3.Connection, asset_id: int) -> dict:
    """What to add to a listed failure when an unfinished write is behind it:
    the person chooses what to keep, so Repair and the usual hints do not apply."""
    row = con.execute(
        """SELECT backup_path FROM metadata_publications
           WHERE asset_id=? AND completed_at IS NULL AND restored_at IS NULL
           ORDER BY id DESC LIMIT 1""", (asset_id,)
    ).fetchone()
    if not row:
        return {}
    return {"unfinished": True, "can_restore": Path(row[0]).is_file(),
            "hint": "", "repairable": False}


# ---------------------------------------------------- what a write has to undo


def set_name_edit(con: sqlite3.Connection, asset_id: int, name: str,
                  keyword: bool, person: bool) -> int:
    """Say whether the next write keeps `name` among the photo's keywords and
    among its people, where it is there only because the file carried it.
    Returns the row's id."""
    con.execute("DELETE FROM tag_write_edits WHERE asset_id=? AND kind='name' AND name=?",
                (asset_id, name))
    return int(con.execute(
        "INSERT INTO tag_write_edits(asset_id,kind,name,keyword,person) VALUES (?,'name',?,?,?)",
        (asset_id, name, int(keyword), int(person)),
    ).lastrowid)


def remove_name(con: sqlite3.Connection, asset_id: int, name: str) -> int:
    """Take `name` out of the photo's keywords and people at the next write."""
    return set_name_edit(con, asset_id, name, False, False)


def name_edit(con: sqlite3.Connection, asset_id: int, name: str) -> sqlite3.Row | None:
    return con.execute(
        "SELECT id,keyword,person FROM tag_write_edits WHERE asset_id=? AND kind='name' AND name=?",
        (asset_id, name),
    ).fetchone()


def drop_name_edit(con: sqlite3.Connection, asset_id: int, name: str) -> None:
    con.execute("DELETE FROM tag_write_edits WHERE asset_id=? AND kind='name' AND name=?",
                (asset_id, name))


def clear_rating(con: sqlite3.Connection, asset_id: int) -> None:
    """Take the star rating out of the photo at the next write."""
    con.execute("DELETE FROM tag_write_edits WHERE asset_id=? AND kind='rating'", (asset_id,))
    con.execute("INSERT INTO tag_write_edits(asset_id,kind) VALUES (?,'rating')", (asset_id,))


def keep_rating(con: sqlite3.Connection, asset_id: int) -> None:
    con.execute("DELETE FROM tag_write_edits WHERE asset_id=? AND kind='rating'", (asset_id,))


def edits(con: sqlite3.Connection, asset_id: int) -> list[sqlite3.Row]:
    return con.execute(
        "SELECT id,kind,name,keyword,person FROM tag_write_edits WHERE asset_id=? ORDER BY id",
        (asset_id,),
    ).fetchall()


def edits_done(con: sqlite3.Connection, edit_ids: Iterable[int]) -> None:
    """Forget edits a write has carried out. One replaced during the write has a
    new id, so it stays for the next."""
    con.executemany("DELETE FROM tag_write_edits WHERE id=?", [(int(value),) for value in edit_ids])


# ------------------------------------------------------------------ the thread


class TagWriter:
    """Calls `step` on one background thread, one photo per call.

    `step` writes at most one photo and returns how many seconds to wait before
    it is called again, or None to wait until woken. Waking never cuts the quiet
    period short: `step` decides from the queue what is due.
    """

    # The longest the thread sleeps. A wake can arrive before the change behind
    # it is committed, so this also bounds how late such a change is noticed.
    IDLE_SECONDS = QUIET_SECONDS

    def __init__(self, step: Callable[[], float | None]):
        self._step = step
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="LensLedger-tag-writer", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        self._wake.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    def stop(self, timeout: float = 180.0) -> None:
        """Let the photo being written finish, then end the thread."""
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            try:
                delay = self._step()
            except Exception as exc:  # one bad pass must not end automatic writing
                print(f"Automatic tag writing: {exc}", flush=True)
                delay = self.IDLE_SECONDS
            if delay is None or delay > self.IDLE_SECONDS:
                delay = self.IDLE_SECONDS
            if delay > 0:
                self._wake.wait(delay)
