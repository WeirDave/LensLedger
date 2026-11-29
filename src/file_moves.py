"""Files on their way between a library and the Review Bin, written down first.

A move is two steps -- the file, then the catalog -- and LensLedger can be
closed between them. Each move is noted on disk before it starts and crossed
off once the catalog holds it, so one cut off part way can be undone.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from pathlib import Path

from app_paths import data_root


def _journal(db_path) -> Path:
    key = hashlib.sha256(str(Path(db_path).resolve()).casefold().encode("utf-8")).hexdigest()[:16]
    return data_root() / "File Moves" / f"{key}.jsonl"


def pending(db_path) -> list[dict]:
    """The moves noted for this catalog and not yet crossed off."""
    try:
        lines = _journal(db_path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    moves = []
    for line in lines:
        try:
            entry = json.loads(line)
            moves.append({"from": str(entry["from"]), "to": str(entry["to"])})
        except (ValueError, KeyError, TypeError):
            continue  # a line cut off while it was being written: nothing had moved
    return moves


def note(db_path, source: Path, destination: Path) -> None:
    """Write a move down, on disk, before the file is touched."""
    journal = _journal(db_path)
    journal.parent.mkdir(parents=True, exist_ok=True)
    with journal.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"from": str(source), "to": str(destination)}) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _rewrite(db_path, moves: list[dict]) -> None:
    journal = _journal(db_path)
    if not moves:
        journal.unlink(missing_ok=True)
        return
    temporary = journal.with_suffix(".tmp")
    temporary.write_text("".join(json.dumps(entry) + "\n" for entry in moves), encoding="utf-8")
    os.replace(temporary, journal)


def done(db_path, destinations) -> None:
    """Cross off moves that are finished, or were undone."""
    finished = {str(destination) for destination in destinations}
    if finished:
        _rewrite(db_path, [entry for entry in pending(db_path) if entry["to"] not in finished])


def settle(db_path) -> list[str]:
    """Undo every noted move the catalog never recorded, and say what was done.

    Nothing is ever deleted or overwritten. The caller makes sure no move is in
    progress.
    """
    moves = pending(db_path)
    if not moves or not Path(db_path).is_file():
        return []
    report: list[str] = []
    unsettled: list[dict] = []
    con = sqlite3.connect(db_path, timeout=30)
    try:
        for entry in moves:
            source, destination = Path(entry["from"]), Path(entry["to"])
            recorded = con.execute("SELECT 1 FROM assets WHERE path=?", (str(destination),)).fetchone()
            if recorded or not destination.exists():
                continue
            if source.exists():
                report.append(f"{destination} was left in place, because a file is at {source}")
                continue
            try:
                source.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(destination), str(source))
            except OSError as exc:
                unsettled.append(entry)
                report.append(f"{destination} could not be put back at {source}: {exc}")
            else:
                report.append(f"a move cut off part way was undone; the photo is back at {source}")
    finally:
        con.close()
    _rewrite(db_path, unsettled)
    return report
