#!/usr/bin/env python3
"""Incremental indexer for the organized photo library.

The index database is separate from the media. Scan results (tags, people,
OCR text) can optionally be written back to photo XMP/IPTC metadata via
the publish system in photo_search.py, either embedded in the file or as
XMP sidecar files.
"""

from __future__ import annotations

import argparse
import array
import concurrent.futures
import csv
import datetime as dt
import hashlib
import html
import os
import re
import sqlite3
import subprocess
import sys
import time
from itertools import chain
from pathlib import Path
from typing import Callable, Iterable, NamedTuple

from PIL import ExifTags, Image, ImageOps

from media_dates import raw_date, video_dates
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

import catalog_backups
from app_paths import libraries_root
from console_log import log as console_log
from generate_historical_folder_tags import infer_tags
from product import APP_NAME, APP_VERSION


MEDIA_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".heic", ".heif",
    ".mp4", ".mov", ".avi", ".wmv", ".mpg", ".mpeg", ".mkv",
    ".dng", ".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2", ".raf",
}
RAW_EXTENSIONS = {".dng", ".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2", ".raf"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".wmv", ".mpg", ".mpeg", ".mkv"}
IMAGE_EXTENSIONS = MEDIA_EXTENSIONS - VIDEO_EXTENSIONS - RAW_EXTENSIONS
SCHEMA_VERSION = 33
# text_data.caption_state: whether the caption is a description saved in
# LensLedger, and whether it has reached the photo. 0 is neither.
DESCRIPTION_WAITING = 1
DESCRIPTION_WRITTEN = 2
# A database numbered below this has its search table rewritten when it is
# opened. Versions before 29 let SQLite choose each row's rowid, which has to be
# the photo's id so that one row can be found without reading the whole table.
# Versions before 31 left automatic tags out of the table.
SEARCH_REWRITE_VERSION = 31
SQLITE_BUSY_TIMEOUT_MS = 30_000
# Photos removed from the index in one transaction. The pause between two
# transactions lets work that is waiting to write get its turn: SQLite does not
# queue writers, and retries at intervals of up to a tenth of a second.
REMOVAL_BATCH = 500
# The longest a scan holds changes before saving them, so that anything else
# waiting to write gets its turn.
SCAN_SAVE_SECONDS = 2.0
# A scan about to remove at least this many photos backs the catalog up first.
LARGE_REMOVAL = 20
REMOVAL_PAUSE_SECONDS = 0.1
# New and changed photos a scan reads between two saves.
SCAN_SAVE_EVERY = 500
SKIP_DIRECTORIES = {"!LensLedger", "_FaceData", "_PhotoIndex"}
# An opening tag is matched on its own and its closing tag is looked for after
# it. Matching both in one lazy pattern rescans to the end of the data for every
# opening tag that never closes, which a damaged or crafted file turns into a
# scan that takes minutes. [^<>] keeps each opening tag from running on past
# the next tag, so the whole search stays linear.
XMP_SUBJECT_OPEN_RE = re.compile(rb"<dc:subject\b[^<>]{0,1024}(?<!/)>", re.IGNORECASE)
XMP_LAST_KEYWORD_OPEN_RE = re.compile(rb"<([\w.-]+):LastKeywordXMP\b[^<>]{0,1024}(?<!/)>", re.IGNORECASE)
XMP_PERSON_OPEN_RE = re.compile(rb"<([\w.-]+):PersonInImage\b[^<>]{0,1024}(?<!/)>", re.IGNORECASE)
XMP_SUBJECT_CLOSE = rb"</dc:subject>"
XMP_LAST_KEYWORD_CLOSE = rb"</%s:LastKeywordXMP>"
XMP_PERSON_CLOSE = rb"</%s:PersonInImage>"
XMP_PACKET_START = b"<x:xmpmeta"
XMP_PACKET_END = b"</x:xmpmeta>"
XMP_PACKET_LIMIT = 16 * 1024 * 1024
XMP_READ_CHUNK = 1024 * 1024
EMBEDDED_TAG_EXTENSIONS = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".webp", ".tif", ".tiff"}
# Raised whenever extract_embedded_tags learns to read another field, so the
# next scan re-reads unchanged files once instead of trusting what an older
# reader stored for them. 4: the star rating.
EMBEDDED_TAGS_VERSION = 4
RDF_ITEM_OPEN_RE = re.compile(rb"<rdf:li\b[^<>]{0,1024}>", re.IGNORECASE)
RDF_ITEM_CLOSE_RE = re.compile(rb"</rdf:li>", re.IGNORECASE)
DATE_RE = re.compile(r"(?P<year>19\d{2}|20\d{2})[-_](?P<month>\d{2})[-_](?P<day>\d{2})")
# Phones and cameras name files IMG_20240101_123456, PXL_20240101_..., or
# 20240101_123456. The digit guards stop it matching inside a longer number.
COMPACT_DATE_RE = re.compile(r"(?<!\d)(?P<year>19\d{2}|20\d{2})(?P<month>\d{2})(?P<day>\d{2})(?!\d)")
EXIF_DATE_RE = re.compile(r"^\s*(?P<year>\d{4})[:-](?P<month>\d{2})[:-](?P<day>\d{2})")
# Raised whenever capture_date learns another source, so the next scan
# re-reads the date of unchanged files once.
CAPTURE_DATE_VERSION = 3
# Raised whenever the visual hash changes, so unchanged photos are re-hashed once.
VISUAL_HASH_VERSION = 1
# Raised whenever the camera, size and shape details read from a photo change,
# so unchanged photos are read once more.
FACETS_VERSION = 1


# Searching by asset_id reads every row: write and delete rows by rowid, which
# holds the same number.
SEARCH_TABLE = """
CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
    asset_id UNINDEXED,
    path,
    folder,
    tags,
    ocr_text,
    caption,
    tokenize='unicode61 remove_diacritics 2'
);
"""

# Writes the search row of every photo, or of those a WHERE added to it selects.
INSERT_SEARCH_ROWS = """
INSERT INTO search_fts(rowid, asset_id, path, folder, tags, ocr_text, caption)
SELECT a.id, a.id, a.relative_path, a.folder,
       COALESCE((
           SELECT GROUP_CONCAT(name, ',') FROM (
               SELECT DISTINCT t.name
               FROM asset_tags at JOIN tags t ON t.id=at.tag_id
               WHERE at.asset_id=a.id AND NOT EXISTS (
                   SELECT 1 FROM asset_tag_exclusions e
                   WHERE e.relative_path=a.relative_path AND e.tag=t.name
               )
               ORDER BY t.name
           )
       ), ''),
       COALESCE(x.ocr_text, ''),
       COALESCE(x.caption, '')
FROM assets a
LEFT JOIN text_data x ON x.asset_id = a.id
"""

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    relative_path TEXT NOT NULL UNIQUE,
    folder TEXT NOT NULL,
    filename TEXT NOT NULL,
    extension TEXT NOT NULL,
    media_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    metadata_scanned INTEGER NOT NULL DEFAULT 0,
    location_scanned INTEGER NOT NULL DEFAULT 0,
    face_scanned INTEGER NOT NULL DEFAULT 0,
    face_scan_error TEXT NOT NULL DEFAULT '',
    scan_error TEXT NOT NULL DEFAULT '',
    semantic_error TEXT NOT NULL DEFAULT '',
    in_review_bin INTEGER NOT NULL DEFAULT 0,
    gps_latitude REAL,
    gps_longitude REAL,
    capture_date TEXT,
    indexed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assets_filename ON assets(filename);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE IF NOT EXISTS asset_tags (
    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    confidence REAL,
    PRIMARY KEY (asset_id, tag_id, source)
);

