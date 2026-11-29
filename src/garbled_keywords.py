"""Find keywords that are garbled copies of another name on the same photo.

Versions of LensLedger before 1.57.1 could read UTF-8 text in a photo as
Windows-1252 and write that reading back beside the original, once more on each
later write: "Zoë" gained "ZoÃ«", then "ZoÃƒÂ«". Only a value that is exactly
such a form of another keyword or person name on the same photo counts as one.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Callable, Iterable

# The three fields the garbled copies were written to.
KEYWORD_FIELDS = ("XMP-dc:Subject", "IPTC:Keywords", "XMP-microsoft:LastKeywordXMP")
PEOPLE_FIELD = "XMP-iptcExt:PersonInImage"

# Windows-1252 leaves five bytes undefined. They were read as the character of
# the same number.
_AS_CP1252 = [bytes([byte]).decode("cp1252", errors="ignore") or chr(byte) for byte in range(256)]

# A misread letter outside ASCII starts with the reading of a UTF-8 lead byte,
# followed by the reading of a continuation byte, unless trimming took that off.
_LOOKS_MISREAD = re.compile(
    "[Â-ô](?:[" + re.escape("".join(_AS_CP1252[0x80:0xC0])) + "]|$)"
)

_QUERY_BATCH = 500


def _misread(text: str) -> str:
    return "".join(_AS_CP1252[byte] for byte in text.encode("utf-8", errors="replace"))


def garbled_forms(name: str, limit: int) -> set[str]:
    """Every form of `name` after one or more misreadings, no longer than `limit`.

    The faulty write also trimmed the ends of each value, which takes off the
    no-break space that a misread "à" ends in, so each step is followed both as
    it comes out and trimmed.
    """
    forms: set[str] = set()
    latest = set() if name.isascii() else {name}
    # A step never makes a value shorter, so the limit ends the loop.
    while latest:
        step: set[str] = set()
        for text in latest:
            misread = _misread(text)
            for form in (misread, misread.strip()):
                if len(form) <= limit and form != name and form not in forms:
                    step.add(form)
        forms |= step
        latest = step
    return forms


def find_garbled(keywords: Iterable[str], people: Iterable[str] = (),
                 key: Callable[[str], str] = str) -> dict[str, str]:
    """{garbled keyword: the name on the same photo it is a copy of}.

    `people` are names a keyword may be a copy of; none of them is ever
    reported. The name given as the original is one that is not itself a copy,
    so every keyword reported leaves it in place. `key` says which values count
    as the same, exactly as spelled by default.
    """
    keywords = list(dict.fromkeys(keywords))
    candidates: dict[str, list[str]] = {}
    for keyword in keywords:
        if not keyword.isascii():
            candidates.setdefault(key(keyword), []).append(keyword)
    if not candidates:
        return {}
    limit = max(len(keyword) for keyword in keywords)
    sources: dict[str, list[str]] = {}
    for name in dict.fromkeys([*keywords, *people]):
        trimmed = name.strip()
        for form in garbled_forms(trimmed, limit):
            if key(form) == key(trimmed):
                continue
            for keyword in candidates.get(key(form), ()):
                if keyword != name:
                    sources.setdefault(keyword, []).append(name)
    found: dict[str, str] = {}
    for keyword in keywords:
        original = next((name for name in sources.get(keyword, ()) if name not in sources), None)
        if original is not None:
            found[keyword] = original
    return found


def candidate_assets(con: sqlite3.Connection) -> list[int]:
    """Photos whose embedded tags in the database look as if they hold a
    garbled copy, in path order.

    The database keeps one spelling of names that differ only in capitals, so
    this compares without regard to them. Only the photo itself settles it.
    """
    suspects = [row[0] for row in con.execute("SELECT id, name FROM tags")
                if _LOOKS_MISREAD.search(row[1])]
    holders: set[int] = set()
    for start in range(0, len(suspects), _QUERY_BATCH):
        batch = suspects[start:start + _QUERY_BATCH]
        holders.update(row[0] for row in con.execute(
            f"""SELECT at.asset_id FROM asset_tags at JOIN assets a ON a.id=at.asset_id
                WHERE a.in_review_bin=0 AND at.source='embedded_xmp'
                      AND at.tag_id IN ({",".join("?" * len(batch))})""", batch))
    found: list[tuple[str, int]] = []
    ordered = sorted(holders)
    for start in range(0, len(ordered), _QUERY_BATCH):
        batch = ordered[start:start + _QUERY_BATCH]
        tags: dict[int, tuple[str, list[str], list[str]]] = {}
        for asset_id, path, source, name in con.execute(
                f"""SELECT a.id, a.relative_path, at.source, t.name FROM asset_tags at
                    JOIN assets a ON a.id=at.asset_id JOIN tags t ON t.id=at.tag_id
                    WHERE at.source IN ('embedded_xmp','embedded_people')
                          AND at.asset_id IN ({",".join("?" * len(batch))})""", batch):
            entry = tags.setdefault(asset_id, (path, [], []))
            entry[1 if source == "embedded_xmp" else 2].append(name)
        found.extend((path, asset_id) for asset_id, (path, keywords, people) in tags.items()
                     if find_garbled(keywords, people, key=str.casefold))
    return [asset_id for _path, asset_id in sorted(found)]