CREATE TABLE IF NOT EXISTS text_data (
    asset_id INTEGER PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
    ocr_text TEXT NOT NULL DEFAULT '',
    ocr_scanned INTEGER NOT NULL DEFAULT 0,
    ocr_error TEXT NOT NULL DEFAULT '',
    caption TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    caption_state INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS folder_tags (
    folder TEXT NOT NULL,
    tag TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY (folder, tag)
);

-- Tags taken off a folder, so a later scan does not read them out of the
-- folder's name and put them back.
CREATE TABLE IF NOT EXISTS folder_tag_removals (
    folder TEXT NOT NULL,
    tag TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY (folder, tag)
);

CREATE TABLE IF NOT EXISTS asset_annotations (
    relative_path TEXT PRIMARY KEY,
    subject TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT ''
);

-- in_keywords and in_people say where the photo file carried a tag when it was
-- hidden, so showing it again can put it back after a write has taken it out.
CREATE TABLE IF NOT EXISTS asset_tag_exclusions (
    relative_path TEXT NOT NULL,
    tag TEXT NOT NULL COLLATE NOCASE,
    in_keywords INTEGER NOT NULL DEFAULT 0,
    in_people INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (relative_path, tag)
);

CREATE TABLE IF NOT EXISTS asset_ratings (
    relative_path TEXT PRIMARY KEY,
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    updated_at TEXT NOT NULL
);

-- The rating the photo file held the last time LensLedger read or wrote it
-- (0 = none), so a later scan can tell which side has changed since.
CREATE TABLE IF NOT EXISTS asset_rating_sync (
    relative_path TEXT PRIMARY KEY,
    file_rating INTEGER NOT NULL CHECK (file_rating BETWEEN 0 AND 5),
    synced_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_bin (
    id INTEGER PRIMARY KEY,
    asset_id INTEGER REFERENCES assets(id) ON DELETE SET NULL,
    original_path TEXT NOT NULL,
    original_relative_path TEXT NOT NULL,
    review_path TEXT NOT NULL UNIQUE,
    moved_at TEXT NOT NULL,
    restored_at TEXT
);

CREATE TABLE IF NOT EXISTS metadata_publications (
    id INTEGER PRIMARY KEY,
    asset_id INTEGER REFERENCES assets(id) ON DELETE SET NULL,
    relative_path TEXT NOT NULL,
    backup_path TEXT NOT NULL UNIQUE,
    before_json TEXT NOT NULL,
    after_json TEXT NOT NULL,
    operation TEXT NOT NULL DEFAULT 'full',
    review_action_id INTEGER,
    published_at TEXT NOT NULL,
    completed_at TEXT,
    restored_at TEXT,
    written_digest TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS face_embeddings (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    source_face_id INTEGER NOT NULL,
    asset_id INTEGER REFERENCES assets(id) ON DELETE SET NULL,
    relative_path TEXT NOT NULL,
    gender_marker TEXT,
    dimensions INTEGER NOT NULL,
    embedding_f32 BLOB NOT NULL,
    box_left REAL,
    box_top REAL,
    box_right REAL,
    box_bottom REAL,
    localization_similarity REAL,
    localized_at TEXT,
    skipped_at TEXT,
    UNIQUE (source, source_face_id)
);
-- Deleting an asset cascades into these tables; without an index on
-- asset_id every deleted photo scans the whole table.
CREATE INDEX IF NOT EXISTS idx_face_embeddings_asset ON face_embeddings(asset_id);

-- The full-file hash of photos that share a quick fingerprint, kept with the
-- size and modification time it was computed for, so exact-duplicate checks
-- never read a photo twice.
CREATE TABLE IF NOT EXISTS saved_searches (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    query_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS asset_full_hashes (
    asset_id INTEGER PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
    size_bytes INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    sha256 TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_metadata_publications_asset ON metadata_publications(asset_id);
-- Read at every start, to find writes that were cut off among all ever made.
CREATE INDEX IF NOT EXISTS idx_metadata_publications_unfinished
    ON metadata_publications(asset_id, relative_path)
    WHERE completed_at IS NULL AND restored_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_review_bin_asset ON review_bin(asset_id);

CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE IF NOT EXISTS person_aliases (
    id INTEGER PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    alias TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE INDEX IF NOT EXISTS idx_person_aliases_person ON person_aliases(person_id);

CREATE TABLE IF NOT EXISTS person_groups (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE IF NOT EXISTS person_group_members (
    group_id INTEGER NOT NULL REFERENCES person_groups(id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, person_id)
);
CREATE INDEX IF NOT EXISTS idx_person_group_members_person ON person_group_members(person_id);

CREATE TABLE IF NOT EXISTS asset_people (
    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    state TEXT NOT NULL CHECK (state IN ('suggested','confirmed','rejected')),
    confidence REAL,
    face_id INTEGER REFERENCES face_embeddings(id) ON DELETE SET NULL,
    source TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (asset_id, person_id)
);

CREATE INDEX IF NOT EXISTS idx_asset_people_state ON asset_people(asset_id, state);

CREATE TABLE IF NOT EXISTS person_face_profiles (
    person_id INTEGER PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE,
    dimensions INTEGER NOT NULL,
    centroid_f32 BLOB NOT NULL,
    training_face_ids_json TEXT NOT NULL,
    training_assets INTEGER NOT NULL,
    cohesion REAL NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS semantic_embeddings (
    asset_id INTEGER PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    embedding_f32 BLOB NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_semantic_embeddings_model ON semantic_embeddings(model);

-- Meaning-search vectors for the head-and-shoulders crop of each detected face,
-- so a small detail such as a beard can be matched even when the face fills a
-- tiny part of the photo.
CREATE TABLE IF NOT EXISTS face_semantic_embeddings (
    face_id INTEGER PRIMARY KEY REFERENCES face_embeddings(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    embedding_f32 BLOB NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS people_review_actions (
    id INTEGER PRIMARY KEY,
    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    action TEXT NOT NULL CHECK (action IN ('confirmed','rejected','corrected')),
    previous_json TEXT NOT NULL,
    corrected_person_id INTEGER REFERENCES people(id) ON DELETE SET NULL,
    corrected_previous_json TEXT,
    created_at TEXT NOT NULL,
    undone_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_people_review_actions_active ON people_review_actions(id, undone_at);
CREATE INDEX IF NOT EXISTS idx_people_review_actions_asset ON people_review_actions(asset_id);

CREATE TABLE IF NOT EXISTS person_review_deferrals (
    person_id INTEGER PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE,
    deferred_at TEXT NOT NULL,
    deferred_until TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS person_duplicate_dismissals (
    person_low INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    person_high INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    dismissed_at TEXT NOT NULL,
    PRIMARY KEY (person_low, person_high)
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    scanned INTEGER NOT NULL DEFAULT 0,
    changed INTEGER NOT NULL DEFAULT 0,
    unchanged INTEGER NOT NULL DEFAULT 0,
    removed INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0,
    cancelled INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS library_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Photos whose changes are waiting to be written into them, and what such a
-- write has to take out or put back (see tag_queue).
CREATE TABLE IF NOT EXISTS tag_write_queue (
    asset_id INTEGER PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
    token TEXT NOT NULL,
    due_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS tag_write_edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('name','rating')),
    name TEXT NOT NULL DEFAULT '' COLLATE NOCASE,
    keyword INTEGER NOT NULL DEFAULT 0,
    person INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_tag_write_edits_asset ON tag_write_edits(asset_id);
""" + SEARCH_TABLE


class LensLedgerConnection(sqlite3.Connection):
    """A SQLite connection whose context manager also releases the file handle."""

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


CONTENT_HASH_BLOCK = 8192


def content_hash(path: Path) -> str:
    """Fast content fingerprint: SHA-256 of the first 8 KB + file size."""
    try:
        size = path.stat().st_size
        h = hashlib.sha256()
        with open(path, "rb") as f:
            h.update(f.read(CONTENT_HASH_BLOCK))
        h.update(size.to_bytes(8, "little"))
        return h.hexdigest()[:24]
    except OSError:
        return ""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(
        db_path,
        timeout=SQLITE_BUSY_TIMEOUT_MS / 1_000,
        factory=LensLedgerConnection,
    )
    try:
        return _configure_connection(con)
    except Exception:
        con.close()
        raise


_broken_stream_cleared = False

def _configure_connection(con: sqlite3.Connection) -> sqlite3.Connection:
    global _broken_stream_cleared
    con.row_factory = sqlite3.Row
    con.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
    con.executescript(SCHEMA)
    columns = {row[1] for row in con.execute("PRAGMA table_info(assets)")}
    if "metadata_scanned" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN metadata_scanned INTEGER NOT NULL DEFAULT 0")
    if "in_review_bin" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN in_review_bin INTEGER NOT NULL DEFAULT 0")
    if "location_scanned" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN location_scanned INTEGER NOT NULL DEFAULT 0")
    if "gps_latitude" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN gps_latitude REAL")
    if "gps_longitude" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN gps_longitude REAL")
    if "tags_written" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN tags_written TEXT")
    if "face_scanned" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN face_scanned INTEGER NOT NULL DEFAULT 0")
        con.execute(
            "UPDATE assets SET face_scanned=1 WHERE id IN (SELECT DISTINCT asset_id FROM face_embeddings WHERE asset_id IS NOT NULL)"
        )
    if "face_scan_error" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN face_scan_error TEXT NOT NULL DEFAULT ''")
    if "scan_error" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN scan_error TEXT NOT NULL DEFAULT ''")
    if "semantic_error" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN semantic_error TEXT NOT NULL DEFAULT ''")
    people_columns = {row[1] for row in con.execute("PRAGMA table_info(asset_people)")}
    if "face_id" not in people_columns:
        con.execute("ALTER TABLE asset_people ADD COLUMN face_id INTEGER REFERENCES face_embeddings(id) ON DELETE SET NULL")
    if "published_at" not in people_columns:
        con.execute("ALTER TABLE asset_people ADD COLUMN published_at TEXT")
        con.execute("UPDATE asset_people SET published_at = updated_at WHERE state = 'confirmed'")
    face_columns = {row[1] for row in con.execute("PRAGMA table_info(face_embeddings)")}
    for name in ("box_left", "box_top", "box_right", "box_bottom", "localization_similarity"):
        if name not in face_columns:
            con.execute(f"ALTER TABLE face_embeddings ADD COLUMN {name} REAL")
    if "localized_at" not in face_columns:
        con.execute("ALTER TABLE face_embeddings ADD COLUMN localized_at TEXT")
    if "ignored_at" not in face_columns:
        con.execute("ALTER TABLE face_embeddings ADD COLUMN ignored_at TEXT")
    if "unknown_at" not in face_columns:
        con.execute("ALTER TABLE face_embeddings ADD COLUMN unknown_at TEXT")
    if "person_id" not in face_columns:
        con.execute("ALTER TABLE face_embeddings ADD COLUMN person_id INTEGER REFERENCES people(id) ON DELETE SET NULL")
        con.execute("""UPDATE face_embeddings SET person_id = (
            SELECT ap.person_id FROM asset_people ap
            WHERE ap.face_id = face_embeddings.id AND ap.state IN ('confirmed','suggested')
        ) WHERE EXISTS (
            SELECT 1 FROM asset_people ap
            WHERE ap.face_id = face_embeddings.id AND ap.state IN ('confirmed','suggested')
        )""")
    if "skipped_at" not in face_columns:
        con.execute("ALTER TABLE face_embeddings ADD COLUMN skipped_at TEXT")
    person_columns = {row[1] for row in con.execute("PRAGMA table_info(people)")}
    if "card_asset_id" not in person_columns:
        con.execute("ALTER TABLE people ADD COLUMN card_asset_id INTEGER REFERENCES assets(id) ON DELETE SET NULL")
    exclusion_columns = {row[1] for row in con.execute("PRAGMA table_info(asset_tag_exclusions)")}
    for name in ("in_keywords", "in_people"):
        if name not in exclusion_columns:
            con.execute(f"ALTER TABLE asset_tag_exclusions ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0")
    review_action_columns = {row[1] for row in con.execute("PRAGMA table_info(people_review_actions)")}
    if "face_disposition" not in review_action_columns:
        con.execute("ALTER TABLE people_review_actions ADD COLUMN face_disposition TEXT")
    publication_columns = {row[1] for row in con.execute("PRAGMA table_info(metadata_publications)")}
    if "operation" not in publication_columns:
        con.execute("ALTER TABLE metadata_publications ADD COLUMN operation TEXT NOT NULL DEFAULT 'full'")
    if "review_action_id" not in publication_columns:
        con.execute("ALTER TABLE metadata_publications ADD COLUMN review_action_id INTEGER")
    run_columns = {row[1] for row in con.execute("PRAGMA table_info(runs)")}
    if "cancelled" not in run_columns:
        con.execute("ALTER TABLE runs ADD COLUMN cancelled INTEGER NOT NULL DEFAULT 0")
    text_columns = {row[1] for row in con.execute("PRAGMA table_info(text_data)")}
    if "ocr_scanned" not in text_columns:
        con.execute("ALTER TABLE text_data ADD COLUMN ocr_scanned INTEGER NOT NULL DEFAULT 0")
        con.execute("UPDATE text_data SET ocr_scanned=1 WHERE ocr_text<>''")
    if "ocr_error" not in text_columns:
        con.execute("ALTER TABLE text_data ADD COLUMN ocr_error TEXT NOT NULL DEFAULT ''")
    if "caption_state" not in text_columns:
        con.execute("ALTER TABLE text_data ADD COLUMN caption_state INTEGER NOT NULL DEFAULT 0")
    if "content_hash" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''")
    if "tags_scanned" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN tags_scanned INTEGER NOT NULL DEFAULT 0")
    if "date_scanned" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN date_scanned INTEGER NOT NULL DEFAULT 0")
    if "visual_hash" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN visual_hash TEXT NOT NULL DEFAULT ''")
    if "visual_scanned" not in columns:
        con.execute("ALTER TABLE assets ADD COLUMN visual_scanned INTEGER NOT NULL DEFAULT 0")
    for name, kind in (("camera_make", "TEXT NOT NULL DEFAULT ''"), ("camera_model", "TEXT NOT NULL DEFAULT ''"),
                       ("width", "INTEGER NOT NULL DEFAULT 0"), ("height", "INTEGER NOT NULL DEFAULT 0"),
                       ("facets_scanned", "INTEGER NOT NULL DEFAULT 0")):
        if name not in columns:
            con.execute(f"ALTER TABLE assets ADD COLUMN {name} {kind}")
    # Made here, after the columns they cover exist. Without them the People
    # pages read the whole of both tables for every person.
    # The Auto-import folder list asks for each folder's pictures by name.
    con.execute("CREATE INDEX IF NOT EXISTS idx_assets_folder_filename ON assets(folder, filename)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_asset_people_person ON asset_people(person_id, state, asset_id)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_asset_people_face ON asset_people(face_id)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_face_embeddings_person ON face_embeddings(person_id)")
    publication_columns = {row[1] for row in con.execute("PRAGMA table_info(metadata_publications)")}
    if "completed_at" not in publication_columns:
        con.execute("ALTER TABLE metadata_publications ADD COLUMN completed_at TEXT")
        # Rows written before this column existed all finished, or they would
        # have been rolled back; marking them complete avoids reporting every
        # historical write as interrupted.
        con.execute("UPDATE metadata_publications SET completed_at=published_at")
    if "written_digest" not in publication_columns:
        # The file as LensLedger left it, so that a restore can tell whether
        # anything has changed the photo since.
        con.execute("ALTER TABLE metadata_publications ADD COLUMN written_digest TEXT NOT NULL DEFAULT ''")
    if int(con.execute("PRAGMA user_version").fetchone()[0]) < 20:
        # Publishing people and single-photo publishes recorded their write
        # only after it had finished and been verified, but left completed_at
        # empty, so every one was later reported as interrupted. Only
        # "Write outstanding tags" records a write before it happens.
        con.execute(
            "UPDATE metadata_publications SET completed_at=published_at "
            "WHERE completed_at IS NULL AND operation <> 'write_tags'"
        )
    if int(con.execute("PRAGMA user_version").fetchone()[0]) < 24:
        # Before OCR was limited to Windows, the folder watcher ran it on
        # macOS and Linux too, and every photo was left with this error.
        con.execute(
            "UPDATE text_data SET ocr_error='' "
            "WHERE ocr_error LIKE '%WindowsPowerShell%powershell.exe%'"
        )
    # Photos at the top of a library were once tagged "." after their folder.
    # Looked for first, so that opening the database does not write to it.
    if con.execute("SELECT 1 FROM folder_tags WHERE folder='.' AND tag='.'").fetchone():
        con.execute(
            "DELETE FROM asset_tags WHERE source='folder_rule' "
            "AND tag_id IN (SELECT id FROM tags WHERE name='.')"
        )
        con.execute("DELETE FROM folder_tags WHERE folder='.' AND tag='.'")
        con.execute(
            "DELETE FROM tags WHERE name='.' "
            "AND NOT EXISTS (SELECT 1 FROM asset_tags WHERE tag_id=tags.id)"
        )
    if not con.execute("SELECT 1 FROM library_metadata WHERE key='library_id'").fetchone():
        import uuid
        con.execute("INSERT OR IGNORE INTO library_metadata(key,value) VALUES ('library_id',?)", (str(uuid.uuid4()),))
    if not _broken_stream_cleared:
        con.execute(
            "UPDATE assets SET face_scanned=0, face_scan_error='' "
            "WHERE face_scan_error LIKE '%broken data stream%'"
        )
        con.execute(
            "UPDATE assets SET semantic_error='' "
            "WHERE semantic_error LIKE '%broken data stream%'"
        )
        skip = unsupported_image_extensions()
        if skip:
            placeholders = ",".join("?" * len(skip))
            con.execute(
                f"UPDATE assets SET semantic_error='' "
                f"WHERE extension IN ({placeholders}) AND semantic_error LIKE '%cannot identify image file%'",
                tuple(sorted(skip)),
            )
            con.execute(
                f"UPDATE assets SET face_scanned=0, face_scan_error='' "
                f"WHERE extension IN ({placeholders}) AND face_scan_error LIKE '%cannot identify image file%'",
                tuple(sorted(skip)),
            )
        _broken_stream_cleared = True
    con.commit()
    _rewrite_stale_search_table(con)
    version = _schema_version(con)
    # A number below SEARCH_REWRITE_VERSION here was written by an older
    # LensLedger a moment ago. It is left, so that the next connection sees it
    # and rewrites the search table.
    if version >= SEARCH_REWRITE_VERSION and version != SCHEMA_VERSION:
        con.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        con.commit()
    return con


def _schema_version(con: sqlite3.Connection) -> int:
    return int(con.execute("PRAGMA user_version").fetchone()[0])


def _rewrite_stale_search_table(con: sqlite3.Connection) -> None:
    """Rewrite a search table an older version left incomplete or misnumbered.

    Versions before SEARCH_REWRITE_VERSION set the schema number back to their
    own when they open the database, so this runs again after going back to one
    of them.
    """
    if _schema_version(con) >= SEARCH_REWRITE_VERSION:
        return
    # The write lock is taken before looking again, so that of several
    # connections opening at once only one rewrites the table. The new number
    # is saved with it, or neither is.
    con.execute("BEGIN IMMEDIATE")
    if _schema_version(con) < SEARCH_REWRITE_VERSION:
        rewrite_search_table(con)
        con.execute(f"PRAGMA user_version={SEARCH_REWRITE_VERSION}")
    con.commit()


def rewrite_search_table(con: sqlite3.Connection) -> None:
    """Replace the search table with a new one holding one row for each photo.

    The caller has begun a transaction, so the old table stays if this fails.
    """
    con.execute("DROP TABLE search_fts")
    con.execute(SEARCH_TABLE)
    con.execute(INSERT_SEARCH_ROWS)


def media_type(path: Path) -> str:
    extension = path.suffix.lower()
    if extension in VIDEO_EXTENSIONS:
        return "video"
    if extension in RAW_EXTENSIONS:
        return "raw"
    return "image"


def unsupported_image_extensions() -> set[str]:
    """Image extensions in MEDIA_EXTENSIONS that PIL cannot currently decode."""
    from PIL import Image
    supported = {ext.lower() for ext in Image.registered_extensions()}
    return IMAGE_EXTENSIONS - supported


def _actual_allocation_size(path: Path) -> int | None:
    """Bytes actually resident on disk for `path`, without hydrating a cloud file.

    Opened with FILE_FLAG_OPEN_REPARSE_POINT so a cloud-file reparse point is
    opened as itself rather than followed -- this never triggers a download.
    Returns None if the query is unsupported (non-Windows, or the call failed).
    """
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class _FILE_STANDARD_INFO(ctypes.Structure):
        _fields_ = [
            ("AllocationSize", ctypes.c_longlong),
            ("EndOfFile", ctypes.c_longlong),
            ("NumberOfLinks", wintypes.DWORD),
            ("DeletePending", wintypes.BOOLEAN),
            ("Directory", wintypes.BOOLEAN),
        ]

    FILE_STANDARD_INFO_CLASS = 1
    GENERIC_READ = 0x80000000
    FILE_SHARE_ALL = 0x00000001 | 0x00000002 | 0x00000004
    OPEN_EXISTING = 3
    FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateFileW(
        str(path), GENERIC_READ, FILE_SHARE_ALL, None, OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, None,
    )
    if not handle or handle == INVALID_HANDLE_VALUE:
        return None
    try:
        info = _FILE_STANDARD_INFO()
        if not kernel32.GetFileInformationByHandleEx(
            handle, FILE_STANDARD_INFO_CLASS, ctypes.byref(info), ctypes.sizeof(info)
        ):
            return None
        return int(info.AllocationSize)
    finally:
        kernel32.CloseHandle(handle)


def is_cloud_placeholder(stat_result, path: Path | None = None) -> bool:
    """Return True for an unhydrated Windows cloud file placeholder.

    OneDrive and Dropbox both set RECALL_ON_*/OFFLINE attribute bits on files
    under their control even when fully downloaded -- those bits alone mean
    "cloud-managed," not "absent." The only reliable signal that a file is
    genuinely not downloaded is that its actual on-disk allocation is smaller
    than its logical size (a real placeholder is a near-zero-allocation sparse
    file); a hydrated file's allocation is always >= its logical size, rounded
    up to a cluster. When `path` is given, the attribute bits are only used to
    decide whether this check is worth running at all -- they never decide the
    answer by themselves.
    """
    attributes = getattr(stat_result, "st_file_attributes", 0)
    offline = 0x00001000
    recall_on_open = 0x00040000
    recall_on_data_access = 0x00400000
    flagged = bool(attributes & (offline | recall_on_open | recall_on_data_access))
    if not flagged:
        return False
    if path is None:
        return True
    allocation = _actual_allocation_size(path)
    if allocation is None:
        return True
    return allocation < stat_result.st_size


def _date_from_match(match) -> str | None:
    if not match:
        return None
    try:
        value = dt.date(int(match["year"]), int(match["month"]), int(match["day"]))
    except ValueError:
        return None
    # Cameras with an unset clock write 0000:00:00 or 1970/1980 defaults;
    # neither is a date anyone took the photo on.
    if value.year < 1900 or value > dt.date.today() + dt.timedelta(days=2):
        return None
    return value.isoformat()


def capture_date_from_path(path: Path) -> str | None:
    for name in (path.name, path.parent.name):
        found = _date_from_match(DATE_RE.search(name)) or _date_from_match(COMPACT_DATE_RE.search(name))
        if found:
            return found
    return None


def extract_exif_taken(path: Path) -> str | None:
    """DateTimeOriginal, else DateTimeDigitized, without changing or hydrating the file.

    The main-image DateTime is deliberately not read: scanners and editors
    write the day the file was saved there, which for a scanned print is
    years after the picture was taken.
    """
    if media_type(path) != "image":
        return None
    try:
        with Image.open(path) as image:
            details = image.getexif().get_ifd(ExifTags.IFD.Exif)
            for tag in (0x9003, 0x9004):  # DateTimeOriginal, DateTimeDigitized
                taken = _date_from_match(EXIF_DATE_RE.match(str(details.get(tag) or "")))
                if taken:
                    return taken
    except (KeyError, OSError, TypeError, ValueError, SyntaxError):
        pass
    return None


def visual_hash(path: Path) -> str:
    """64-bit difference hash of how the picture looks, as 16 hex digits.

    Scales the photo to 9x8 greyscale and records, for each pixel, whether
    the one to its right is darker. A resized, recompressed or lightly
    edited copy keeps nearly all of those bits; a different photo does not.
    Returns "" for anything that is not a decodable still image (videos,
    RAW files, damaged files), which simply takes no part in similar-photo
    matching.
    """
    if media_type(path) != "image":
        return ""
    try:
        with Image.open(path) as image:
            if image.format == "JPEG":
                # Lets the decoder return a small version directly, which is
                # most of the cost of hashing a large JPEG.
                image.draft("L", (128, 128))
            image = ImageOps.exif_transpose(image)
            small = image.convert("L").resize((9, 8), Image.LANCZOS)
            pixels = small.tobytes()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return ""
    bits = 0
    for row in range(8):
        for column in range(8):
            bits = (bits << 1) | (1 if pixels[row * 9 + column] > pixels[row * 9 + column + 1] else 0)
    return f"{bits:016x}"


def extract_facets(path: Path) -> dict[str, object]:
    """Camera make and model and the picture's size as shown (after any
    rotation the camera recorded). Empty for videos, RAW files and anything
    that cannot be opened: those simply take no part in these filters."""
    facets: dict[str, object] = {"camera_make": "", "camera_model": "", "width": 0, "height": 0}
    if media_type(path) != "image":
        return facets
    try:
        with Image.open(path) as image:
            width, height = image.size
            exif = image.getexif()
            if int(exif.get(0x0112) or 1) in (5, 6, 7, 8):
                width, height = height, width
            facets["camera_make"] = str(exif.get(0x010F) or "").replace("\x00", "").strip()[:80]
            facets["camera_model"] = str(exif.get(0x0110) or "").replace("\x00", "").strip()[:80]
            facets["width"], facets["height"] = int(width), int(height)
    except (OSError, ValueError, SyntaxError, TypeError, Image.DecompressionBombError):
        pass
    return facets


def store_facets(con: sqlite3.Connection, asset_id: int, path: Path, facets: dict | None = None) -> None:
    facets = facets if facets is not None else extract_facets(path)
    con.execute(
        "UPDATE assets SET camera_make=?, camera_model=?, width=?, height=?, facets_scanned=? WHERE id=?",
        (facets["camera_make"], facets["camera_model"], facets["width"], facets["height"],
         FACETS_VERSION, asset_id),
    )


def capture_date_for(path: Path) -> str | None:
    """When the photo was taken: EXIF first, then a date in the file or folder name.

    Reading the name alone left every camera and phone file (IMG_1234.jpg)
    with no date, so date filtering, day stepping and newest-first did
    nothing for most libraries. Videos and RAW files read their own header
    the same way; a video's UTC header date ranks below the file name, since
    it can be a day away from the day it was shot.
    """
    kind = media_type(path)
    if kind == "video":
        local, utc = video_dates(path)
        return local or capture_date_from_path(path) or utc
    if kind == "raw":
        return raw_date(path) or capture_date_from_path(path)
    return extract_exif_taken(path) or capture_date_from_path(path)


def _unique(values) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        value = value.strip()
        if value and value.casefold() not in seen:
            result.append(value); seen.add(value.casefold())
    return result


def _xmp_block(opening: re.Pattern, closing: bytes, data: bytes) -> bytes:
    """The first element that opens and later closes, or b"" for none.

    `closing` may hold one %s for the namespace prefix the opening tag matched.
    A prefix whose closing tag is missing after one opening tag is missing after
    every later one too, so it is not searched for again.
    """
    unclosed: set[bytes] = set()
    for start in opening.finditer(data):
        prefix = start.group(1).lower() if opening.groups else b""
        if prefix in unclosed:
            continue
        close = re.compile(closing % re.escape(start.group(1)) if opening.groups else closing,
                           re.IGNORECASE).search(data, start.end())
        if close:
            return data[start.start():close.end()]
        unclosed.add(prefix)
    return b""


def _rdf_items(block: bytes) -> list[bytes]:
    items: list[bytes] = []
    position = 0
    while True:
        start = RDF_ITEM_OPEN_RE.search(block, position)
        if not start:
            break
        close = RDF_ITEM_CLOSE_RE.search(block, start.end())
        if not close:
            break
        items.append(block[start.end():close.start()])
        position = close.end()
    return items


def _xmp_items(opening: re.Pattern, closing: bytes, data: bytes) -> list[str]:
    block = _xmp_block(opening, closing, data)
    if not block:
        return []
    return [html.unescape(item.decode("utf-8", errors="replace")) for item in _rdf_items(block)]


def _read_xmp_packet(stream) -> bytes:
    """The <x:xmpmeta> packet of a file that can keep it anywhere, or b"".

    Read in chunks so a large TIFF or HEIC is never held in memory whole, and
    given up on when the packet runs past XMP_PACKET_LIMIT.
    """
    carry = b""
    packet: bytearray | None = None
    searched = 0
    while True:
        chunk = stream.read(XMP_READ_CHUNK)
        if not chunk:
            return b""
        if packet is None:
            window = carry + chunk
            found = window.find(XMP_PACKET_START)
            if found < 0:
                carry = window[-(len(XMP_PACKET_START) - 1):]
                continue
            packet = bytearray(window[found:])
        else:
            packet += chunk
        end = packet.find(XMP_PACKET_END, searched)
        if end >= 0:
            return bytes(packet[:end + len(XMP_PACKET_END)])
        searched = max(0, len(packet) - len(XMP_PACKET_END) + 1)
        if len(packet) > XMP_PACKET_LIMIT:
            return b""


def _iim_keywords(iim: bytes) -> list[str]:
    raw: list[bytes] = []
    utf8 = False
    pos = 0
    while pos + 5 <= len(iim) and iim[pos] == 0x1C:
        record, dataset = iim[pos + 1], iim[pos + 2]
        size = int.from_bytes(iim[pos + 3:pos + 5], "big")
        pos += 5
        if size & 0x8000:
            width = size & 0x7FFF
            size = int.from_bytes(iim[pos:pos + width], "big")
            pos += width
        value = iim[pos:pos + size]
        pos += size
        if record == 1 and dataset == 90 and value == b"\x1b%G":
            utf8 = True
        elif record == 2 and dataset == 25:
            raw.append(value)
    keywords = []
    for value in raw:
        try:
            keywords.append(value.decode("utf-8"))
        except UnicodeDecodeError:
            # IPTC without the UTF-8 marker is conventionally Latin-1/cp1252.
            keywords.append(value.decode("utf-8" if utf8 else "cp1252", errors="replace"))
    return keywords


def _jpeg_iptc_keywords(data: bytes) -> list[str]:
    resources = b""
    pos = 2
    while pos + 4 <= len(data) and data[pos] == 0xFF:
        marker = data[pos + 1]
        if marker == 0xFF:
            pos += 1
            continue
        if marker in (0xD9, 0xDA):
            break
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            pos += 2
            continue
        length = int.from_bytes(data[pos + 2:pos + 4], "big")
        segment = data[pos + 4:pos + 2 + length]
        if marker == 0xED and segment.startswith(b"Photoshop 3.0\x00"):
            resources += segment[14:]
        pos += 2 + length
    keywords: list[str] = []
    pos = 0
    while pos + 12 <= len(resources) and resources[pos:pos + 4] == b"8BIM":
        resource_id = int.from_bytes(resources[pos + 4:pos + 6], "big")
        name_length = resources[pos + 6] + 1
        name_length += name_length % 2
        body_start = pos + 6 + name_length + 4
        if body_start > len(resources):
            break
        size = int.from_bytes(resources[body_start - 4:body_start], "big")
        if resource_id == 0x0404:
            keywords.extend(_iim_keywords(resources[body_start:body_start + size]))
        pos = body_start + size + size % 2
    return keywords


class UnreadableFile(OSError):
    """A photo that is there but cannot be read now."""


def require_readable(path: Path) -> None:
    """Raise UnreadableFile if another program is holding the file, or it cannot
    be opened for any other reason. Most readers here answer a failed read with
    "nothing there", which must not be recorded as what the photo contains."""
    try:
        with path.open("rb") as stream:
            stream.read(1)
    except OSError as exc:
        raise UnreadableFile(
            f"This file could not be read ({exc.strerror or exc}). "
            "The next scan tries again."
        ) from exc


def extract_embedded_tags(path: Path) -> tuple[list[str], list[str]]:
    """Return (keywords, people) stored inside a photo.

    Keywords are merged from every field LensLedger itself writes -- XMP
    dc:subject, IPTC Keywords and Microsoft's LastKeywordXMP -- and people
    from IPTC PersonInImage. Reading only dc:subject meant a later "Write all
    tags" cleared whatever other software had put in the rest.

    Raises OSError when the file cannot be read: an empty answer means the
    photo holds no tags, and would be written back as such.
    """
    suffix = path.suffix.lower()
    if suffix not in EMBEDDED_TAG_EXTENSIONS:
        return [], []
    with path.open("rb") as stream:
        if suffix in {".jpg", ".jpeg"}:
            # XMP is near the beginning of a JPEG. Some older Microsoft-written
            # files place it in a nonstandard application segment, so inspect
            # the complete header region rather than assuming it is always APP1.
            data = stream.read(1024 * 1024)
            if not data.startswith(b"\xff\xd8"):
                return [], []
            iptc = _jpeg_iptc_keywords(data)
        else:
            # HEIC, PNG, WebP and TIFF keep XMP in a block that can sit anywhere,
            # and exiftool appends rewritten metadata at the end.
            data = _read_xmp_packet(stream)
            iptc = []
    keywords = _unique([*_xmp_items(XMP_SUBJECT_OPEN_RE, XMP_SUBJECT_CLOSE, data), *iptc,
                        *_xmp_items(XMP_LAST_KEYWORD_OPEN_RE, XMP_LAST_KEYWORD_CLOSE, data)])
    return keywords, _unique(_xmp_items(XMP_PERSON_OPEN_RE, XMP_PERSON_CLOSE, data))


XMP_NAMESPACE_PREFIX_RE = re.compile(
    rb"xmlns:([\w.-]+)\s*=\s*[\"']http://ns\.adobe\.com/xap/1\.0/[\"']"
)


def parse_xmp_rating(data: bytes) -> int:
    """The 1-5 star rating in an XMP block, or 0 for none.

    Programs write it as an attribute (Lightroom) or an element, and the prefix
    is whatever the block bound to the XMP namespace. Windows' own
    MicrosoftPhoto:Rating is a different namespace on a 1-99 scale and is not
    read. -1 (rejected), 0 and anything else outside 1-5 count as no rating.
    """
    for prefix in sorted({match.group(1) for match in XMP_NAMESPACE_PREFIX_RE.finditer(data)}):
        name = re.escape(prefix)
        found = (re.search(rb"(?<![\w.:-])" + name + rb":Rating\s*=\s*[\"']([^\"']*)[\"']", data)
                 or re.search(rb"<" + name + rb":Rating\b[^<>]*>\s*([^<]*?)\s*</" + name + rb":Rating>", data))
        if not found:
            continue
        try:
            value = float(found.group(1).decode("ascii", "ignore").strip())
        except ValueError:
            return 0
        return int(value) if value in (1.0, 2.0, 3.0, 4.0, 5.0) else 0
    return 0


def extract_embedded_rating(path: Path) -> int | None:
    """The star rating stored inside a photo: 0 for none, None when the file
    could not be read, so an unreadable file is never taken for an unrated one."""
    suffix = path.suffix.lower()
    if suffix not in EMBEDDED_TAG_EXTENSIONS:
        return None
    try:
        with path.open("rb") as stream:
            if suffix in {".jpg", ".jpeg"}:
                data = stream.read(1024 * 1024)
                if not data.startswith(b"\xff\xd8"):
                    return None
            else:
                data = _read_xmp_packet(stream)
    except OSError:
        return None
    return parse_xmp_rating(data)


def merge_file_rating(ledger: int, file: int, base: int | None) -> tuple[int, int, str]:
    """Decide between LensLedger's rating and the file's: (rating, new base, outcome).

    base is the file's rating when LensLedger last read or wrote it (None when
    it never has); 0 means none. Whoever changed since then wins; when both
    did, LensLedger wins. A rating that disappears from the file never clears
    LensLedger's: a program that strips metadata must not unrate a library.
    """
    if base is None:
        if ledger == file:
            return ledger, file, "same"
        if ledger == 0:
            return file, file, "imported"
        return ledger, file, "kept"
    if file == base:
        return ledger, base, "same"
    if file == 0:
        return ledger, 0, "kept"
    if ledger == base:
        return file, file, "imported"
    return ledger, file, "kept"


def sync_rating_from_file(con: sqlite3.Connection, relative_path: str, file_rating: int) -> str:
    row = con.execute("SELECT rating FROM asset_ratings WHERE relative_path=?", (relative_path,)).fetchone()
    ledger = int(row[0]) if row else 0
    base_row = con.execute(
        "SELECT file_rating FROM asset_rating_sync WHERE relative_path=?", (relative_path,)
    ).fetchone()
    base = int(base_row[0]) if base_row else None
    rating, new_base, outcome = merge_file_rating(ledger, file_rating, base)
    if rating != ledger:
        con.execute(
            """INSERT INTO asset_ratings(relative_path,rating,updated_at) VALUES (?,?,?)
               ON CONFLICT(relative_path) DO UPDATE SET rating=excluded.rating,updated_at=excluded.updated_at""",
            (relative_path, rating, utc_now()),
        )
    if base != new_base:
        record_file_rating(con, relative_path, new_base)
    return outcome


def record_file_rating(con: sqlite3.Connection, relative_path: str, file_rating: int) -> None:
    con.execute(
        """INSERT INTO asset_rating_sync(relative_path,file_rating,synced_at) VALUES (?,?,?)
           ON CONFLICT(relative_path) DO UPDATE SET file_rating=excluded.file_rating,synced_at=excluded.synced_at""",
        (relative_path, file_rating, utc_now()),
    )


def store_embedded_tags(con: sqlite3.Connection, asset_id: int, keywords: list[str],
                        people: list[str]) -> None:
    set_source_tags(con, asset_id, "embedded_xmp", keywords)
    set_source_tags(con, asset_id, "embedded_people", people)


def refresh_embedded_tags(con: sqlite3.Connection, asset_id: int, path: Path,
                          tags: tuple[list[str], list[str]] | None = None) -> None:
    """Record what the file holds. ``tags`` passes in an earlier read of it."""
    store_embedded_tags(con, asset_id, *(tags if tags is not None else extract_embedded_tags(path)))
    file_rating = extract_embedded_rating(path)
    if file_rating is not None:
        row = con.execute("SELECT relative_path FROM assets WHERE id=?", (asset_id,)).fetchone()
        if row:
            sync_rating_from_file(con, row[0], file_rating)
    con.execute("UPDATE assets SET tags_scanned=? WHERE id=?", (EMBEDDED_TAGS_VERSION, asset_id))


def _gps_decimal(values, reference: str) -> float | None:
    try:
        degrees, minutes, seconds = (float(value) for value in values)
        coordinate = degrees + minutes / 60 + seconds / 3600
        return -coordinate if reference.upper() in {"S", "W"} else coordinate
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def extract_gps_coordinates(path: Path) -> tuple[float | None, float | None]:
    """Read embedded EXIF GPS coordinates without changing or hydrating media."""
    if media_type(path) != "image":
        return None, None
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
            latitude = _gps_decimal(gps.get(2), str(gps.get(1, "")))
            longitude = _gps_decimal(gps.get(4), str(gps.get(3, "")))
            if latitude is None or longitude is None:
                return None, None
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                return None, None
            return latitude, longitude
    except (KeyError, OSError, TypeError, ValueError):
        return None, None


def iter_media(root: Path, unreadable: list[Path] | None = None):
    """Yield (path, relative path) for every media file under root.

    A folder that cannot be listed is skipped silently by a plain directory
    walk, which looks the same as a folder with no photos in it. Passing a list
    as `unreadable` collects those folders so the caller can tell the two apart.
    """
    def note_unreadable(error: OSError) -> None:
        if unreadable is not None and error.filename:
            unreadable.append(Path(error.filename))

    for directory, directories, filenames in os.walk(root, onerror=note_unreadable):
        directories[:] = [name for name in directories if name not in SKIP_DIRECTORIES]
        for name in filenames:
            path = Path(directory, name)
            if path.suffix.lower() not in MEDIA_EXTENSIONS or not path.is_file():
                continue
            try:
                rel = path.relative_to(root)
            except ValueError:
                continue
            if any(part in SKIP_DIRECTORIES for part in rel.parts):
                continue
            yield path, rel


def _unreadable_folders(root: Path, unreadable: list[Path]) -> list[str]:
    """Folders iter_media could not list, as paths relative to root ('.' is root itself)."""
    folders: list[str] = []
    for folder in unreadable:
        try:
            folders.append(folder.relative_to(root).as_posix())
        except ValueError:
            continue
    return folders


def ensure_tag(con: sqlite3.Connection, name: str) -> int:
    con.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", (name,))
    return int(con.execute("SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (name,)).fetchone()[0])


def set_source_tags(con: sqlite3.Connection, asset_id: int, source: str, names: list[str]) -> None:
    con.execute("DELETE FROM asset_tags WHERE asset_id = ? AND source = ?", (asset_id, source))
    for name in names:
        tag_id = ensure_tag(con, name)
        con.execute(
            "INSERT OR IGNORE INTO asset_tags(asset_id, tag_id, source) VALUES (?, ?, ?)",
            (asset_id, tag_id, source),
        )


def sync_person_tags(con: sqlite3.Connection, asset_id: int) -> None:
    names = [row[0] for row in con.execute(
        """SELECT p.name FROM asset_people ap JOIN people p ON p.id=ap.person_id
           WHERE ap.asset_id=? AND ap.state='confirmed' ORDER BY p.name""", (asset_id,)
    )]
    set_source_tags(con, asset_id, "person", names)


def relink_people_from_embedded_names(con: sqlite3.Connection) -> dict[str, int]:
    """Link photos to the people whose names their files carry as people metadata.

    A person's photos are rows in asset_people keyed on the photo's database
    record, so a photo whose record was removed and re-added (a moved file, a
    rescan) comes back with its names as tags only. This restores the link
    where a photo's embedded people name matches a person exactly, ignoring
    case. A pair that already has any row, including a rejected one, is left
    alone, as is a name hidden from that photo with the tag's remove button. The file already carries the name, so the link
    counts as published.
    """
    rows = con.execute(
        """SELECT DISTINCT a.id AS asset_id, p.id AS person_id
           FROM assets a
           JOIN asset_tags at ON at.asset_id = a.id AND at.source = 'embedded_people'
           JOIN tags t ON t.id = at.tag_id
           JOIN people p ON p.name = t.name COLLATE NOCASE
           WHERE a.in_review_bin = 0
             AND NOT EXISTS (SELECT 1 FROM asset_people x
                             WHERE x.asset_id = a.id AND x.person_id = p.id)
             AND NOT EXISTS (SELECT 1 FROM asset_tag_exclusions e
                             WHERE e.relative_path = a.relative_path
                               AND e.tag = t.name COLLATE NOCASE)"""
    ).fetchall()
    summary = {
        "links": len(rows),
        "people": len({row[1] for row in rows}),
        "photos": len({row[0] for row in rows}),
    }
    if not rows:
        return summary
    now = utc_now()
    for asset_id, person_id in rows:
        con.execute(
            """INSERT OR IGNORE INTO asset_people
                   (asset_id, person_id, state, confidence, face_id, source, updated_at, published_at)
               VALUES (?, ?, 'confirmed', NULL, NULL, 'embedded_names', ?, ?)""",
            (asset_id, person_id, now, now),
        )
    for asset_id in sorted({row[0] for row in rows}):
        sync_person_tags(con, asset_id)
        rebuild_search_row(con, asset_id)
    return summary


def apply_asset_annotation(con: sqlite3.Connection, asset_id: int, relative_path: str) -> None:
    row = con.execute(
        "SELECT subject, tags FROM asset_annotations WHERE relative_path = ?", (relative_path,)
    ).fetchone()
    subject = [row["subject"]] if row and row["subject"].strip() else []
    extra = [part.strip() for part in row["tags"].split(";") if part.strip()] if row else []
    set_source_tags(con, asset_id, "subject", subject)
    set_source_tags(con, asset_id, "asset_rule", extra)


def delete_search_rows(con: sqlite3.Connection, asset_ids: list[int]) -> None:
    con.executemany("DELETE FROM search_fts WHERE rowid=?", [(asset_id,) for asset_id in asset_ids])


def inferred_folder_tags(con: sqlite3.Connection, folder: str) -> list[str]:
    """The tags a folder's name suggests, less any taken off that folder."""
    removed = {row[0].casefold() for row in con.execute(
        "SELECT tag FROM folder_tag_removals WHERE folder=?", (folder,))}
    return [name for name in infer_tags(folder) if name.casefold() not in removed]


def save_description(con: sqlite3.Connection, asset_id: int, text: str, state: int) -> None:
    """Keep a description chosen in LensLedger. An empty one means removed."""
    con.execute(
        """INSERT INTO text_data(asset_id,caption,caption_state) VALUES (?,?,?)
           ON CONFLICT(asset_id) DO UPDATE SET
               caption=excluded.caption,caption_state=excluded.caption_state""",
        (asset_id, text, state),
    )
    rebuild_search_row(con, asset_id)


def rebuild_search_row(con: sqlite3.Connection, asset_id: int) -> None:
    """Write the photo's row in the search table, replacing the one it has."""
    delete_search_rows(con, [asset_id])
    con.execute(INSERT_SEARCH_ROWS + " WHERE a.id = ?", (asset_id,))


def _remove_missing_assets(con: sqlite3.Connection, asset_ids: list[int]) -> int:
    """Remove one batch of photos that a scan did not find, and save it."""
    # The list of missing photos was taken before the walk. A photo trashed or
    # put back since then must not be removed on that old view, or its tags and
    # people go with it. Taking the write lock first keeps that from changing
    # between the check and the delete.
    con.execute("BEGIN IMMEDIATE")
    rows = con.execute(
        f"SELECT id, path, in_review_bin FROM assets WHERE id IN ({','.join('?' * len(asset_ids))})",
        asset_ids,
    ).fetchall()
    gone = [int(row["id"]) for row in rows
            if not row["in_review_bin"] and not Path(row["path"]).exists()]
    if gone:
        delete_search_rows(con, gone)
        con.execute(f"DELETE FROM assets WHERE id IN ({','.join('?' * len(gone))})", gone)
    con.commit()
    return len(gone)


# Where a trashed photo's record goes when another file takes its old path.
SET_ASIDE_PREFIX = ".review-bin/"
# What is recorded about a photo under its path rather than its number.
PATH_KEYED_TABLES = ("asset_annotations", "asset_tag_exclusions", "asset_ratings",
                     "asset_rating_sync", "metadata_publications")


def move_path_records(con: sqlite3.Connection, old: str, new: str) -> None:
    for table in PATH_KEYED_TABLES:
        con.execute(f"UPDATE OR REPLACE {table} SET relative_path=? WHERE relative_path=?", (new, old))


def set_aside_binned_record(con: sqlite3.Connection, asset_id: int, relative_path: str) -> None:
    """Free a trashed photo's old path for another file, keeping everything
    recorded about the trashed one with it. Restoring puts the path back."""
    aside = f"{SET_ASIDE_PREFIX}{asset_id}/{relative_path}"
    con.execute("UPDATE assets SET relative_path=? WHERE id=?", (aside, asset_id))
    move_path_records(con, relative_path, aside)


def _release_binned_path(con: sqlite3.Connection, rel_text: str) -> None:
    """The file at this path is about to be indexed, and a trashed photo's
    record still has the path."""
    row = con.execute("SELECT id, path FROM assets WHERE relative_path=? AND in_review_bin=1",
                      (rel_text,)).fetchone()
    if not row:
        return
    if Path(row[1]).is_file():
        # The trashed photo is still in the Review Bin, so this is another file.
        set_aside_binned_record(con, int(row[0]), rel_text)
    else:
        # It was moved back by hand: the record is this photo's again.
        con.execute("UPDATE review_bin SET restored_at=? WHERE asset_id=? AND restored_at IS NULL",
                    (utc_now(), int(row[0])))


def _index_file(con: sqlite3.Connection, path: Path, rel: Path, stat: os.stat_result,
                placeholder: bool, file_hash: str) -> bool:
    """Read a new or changed file and record it. False if it is no longer there."""
    rel_text = rel.as_posix()
    folder = rel.parent.as_posix()
    latitude, longitude = (None, None) if placeholder else extract_gps_coordinates(path)
    embedded = None
    if not placeholder and path.is_file():
        # Before anything is saved: a photo that cannot be read keeps the record
        # it had, or gets none, and the next scan reads it.
        require_readable(path)
        embedded = extract_embedded_tags(path)
    # Everything slow is read before the database is locked.
    taken = capture_date_from_path(path) if placeholder else capture_date_for(path)
    looks = "" if placeholder else visual_hash(path)
    facets = None if placeholder else extract_facets(path)
    # Moved to the trash since the walk listed it: saving it now would take its
    # record back out of the trash. The write lock keeps that from happening
    # between this check and the save.
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")
    if not path.is_file():
        return False
    _release_binned_path(con, rel_text)
    con.execute(
        """
        INSERT INTO assets(path, relative_path, folder, filename, extension, media_type,
                           size_bytes, mtime_ns, metadata_scanned, location_scanned,
                           gps_latitude, gps_longitude, capture_date, date_scanned,
                           visual_hash, visual_scanned, content_hash, indexed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(relative_path) DO UPDATE SET
            path=excluded.path, folder=excluded.folder, filename=excluded.filename,
            extension=excluded.extension, media_type=excluded.media_type,
            size_bytes=excluded.size_bytes, mtime_ns=excluded.mtime_ns,
            in_review_bin=0,
            metadata_scanned=excluded.metadata_scanned,
            location_scanned=excluded.location_scanned,
            gps_latitude=excluded.gps_latitude,
            gps_longitude=excluded.gps_longitude,
            capture_date=excluded.capture_date,
            date_scanned=excluded.date_scanned,
            visual_hash=excluded.visual_hash, visual_scanned=excluded.visual_scanned,
            content_hash=excluded.content_hash, indexed_at=excluded.indexed_at,
            scan_error=''
        """,
        (str(path), rel_text, folder, path.name, path.suffix.lower(), media_type(path),
         stat.st_size, stat.st_mtime_ns, 0 if placeholder else 1, 0 if placeholder else 1,
         latitude, longitude,
         taken,
         0 if placeholder else CAPTURE_DATE_VERSION,
         looks, 0 if placeholder else VISUAL_HASH_VERSION,
         file_hash, utc_now()),
    )
    asset_id = int(con.execute("SELECT id FROM assets WHERE relative_path = ?", (rel_text,)).fetchone()[0])
    if not placeholder:
        refresh_embedded_tags(con, asset_id, path, embedded)
        store_facets(con, asset_id, path, facets)
    folder_names = [r[0] for r in con.execute("SELECT tag FROM folder_tags WHERE folder = ?", (folder,))]
    if not folder_names:
        inferred = inferred_folder_tags(con, folder)
        if inferred:
            for tag in inferred:
                con.execute("INSERT OR IGNORE INTO folder_tags(folder, tag) VALUES (?, ?)", (folder, tag))
            folder_names = inferred
    set_source_tags(con, asset_id, "folder_rule", folder_names)
    apply_asset_annotation(con, asset_id, rel_text)
    con.execute("INSERT OR IGNORE INTO text_data(asset_id) VALUES (?)", (asset_id,))
    rebuild_search_row(con, asset_id)
    return True


class _HeldFile(NamedTuple):
    """A file at a new path that may be an indexed photo, moved or renamed."""
    path: Path
    rel: Path
    size_bytes: int
    mtime_ns: int
    content_hash: str
    rating: int | None


def _is_gone(path: Path) -> bool:
    """Whether the file is certainly not there. One that cannot be looked at may be."""
    try:
        path.stat()
    except FileNotFoundError:
        return True
    except OSError:
        pass
    return False


def _path_tail(rel_text: str, parts: int) -> str:
    """The file name and as many of the folders above it as make up ``parts``."""
    return "/".join(rel_text.split("/")[-parts:]).casefold()


def _pair_moved_files(known: dict, movable: Iterable[str],
                      held: dict[str, _HeldFile]) -> list[tuple[str, str]]:
    """Decide which new file each moved or renamed photo became.

    Returns (old path, new path) pairs, using each path at most once. A move or
    rename keeps the size and the modification time to the nanosecond, so those
    and the content fingerprint all agreeing is the strongest evidence.
    Identical copies agree with each other too: they are told apart by file
    name, then by as many folders above it as agree. Identical copies that were
    all renamed cannot be told apart, and are paired in path order so that each
    set of details stays with one of them.
    """
    olds = {rel: (known[rel]["content_hash"], (known[rel]["size_bytes"], known[rel]["mtime_ns"]))
            for rel in sorted(movable)}
    news = {rel: (item.content_hash, (item.size_bytes, item.mtime_ns))
            for rel, item in sorted(held.items())}
    deepest = max((rel.count("/") + 1 for rel in chain(olds, news)), default=0)
    pairs: list[tuple[str, str]] = []
    paired_hashes: set[str] = set()

    def identical(file_hash: str, stat: tuple[int, int]):
        return (file_hash, stat) if file_hash else None

    def fingerprint(file_hash: str, stat: tuple[int, int]):
        return file_hash or None

    def size_and_time(file_hash: str, stat: tuple[int, int]):
        return stat

    def match(evidence, name_parts: int = 0, only_if_alone: bool = False, one_per_hash: bool = False) -> None:
        if not olds or not news:
            return
        groups: dict[object, tuple[list[str], list[str]]] = {}
        for side, files in enumerate((olds, news)):
            for rel, (file_hash, stat) in files.items():
                key = evidence(file_hash, stat)
                if key is not None:
                    if name_parts:
                        key = (key, _path_tail(rel, name_parts))
                    groups.setdefault(key, ([], []))[side].append(rel)
        for key, (old_rels, new_rels) in groups.items():
            alone = len(old_rels) == 1 and len(new_rels) == 1
            if only_if_alone and not alone:
                continue
            found = list(zip(old_rels, new_rels))
            if one_per_hash and not alone:
                found = [] if key in paired_hashes else found[:1]
            for old_rel, new_rel in found:
                old_hash = olds.pop(old_rel)[0]
                if news.pop(new_rel)[0] == old_hash:
                    paired_hashes.add(old_hash)
                pairs.append((old_rel, new_rel))

    def match_by_name(evidence, only_if_alone: bool = False) -> None:
        for parts in range(deepest, 0, -1):
            match(evidence, parts, only_if_alone)

    match_by_name(identical)
    match(identical)
    match_by_name(fingerprint)
    # A cloud-only file has no fingerprint, and older versions did not refresh
    # one after writing tags, so the rest may be paired without it.
    match_by_name(size_and_time, only_if_alone=True)
    # The fingerprint covers only the start of a file. With neither name nor
    # time to go with it, it pairs no more than one photo of those that share it.
    match(fingerprint, one_per_hash=True)
    match(size_and_time, only_if_alone=True)
    return pairs


def scan_library(
    root: Path,
    db_path: Path,
    progress: Callable[[dict[str, int | bool]], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    quiet: bool = False,
) -> int:
    root = root.resolve()
    if not root.is_dir():
        # Without this, an unplugged drive or an unreachable share looks like a
        # library whose every photo was deleted, and the index is emptied.
        raise FileNotFoundError(f"The photo folder is not available: {root}")
    con = connect(db_path)
    started = utc_now()
    # A library moved or renamed since the last scan: its photos are where the
    # same relative paths now lead.
    stale = [(str(root / row["relative_path"]), row["id"]) for row in con.execute(
        "SELECT id, path, relative_path FROM assets WHERE in_review_bin=0")
        if row["path"] != str(root / row["relative_path"])]
    if stale:
        con.executemany("UPDATE OR IGNORE assets SET path=? WHERE id=?", stale)
        con.commit()
    known = {row["relative_path"]: row for row in con.execute(
        "SELECT id, relative_path, size_bytes, mtime_ns, content_hash, metadata_scanned, "
        "location_scanned, tags_scanned, date_scanned, visual_scanned, facets_scanned, in_review_bin FROM assets"
    )}
    known_by_hash: dict[str, list[str]] = {}
    known_by_stat: dict[tuple[int, int], list[str]] = {}

    def add_candidate(rel_text: str) -> None:
        row = known[rel_text]
        if row["content_hash"]:
            known_by_hash.setdefault(row["content_hash"], []).append(rel_text)
        known_by_stat.setdefault((row["size_bytes"], row["mtime_ns"]), []).append(rel_text)

    for rel_text, row in known.items():
        if not row["in_review_bin"]:
            add_candidate(rel_text)
    # Nothing is saved for these until the walk is over. Saved as new photos by
    # a scan that then paused or stopped, they could no longer be paired with
    # their old records, and the next scan would remove those, with their tags
    # and people.
    held: dict[str, _HeldFile] = {}
    seen: set[str] = set()
    counts: dict[str, int | bool | list] = {
        "scanned": 0, "changed": 0, "unchanged": 0, "removed": 0,
        "errors": 0, "placeholders": 0, "cancelled": False,
        "total_estimate": len(known),
        "error_details": [],
    }

    def report() -> None:
        if progress:
            progress(dict(counts))

    def record_error(path: Path, rel_text: str, exc: Exception) -> None:
        counts["errors"] += 1
        error_text = str(exc)[:1000]
        counts["error_details"].append({"path": rel_text, "error": error_text})
        try:
            con.execute(
                "UPDATE assets SET scan_error=? WHERE relative_path=?",
                (error_text, rel_text),
            )
        except Exception:
            pass
        print(f"ERROR\t{path}\t{exc}", file=sys.stderr)

    last_saved = time.monotonic()

    def index_file(path: Path, rel: Path, stat: os.stat_result, placeholder: bool, file_hash: str) -> None:
        nonlocal last_saved
        if _index_file(con, path, rel, stat, placeholder, file_hash):
            counts["changed"] += 1
            if (counts["changed"] % SCAN_SAVE_EVERY == 0
                    or time.monotonic() - last_saved >= SCAN_SAVE_SECONDS):
                con.commit()
                # SQLite does not queue writers: this is their chance.
                time.sleep(REMOVAL_PAUSE_SECONDS)
                last_saved = time.monotonic()

    def may_have_moved(stat: os.stat_result, file_hash: str) -> bool:
        # A photo already seen at its old path counts too: its file can be
        # moved before the walk is over.
        return file_hash in known_by_hash or (stat.st_size, stat.st_mtime_ns) in known_by_stat

    def hold(path: Path, rel: Path, stat: os.stat_result, placeholder: bool, file_hash: str) -> None:
        held[rel.as_posix()] = _HeldFile(
            path, rel, stat.st_size, stat.st_mtime_ns, file_hash,
            None if placeholder else extract_embedded_rating(path),
        )

    report()

    unreadable: list[Path] = []
    for path, rel in iter_media(root, unreadable):
        if should_cancel and should_cancel():
            counts["cancelled"] = True
            break
        counts["scanned"] += 1
        rel_text = rel.as_posix()
        seen.add(rel_text)
        try:
            stat = path.stat()
            old = known.get(rel_text)
            if old is not None and old["in_review_bin"]:
                # A file at a trashed photo's path is not that record unchanged.
                old = None
            placeholder = is_cloud_placeholder(stat, path)
            if placeholder:
                counts["placeholders"] += 1
            if (old and old["size_bytes"] == stat.st_size and old["mtime_ns"] == stat.st_mtime_ns
                    and (old["metadata_scanned"] or placeholder)
                    and (old["location_scanned"] or placeholder)
                    # Every readable file has a fingerprint. A record without
                    # one was saved from a failed read and holds nothing true.
                    and (old["content_hash"] or placeholder)):
                counts["unchanged"] += 1
                tags_due = (old["tags_scanned"] < EMBEDDED_TAGS_VERSION
                            and path.suffix.lower() in EMBEDDED_TAG_EXTENSIONS)
                if not placeholder and (
                        tags_due
                        or old["date_scanned"] < CAPTURE_DATE_VERSION
                        or old["visual_scanned"] < VISUAL_HASH_VERSION
                        or old["facets_scanned"] < FACETS_VERSION):
                    # A catch-up read of a held file would record blanks as done.
                    require_readable(path)
                    con.execute("UPDATE assets SET scan_error='' WHERE id=? AND scan_error<>''",
                                (int(old["id"]),))
                if not placeholder and old["date_scanned"] < CAPTURE_DATE_VERSION:
                    con.execute(
                        "UPDATE assets SET capture_date=?, date_scanned=? WHERE id=?",
                        (capture_date_for(path), CAPTURE_DATE_VERSION, int(old["id"])),
                    )
                    if counts["unchanged"] % 500 == 0:
                        con.commit()
                if not placeholder and old["visual_scanned"] < VISUAL_HASH_VERSION:
                    con.execute(
                        "UPDATE assets SET visual_hash=?, visual_scanned=? WHERE id=?",
                        (visual_hash(path), VISUAL_HASH_VERSION, int(old["id"])),
                    )
                    if counts["unchanged"] % 500 == 0:
                        con.commit()
                if not placeholder and old["facets_scanned"] < FACETS_VERSION:
                    store_facets(con, int(old["id"]), path)
                    if counts["unchanged"] % 500 == 0:
                        con.commit()
                if not placeholder and tags_due:
                    refresh_embedded_tags(con, int(old["id"]), path)
                    rebuild_search_row(con, int(old["id"]))
                    if counts["unchanged"] % 500 == 0:
                        con.commit()
                continue
            file_hash = "" if placeholder else content_hash(path)
            if old is None and may_have_moved(stat, file_hash):
                hold(path, rel, stat, placeholder, file_hash)
            else:
                if old is not None and (placeholder or file_hash):
                    # The file can still be moved before the walk is over, and
                    # is then matched on what it holds now.
                    known[rel_text] = dict(old, content_hash=file_hash,
                                           size_bytes=stat.st_size, mtime_ns=stat.st_mtime_ns)
                    add_candidate(rel_text)
                index_file(path, rel, stat, placeholder, file_hash)
        except Exception as exc:  # keep indexing the rest of the library
            record_error(path, rel_text, exc)
        if int(counts["scanned"]) % 100 == 0:
            report()

    if not counts["cancelled"]:
        missing = {rel for rel, row in known.items() if not row["in_review_bin"]} - seen
        blocked = _unreadable_folders(root, unreadable)
        if "." in blocked or (missing and not seen):
            # The top folder could not be read, or it came back with no photos
            # at all while the index holds some. Either is far more likely to be
            # a drive or share that is not really there than every photo being
            # deleted, so the index is left exactly as it was.
            con.close()
            raise OSError(
                f"No photos could be read from {root}. The folder may be offline or "
                "empty, so the existing index was left unchanged."
            )
        if blocked:
            # Photos inside a folder that could not be listed were not seen,
            # which does not mean they are gone.
            missing = {rel for rel in missing if not any(
                rel == folder or rel.startswith(folder + "/") for folder in blocked
            )}
            for folder in blocked:
                counts["errors"] += 1
                counts["error_details"].append({
                    "path": folder,
                    "error": "This folder could not be read. Its photos were left in the index.",
                })
        if len(_pair_moved_files(known, missing, held)) < len(missing):
            # A photo moved during the walk into a folder already listed was
            # seen in neither place. Look once more before its record, with its
            # tags and people, is removed.
            con.commit()
            for path, rel in iter_media(root):
                if should_cancel and should_cancel():
                    counts["cancelled"] = True
                    break
                rel_text = rel.as_posix()
                if rel_text in seen:
                    continue
                if rel_text in known:
                    missing.discard(rel_text)
                    continue
                try:
                    stat = path.stat()
                    placeholder = is_cloud_placeholder(stat, path)
                    file_hash = "" if placeholder else content_hash(path)
                    # Any other file that appeared is left for the next scan.
                    if may_have_moved(stat, file_hash):
                        counts["scanned"] += 1
                        counts["placeholders"] += int(placeholder)
                        hold(path, rel, stat, placeholder, file_hash)
                except Exception as exc:
                    record_error(path, rel_text, exc)

    if not counts["cancelled"]:
        # Photos seen at their old path whose files have left it since.
        possible = set(chain.from_iterable(chain(
            (known_by_hash.get(key, ()) for key in {item.content_hash for item in held.values()}),
            (known_by_stat.get(key, ()) for key in {(item.size_bytes, item.mtime_ns) for item in held.values()}),
        )))
        left = {rel for rel in possible & seen if _is_gone(root / rel)}
        if held and (missing or left):
            con.commit()
            # The remapping is one transaction, with no save or pause inside
            # it: a later scan could not pair up whatever was left over.
            con.execute("BEGIN IMMEDIATE")
            # The index was read before the walk. A photo trashed, removed or
            # renamed since then is not pointed anywhere else, and a path that
            # has gained a record since then is not given to another.
            rows = con.execute("SELECT id, relative_path, in_review_bin FROM assets").fetchall()
            current = {row["relative_path"]: row["id"] for row in rows if not row["in_review_bin"]}
            taken = {row["relative_path"] for row in rows}
            movable = [rel for rel in missing | left
                       if current.get(rel) == known[rel]["id"] and (rel in missing or _is_gone(root / rel))]
            pairs = _pair_moved_files(
                known, movable, {rel: item for rel, item in held.items() if rel not in taken})
            for old_rel, new_rel in pairs:
                item = held.pop(new_rel)
                old_id = int(known[old_rel]["id"])
                new_path = str(root / new_rel)
                new_folder = str(Path(new_rel).parent.as_posix())
                new_filename = Path(new_rel).name
                con.execute(
                    """UPDATE assets SET path=?, relative_path=?, folder=?, filename=?, extension=?,
                       content_hash=?, scan_error='', semantic_error='' WHERE id=?""",
                    (new_path, new_rel, new_folder, new_filename, Path(new_rel).suffix.lower(),
                     item.content_hash, old_id),
                )
                # These are keyed by path, not by photo, so they would
                # otherwise stay behind at the old path: the subject would
                # be cleared, removed tags would return, and the last write
                # could no longer be restored.
                # What was recorded at the old path holds what reading the file
                # cannot know -- a rating set or cleared here -- so it replaces
                # anything at the new path, and the two are then settled against
                # the file again.
                had_rating_history = bool(con.execute(
                    "SELECT 1 FROM asset_ratings WHERE relative_path=? "
                    "UNION SELECT 1 FROM asset_rating_sync WHERE relative_path=?", (old_rel, old_rel)
                ).fetchone())
                if had_rating_history:
                    for table in ("asset_ratings", "asset_rating_sync"):
                        con.execute(f"DELETE FROM {table} WHERE relative_path=?", (new_rel,))
                for table in ("asset_annotations", "asset_tag_exclusions", "asset_ratings", "asset_rating_sync"):
                    con.execute(f"UPDATE OR IGNORE {table} SET relative_path=? WHERE relative_path=?",
                                (new_rel, old_rel))
                if item.rating is not None:
                    sync_rating_from_file(con, new_rel, item.rating)
                con.execute("UPDATE metadata_publications SET relative_path=? WHERE relative_path=?",
                            (new_rel, old_rel))
                apply_asset_annotation(con, old_id, new_rel)
                folder_names = [r[0] for r in con.execute(
                    "SELECT tag FROM folder_tags WHERE folder=?", (new_folder,)
                )]
                if not folder_names:
                    inferred = inferred_folder_tags(con, new_folder)
                    if inferred:
                        for tag in inferred:
                            con.execute("INSERT OR IGNORE INTO folder_tags(folder,tag) VALUES(?,?)", (new_folder, tag))
                        folder_names = inferred
                set_source_tags(con, old_id, "folder_rule", folder_names)
                rebuild_search_row(con, old_id)
                missing.discard(old_rel)
            con.commit()
            counts["changed"] += len(pairs)
        # The held files that were paired with nothing are new photos after all.
        for number, (rel_text, item) in enumerate(held.items(), 1):
            if should_cancel and should_cancel():
                counts["cancelled"] = True
                break
            try:
                if item.path.is_file():
                    stat = item.path.stat()
                    placeholder = is_cloud_placeholder(stat, item.path)
                    index_file(item.path, item.rel, stat, placeholder,
                               "" if placeholder else content_hash(item.path))
            except Exception as exc:
                record_error(item.path, rel_text, exc)
            if number % 100 == 0:
                report()

    if not counts["cancelled"]:
        counts["removing_total"] = len(missing)
        report()
        # Everything up to here is saved, so that removal holds the write lock
        # for one batch at a time.
        con.commit()
        remove_ids = sorted(int(known[rel_text]["id"]) for rel_text in missing)
        if len(remove_ids) >= LARGE_REMOVAL:
            # Their people, faces and captions exist only in the catalog, and a
            # half-synced or moved folder looks exactly like deleted photos.
            try:
                saved = catalog_backups.create(db_path, "removal")
            except (OSError, ValueError, sqlite3.Error) as exc:
                con.close()
                raise OSError(
                    f"{len(remove_ids):,} photos are missing, but the database could not be backed up "
                    f"first, so they were left in the index: {exc}") from exc
            console_log(f"Photo locations: {len(remove_ids):,} photos are gone; "
                        f"the database was backed up first as {saved.name}")
        for start in range(0, len(remove_ids), REMOVAL_BATCH):
            if start:
                time.sleep(REMOVAL_PAUSE_SECONDS)
            if should_cancel and should_cancel():
                counts["cancelled"] = True
                break
            counts["removed"] += _remove_missing_assets(con, remove_ids[start:start + REMOVAL_BATCH])
            report()

    con.execute(
        """INSERT INTO runs(started_at, finished_at, scanned, changed, unchanged, removed, errors, cancelled)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (started, utc_now(), counts["scanned"], counts["changed"], counts["unchanged"], counts["removed"],
         counts["errors"], int(bool(counts["cancelled"]))),
    )
    con.commit()
    con.close()
    report()
    if not quiet:
        print("\n".join(f"{key}: {value}" for key, value in counts.items()))
    if counts["cancelled"]:
        return 3
    return 0 if counts["errors"] == 0 else 2


def ocr_is_available() -> bool:
    """Text recognition drives the built-in Windows OCR engine."""
    return sys.platform == "win32"


def pending_scan_counts(db_path: Path, semantic_model: str | None = None) -> dict[str, int]:
    """Return how many photos each scan has waiting for an automatic pass.

    A photo counts only when that scan would pick it up and has not already
    failed on it. Videos, camera RAW files and formats a scan cannot open are
    never finished by it, so counting them would start the scan on every
    check with nothing to do; a failed photo would do the same.

    With ``semantic_model`` named, meaning search counts photos not yet
    indexed by that model. OCR counts as nothing pending where it cannot run.
    """
    skipped = sorted(unsupported_image_extensions() | {".gif"})
    image = "a.media_type='image' AND a.metadata_scanned=1 AND a.in_review_bin=0"
    openable = f"{image} AND a.extension NOT IN ({','.join('?' for _ in skipped)})"
    con = connect(db_path)
    try:
        ocr = 0 if not ocr_is_available() else int(con.execute(
            f"""SELECT COUNT(*) FROM text_data x JOIN assets a ON a.id=x.asset_id
                WHERE {image} AND x.ocr_scanned=0 AND x.ocr_error=''"""
        ).fetchone()[0])
        face = int(con.execute(
            f"""SELECT COUNT(*) FROM assets a
                WHERE {openable} AND a.face_scanned=0 AND a.face_scan_error=''""",
            skipped,
        ).fetchone()[0])
        semantic = int(con.execute(
            f"""SELECT COUNT(*) FROM assets a
                WHERE {openable} AND a.semantic_error=''
                  AND NOT EXISTS (SELECT 1 FROM semantic_embeddings e
                                  WHERE e.asset_id=a.id AND (? IS NULL OR e.model=?))""",
            (*skipped, semantic_model, semantic_model),
        ).fetchone()[0])
    except Exception:
        return {"ocr": 0, "semantic": 0, "face": 0}
    finally:
        con.close()
    return {"ocr": ocr, "semantic": semantic, "face": face}


def import_folder_tags(db_path: Path, csv_path: Path) -> int:
    con = connect(db_path)
    imported = 0
    affected_folders = {row[0] for row in con.execute("SELECT DISTINCT folder FROM folder_tags")}
    con.execute("DELETE FROM folder_tags")
    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            folder = row["folder"].strip().replace("\\", "/")
            affected_folders.add(folder)
            for tag in (part.strip() for part in row["tags"].split(";")):
                if tag:
                    con.execute("INSERT OR IGNORE INTO folder_tags(folder, tag) VALUES (?, ?)", (folder, tag))
                    imported += 1
    # Apply rules only to folders affected by the old or new rule set.
    if affected_folders:
        placeholders = ",".join("?" for _ in affected_folders)
        assets = con.execute(
            f"SELECT id, folder FROM assets WHERE folder IN ({placeholders})", tuple(affected_folders)
        ).fetchall()
        for asset in assets:
            tags = [r[0] for r in con.execute("SELECT tag FROM folder_tags WHERE folder = ?", (asset["folder"],))]
            set_source_tags(con, int(asset["id"]), "folder_rule", tags)
            rebuild_search_row(con, int(asset["id"]))
    con.commit()
    con.close()
    print(f"folder tags imported: {imported}")
    return 0


def import_asset_annotations(db_path: Path, csv_path: Path) -> int:
    """Import per-photo subjects and tags without changing the media files."""
    con = connect(db_path)
    old_paths = {row[0] for row in con.execute("SELECT relative_path FROM asset_annotations")}
    new_rows: list[tuple[str, str, str]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            relative_path = row["relative_path"].strip().replace("\\", "/")
            if relative_path:
                new_rows.append((relative_path, row.get("subject", "").strip(), row.get("tags", "").strip()))
    new_paths = {row[0] for row in new_rows}
    con.execute("DELETE FROM asset_annotations")
    con.executemany(
        "INSERT INTO asset_annotations(relative_path, subject, tags) VALUES (?, ?, ?)", new_rows
    )
    affected = old_paths | new_paths
    if affected:
        placeholders = ",".join("?" for _ in affected)
        assets = con.execute(
            f"SELECT id, relative_path FROM assets WHERE relative_path IN ({placeholders})", tuple(affected)
        ).fetchall()
        for asset in assets:
            apply_asset_annotation(con, int(asset["id"]), asset["relative_path"])
            rebuild_search_row(con, int(asset["id"]))
    con.commit()
    con.close()
    print(f"asset annotations imported: {len(new_rows)}")
    return 0


def query(db_path: Path, terms: str, limit: int) -> int:
    con = connect(db_path)
    rows = con.execute(
        """
        SELECT a.relative_path, a.capture_date,
               COALESCE(GROUP_CONCAT(DISTINCT t.name), '') AS tags
        FROM search_fts s
        JOIN assets a ON a.id = s.asset_id
        LEFT JOIN asset_tags at ON at.asset_id = a.id
        LEFT JOIN tags t ON t.id = at.tag_id
        WHERE search_fts MATCH ?
        GROUP BY a.id
        ORDER BY a.capture_date DESC, a.relative_path
        LIMIT ?
        """,
        (terms, limit),
    ).fetchall()
    for row in rows:
        print(f"{row['capture_date'] or ''}\t{row['relative_path']}\t{row['tags']}")
    print(f"matches: {len(rows)}")
    con.close()
    return 0


def stats(db_path: Path) -> int:
    con = connect(db_path)
    values = {
        "assets": con.execute("SELECT COUNT(*) FROM assets WHERE in_review_bin=0").fetchone()[0],
        "images": con.execute("SELECT COUNT(*) FROM assets WHERE media_type='image' AND in_review_bin=0").fetchone()[0],
        "videos": con.execute("SELECT COUNT(*) FROM assets WHERE media_type='video' AND in_review_bin=0").fetchone()[0],
        "raw_files": con.execute("SELECT COUNT(*) FROM assets WHERE media_type='raw' AND in_review_bin=0").fetchone()[0],
        "review_bin": con.execute("SELECT COUNT(*) FROM assets WHERE in_review_bin=1").fetchone()[0],
        "tags": con.execute("SELECT COUNT(*) FROM tags").fetchone()[0],
        "tag_assignments": con.execute("SELECT COUNT(*) FROM asset_tags").fetchone()[0],
        "ocr_assets": con.execute("SELECT COUNT(*) FROM text_data WHERE ocr_text <> ''").fetchone()[0],
        "face_embeddings": con.execute("SELECT COUNT(*) FROM face_embeddings").fetchone()[0],
    }
    for key, value in values.items():
        print(f"{key}: {value}")
    con.close()
    return 0


def run_windows_ocr(script: Path, path: str) -> tuple[str, str, str | None]:
    command = [
        r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
        "-InputFile", path,
    ]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120
        )
    except Exception as exc:
        return path, "", str(exc)
    if completed.returncode != 0:
        return path, "", (completed.stderr or f"exit {completed.returncode}").strip()
    return path, " ".join(completed.stdout.split()), None


def ocr_assets(
    db_path: Path,
    since: str | None,
    workers: int,
    progress: Callable[[dict[str, int | bool]], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    quiet: bool = False,
    rescan: bool = False,
) -> int:
    """Read text out of photos.

    By default only photos that have never been read are processed. With
    ``rescan`` set, photos that were already read are read again -- the
    deliberate re-run, rather than "new files only".
    """
    con = connect(db_path)
    sql = """
        SELECT a.id, a.path, a.relative_path FROM assets a
        JOIN text_data x ON x.asset_id = a.id
        WHERE a.media_type='image' AND a.metadata_scanned=1
    """
    params: list[str] = []
    if not rescan:
        sql += " AND x.ocr_scanned=0"
    if since:
        # Validation also prevents surprising lexical date comparisons.
        dt.date.fromisoformat(since)
        sql += " AND a.capture_date >= ?"
        params.append(since)
    sql += " ORDER BY a.capture_date, a.relative_path"
    rows = con.execute(sql, params).fetchall()
    script = Path(__file__).with_name("windows_ocr.ps1")
    counts: dict[str, object] = {
        "total": len(rows), "attempted": 0, "with_text": 0,
        "errors": 0, "cancelled": False, "failures": [],
    }
    paths_by_id = {int(row["id"]): row["relative_path"] for row in rows}

    def report() -> None:
        if progress:
            copy = dict(counts)
            copy["failures"] = list(counts["failures"])
            progress(copy)

    worker_count = max(1, workers)
    pending_rows = iter(rows)
    report()
    with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as pool:
        futures: dict[concurrent.futures.Future, tuple[int, str]] = {}

        def submit_next() -> bool:
            try:
                row = next(pending_rows)
            except StopIteration:
                return False
            asset_id, path = int(row["id"]), str(row["path"])
            futures[pool.submit(run_windows_ocr, script, path)] = (asset_id, path)
            return True

        for _ in range(min(worker_count, len(rows))):
            submit_next()
        while futures:
            if should_cancel and should_cancel():
                counts["cancelled"] = True
                for future in futures:
                    future.cancel()
                break
            done, _ = concurrent.futures.wait(
                futures, return_when=concurrent.futures.FIRST_COMPLETED
            )
            for future in done:
                asset_id, expected_path = futures.pop(future)
                path, text, error = future.result()
                counts["attempted"] += 1
                if error:
                    counts["errors"] += 1
                    con.execute(
                        "UPDATE text_data SET ocr_error=? WHERE asset_id=?",
                        (error[:1000], asset_id),
                    )
                    if len(counts["failures"]) < 200:
                        counts["failures"].append({
                            "path": paths_by_id.get(asset_id, path or expected_path),
                            "full_path": path or expected_path,
                            "error": error[:1000],
                        })
                    if not quiet:
                        print(f"OCR_ERROR\t{path or expected_path}\t{error}", file=sys.stderr)
                else:
                    if text:
                        counts["with_text"] += 1
                    con.execute(
                        "UPDATE text_data SET ocr_text=?,ocr_scanned=1,ocr_error='' WHERE asset_id=?",
                        (text, asset_id),
                    )
                    rebuild_search_row(con, asset_id)
                # Saved photo by photo: reading the next one takes long
                # enough to keep every other change waiting.
                con.commit()
                if int(counts["attempted"]) % 20 == 0 and not quiet:
                    print(f"ocr progress: {counts['attempted']}/{len(rows)}", file=sys.stderr)
                report()
                if not (should_cancel and should_cancel()):
                    submit_next()
            if should_cancel and should_cancel():
                counts["cancelled"] = True
                for future in futures:
                    future.cancel()
                break
    con.commit()
    con.close()
    report()
    if not quiet:
        print(f"ocr attempted: {counts['attempted']}")
        print(f"ocr with text: {counts['with_text']}")
        print(f"ocr errors: {counts['errors']}")
        print(f"ocr cancelled: {counts['cancelled']}")
    if counts["cancelled"]:
        return 3
    return 0 if counts["errors"] == 0 else 2


def import_face_db(db_path: Path, tsv_path: Path) -> int:
    con = connect(db_path)
    imported = remapped = unmatched = errors = 0
    with tsv_path.open("r", encoding="utf-8", errors="replace", newline="") as stream:
        for line_number, line in enumerate(stream, 1):
            try:
                fields = line.rstrip("\r\n").split("\t")
                if len(fields) == 4:
                    source_id, relative_path, marker, vector_text = fields
                    bounds = (None, None, None, None)
                elif len(fields) == 8:
                    source_id, relative_path, marker, *box_text, vector_text = fields
                    bounds = tuple(float(value) for value in box_text)
                    if not (0 <= bounds[0] < bounds[2] <= 1 and 0 <= bounds[1] < bounds[3] <= 1):
                        raise ValueError("face bounds must be normalized values between 0 and 1")
                else:
                    raise ValueError("expected 4 columns, or 8 columns including normalized face bounds")
                relative_path = relative_path.replace("\\", "/")
                vector = array.array("f", (float(value) for value in vector_text.split(",")))
                asset = con.execute("SELECT id FROM assets WHERE relative_path = ?", (relative_path,)).fetchone()
                asset_id = int(asset[0]) if asset else None
                if asset_id is None:
                    candidates = con.execute(
                        "SELECT id FROM assets WHERE filename = ?", (Path(relative_path).name,)
                    ).fetchall()
                    if len(candidates) == 1:
                        asset_id = int(candidates[0][0])
                        remapped += 1
                if asset_id is None:
                    unmatched += 1
                con.execute(
                    """
                    INSERT INTO face_embeddings(source, source_face_id, asset_id, relative_path,
                                                gender_marker, dimensions, embedding_f32,
                                                box_left,box_top,box_right,box_bottom)
                    VALUES ('recovered_claude_2026', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source, source_face_id) DO UPDATE SET
                        asset_id=excluded.asset_id, relative_path=excluded.relative_path,
                        gender_marker=excluded.gender_marker, dimensions=excluded.dimensions,
                        embedding_f32=excluded.embedding_f32,
                        box_left=COALESCE(excluded.box_left,face_embeddings.box_left),
                        box_top=COALESCE(excluded.box_top,face_embeddings.box_top),
                        box_right=COALESCE(excluded.box_right,face_embeddings.box_right),
                        box_bottom=COALESCE(excluded.box_bottom,face_embeddings.box_bottom)
                    """,
                    (int(source_id), asset_id, relative_path, marker, len(vector), vector.tobytes(), *bounds),
                )
                imported += 1
            except Exception as exc:
                errors += 1
                print(f"FACE_IMPORT_ERROR\tline {line_number}\t{exc}", file=sys.stderr)
    con.commit()
    con.close()
    print(f"face embeddings imported: {imported}")
    print(f"face paths uniquely remapped: {remapped}")
    print(f"face paths unmatched: {unmatched}")
    print(f"face import errors: {errors}")
    return 0 if errors == 0 else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {APP_NAME} {APP_VERSION}")
    parser.add_argument("--db", type=Path, default=libraries_root() / "default.sqlite3")
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("scan", help="incrementally scan a media library")
    scan.add_argument("root", type=Path)
    seed = sub.add_parser("import-folder-tags", help="import folder tag rules from CSV")
    seed.add_argument("csv", type=Path)
    annotations = sub.add_parser("import-asset-annotations", help="import per-photo subjects and tags from CSV")
    annotations.add_argument("csv", type=Path)
    search = sub.add_parser("query", help="full-text search")
    search.add_argument("terms")
    search.add_argument("--limit", type=int, default=100)
    ocr = sub.add_parser("ocr", help="run local Windows OCR on indexed local images")
    ocr.add_argument("--since", help="only assets captured on or after YYYY-MM-DD")
    ocr.add_argument("--workers", type=int, default=4)
    faces = sub.add_parser("import-face-db", help="preserve recovered TSV face embeddings")
    faces.add_argument("tsv", type=Path)
    sub.add_parser("stats", help="show index statistics")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "scan":
        return scan_library(args.root, args.db)
    if args.command == "import-folder-tags":
        return import_folder_tags(args.db, args.csv)
    if args.command == "import-asset-annotations":
        return import_asset_annotations(args.db, args.csv)
    if args.command == "query":
        return query(args.db, args.terms, args.limit)
    if args.command == "ocr":
        return ocr_assets(args.db, args.since, args.workers)
    if args.command == "import-face-db":
        return import_face_db(args.db, args.tsv)
    if args.command == "stats":
        return stats(args.db)
    raise AssertionError(args.command)


if __name__ == "__main__":
    raise SystemExit(main())
