"""Camera upload auto-ingest pipeline.

Watches a configurable source folder for new photos, scans them for metadata,
auto-tags using recognized faces, detected text, and EXIF data, then sorts them
into the organized collection folder using configurable rules.

Safety principles:
- Never deletes originals — files are moved, not copied-then-deleted
- Handles partial uploads by checking file stability (size unchanged after delay)
- Handles filename collisions by appending a numeric suffix
- Logs every action for auditability
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import threading
import time
from pathlib import Path
from typing import Callable

import file_moves
from console_log import log as console_log
from app_paths import data_root
from photo_index import (
    MEDIA_EXTENSIONS,
    capture_date_for,
    is_cloud_placeholder,
    media_type,
)


def ingest_log_path() -> Path:
    """Resolved per call so the log follows the configured data folder."""
    return data_root() / "ingest-log.json"
STABILITY_SECONDS = 5


def _capture_date(path: Path) -> dt.datetime | None:
    """When the file was taken: the photo's own EXIF time first, then the date
    the library scan would give it (a video's or RAW file's header, or a date in
    the file name), and only then the file's modification time."""
    if media_type(path) == "image":
        try:
            from PIL import Image, ExifTags
            with Image.open(path) as img:
                exif = img.getexif()
                for tag_id, value in exif.items():
                    tag = ExifTags.TAGS.get(tag_id, "")
                    if tag in ("DateTimeOriginal", "DateTime", "DateTimeDigitized"):
                        return dt.datetime.strptime(str(value), "%Y:%m:%d %H:%M:%S")
        except Exception:
            pass  # EXIF extraction is best-effort; fall through
    try:
        day = capture_date_for(path)
        if day:
            return dt.datetime.combine(dt.date.fromisoformat(day), dt.time.min)
    except Exception:
        pass  # header reading is best-effort; fall through to mtime
    try:
        return dt.datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return dt.datetime.now()


DEFAULT_TEMPLATE = "{year}/{year}_{month}_{day}"


def _apply_sorting_rules(
    path: Path,
    capture: dt.datetime,
    rules: list[dict[str, str]],
    default_template: str = "",
) -> str:
    """Determine the destination subfolder for a file based on sorting rules.

    Rules are checked in order. Each rule has a 'match' pattern and a
    'destination' template. If no rule matches, the default date-based
    template is used.
    """
    filename = path.name.lower()
    for rule in rules:
        match_pattern = rule.get("match", "").strip().lower()
        destination = rule.get("destination", "").strip()
        if match_pattern and destination and match_pattern in filename:
            return _expand_template(destination, capture)
    return _expand_template(default_template or DEFAULT_TEMPLATE, capture)


def _expand_template(template: str, capture: dt.datetime) -> str:
    return template.format(
        year=capture.strftime("%Y"),
        month=capture.strftime("%m"),
        day=capture.strftime("%d"),
        hour=capture.strftime("%H"),
        minute=capture.strftime("%M"),
    )


def _log_action(action: dict) -> None:
    """Append an action record to the ingest log."""
    ingest_log_path().parent.mkdir(parents=True, exist_ok=True)
    with open(ingest_log_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(action) + "\n")


def log_rename(old: Path, new: Path) -> None:
    """Record that an imported folder was renamed, so it is still listed."""
    _log_action({
        "action": "renamed",
        "source": str(old),
        "destination": str(new),
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
    })


def log_rename_failure(folder: Path, error: str) -> None:
    _log_action({
        "action": "error",
        "source": str(folder),
        "error": f"Folder not renamed. {error}",
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
    })


def _settled(paths: list[Path]) -> list[Path]:
    """The files whose size did not change over one shared wait, meaning their
    upload has finished. One wait covers the whole batch rather than one per
    file."""
    first: dict[Path, int] = {}
    for path in paths:
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size:
            first[path] = size
    if first and STABILITY_SECONDS:
        time.sleep(STABILITY_SECONDS)
    settled = []
    for path, size in first.items():
        try:
            if path.stat().st_size == size:
                settled.append(path)
        except OSError:
            continue
    return settled


class IngestPipeline:
    """Background pipeline that watches a source folder and sorts new photos."""

    def __init__(
        self,
        source_folder: str = "",
        destination_folder: str = "",
        rules: list[dict[str, str]] | None = None,
        default_template: str = "",
        interval_minutes: int = 10,
        on_file_ingested: Callable[[str, str], None] | None = None,
        on_batch_complete: Callable[[int], None] | None = None,
        is_already_in_library: Callable[[Path], bool] | None = None,
    ):
        self._source = Path(source_folder) if source_folder else None
        self._destination = Path(destination_folder) if destination_folder else None
        self._rules = rules or []
        self._default_template = default_template or DEFAULT_TEMPLATE
        self._interval = max(5, interval_minutes) * 60
        self._on_file_ingested = on_file_ingested
        self._on_batch_complete = on_batch_complete
        self._is_already_in_library = is_already_in_library
        self._reported_known: set[tuple[str, int]] = set()
        self._timer: threading.Timer | None = None
        self._running = False
        self._lock = threading.Lock()
        # Held while a file is placed, so a destination folder cannot be
        # renamed between choosing it and moving the file in.
        self.files_lock = threading.Lock()
        self._stats: dict[str, int] = {"imported": 0, "errors": 0, "already_in_library": 0}

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            if not self._source or not self._destination:
                return
            self._running = True
            self._schedule_next(delay=5)

    def stop(self) -> None:
        with self._lock:
            self._running = False
            if self._timer:
                self._timer.cancel()
                self._timer = None

    def update_config(
        self,
        source_folder: str = "",
        destination_folder: str = "",
        rules: list[dict[str, str]] | None = None,
        default_template: str = "",
        interval_minutes: int | None = None,
    ) -> None:
        with self._lock:
            self._source = Path(source_folder) if source_folder else None
            self._destination = Path(destination_folder) if destination_folder else None
            if rules is not None:
                self._rules = rules
            self._default_template = default_template or DEFAULT_TEMPLATE
            if interval_minutes is not None:
                self._interval = max(5, interval_minutes) * 60
                if self._running and self._timer:
                    self._timer.cancel()
                    self._schedule_next()

    def run_once(self) -> dict[str, int]:
        """Run one processing pass immediately and return stats delta."""
        before = dict(self._stats)
        self._process_source()
        delta = {
            k: self._stats[k] - before.get(k, 0)
            for k in self._stats
        }
        if delta.get("imported") and self._on_batch_complete:
            self._on_batch_complete(delta["imported"])
        return delta

    def _schedule_next(self, delay: int | None = None) -> None:
        self._timer = threading.Timer(delay if delay is not None else self._interval, self._on_tick)
        self._timer.daemon = True
        self._timer.start()

    def _on_tick(self) -> None:
        with self._lock:
            if not self._running:
                return
        console_log("Auto-import: checking for new photos")
        before = dict(self._stats)
        try:
            self._process_source()
        except Exception as exc:
            console_log(f"Auto-import: error during processing — {exc}")
        imported = self._stats["imported"] - before.get("imported", 0)
        errors = self._stats["errors"] - before.get("errors", 0)
        if imported or errors:
            console_log(f"Auto-import: {imported} imported, {errors} errors")
            if imported and self._on_batch_complete:
                self._on_batch_complete(imported)
        else:
            console_log("Auto-import: no new photos found")
        with self._lock:
            if self._running:
                self._schedule_next()

    def _find_existing_folder(self, subfolder: str) -> Path:
        """Match an existing folder with the same date prefix.

        If the template produces '2026/2026_08_22' but a folder named
        '2026/2026_08_22 - Beach Day' already exists, use that instead.
        """
        dest_dir = self._destination / subfolder
        if dest_dir.exists():
            return dest_dir
        parent = dest_dir.parent
        leaf = dest_dir.name
        if parent.is_dir():
            for existing in parent.iterdir():
                if existing.is_dir() and existing.name.startswith(leaf):
                    return existing
        return dest_dir

    def _is_known(self, path: Path) -> bool:
        """True when a byte-identical copy is already in the library. The file
        is left where it is and reported once, not on every pass."""
        if not self._is_already_in_library:
            return False
        try:
            known = self._is_already_in_library(path)
        except Exception:
            return False
        if not known:
            return False
        self._stats["already_in_library"] += 1
        try:
            key = (str(path), path.stat().st_mtime_ns)
        except OSError:
            return True
        if key not in self._reported_known:
            self._reported_known.add(key)
            console_log(f"Auto-import: already in the library, left in place — {path.name}")
            _log_action({
                "action": "skip_duplicate",
                "source": str(path),
                "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
            })
        return True

    def _process_source(self) -> None:
        if not self._source or not self._source.is_dir():
            return
        if not self._destination:
            return
        self._destination.mkdir(parents=True, exist_ok=True)

        candidates = []
        placeholders = 0
        for path in sorted(self._source.iterdir()):
            if not path.is_file():
                continue
            if path.suffix.lower() not in MEDIA_EXTENSIONS:
                continue
            if path.name.startswith("."):
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            try:
                if is_cloud_placeholder(stat, path):
                    placeholders += 1
                    continue
            except Exception:
                pass  # cloud-placeholder detection is best-effort
            candidates.append(path)

        if placeholders:
            console_log(f"Auto-import: skipped {placeholders} cloud-only files (not downloaded)")
        if not candidates:
            return

        console_log(f"Auto-import: found {len(candidates)} photos to check")

        settled = _settled(candidates)
        settled_set = set(settled)
        for path in candidates:
            if path not in settled_set:
                console_log(f"Auto-import: skipped {path.name} (still uploading)")
        for path in settled:
            if self._is_known(path):
                continue
            with self.files_lock:
                self._place(path)

    def _place(self, path: Path) -> None:
        """Move one new file into its destination folder."""
        capture = _capture_date(path)
        subfolder = _apply_sorting_rules(path, capture, self._rules, self._default_template)
        dest_dir = self._find_existing_folder(subfolder)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / path.name

        if dest_path.exists():
            try:
                if path.stat().st_size == dest_path.stat().st_size:
                    console_log(f"Auto-import: already exists — {path.name}")
                    return
            except OSError:
                pass
            counter = 1
            while dest_path.exists():
                dest_path = dest_dir / f"{path.stem}_{counter}{path.suffix}"
                counter += 1

        try:
            file_moves.safe_move(path, dest_path)
            self._stats["imported"] += 1
            actual_subfolder = dest_dir.relative_to(self._destination).as_posix()
            console_log(f"Auto-import: imported {path.name} → {actual_subfolder}")
            _log_action({
                "action": "imported",
                "source": str(path),
                "destination": str(dest_path),
                "capture_date": capture.isoformat() if capture else None,
                "subfolder": actual_subfolder,
                "planned": subfolder,
                "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
            })
            if self._on_file_ingested:
                self._on_file_ingested(str(path), str(dest_path))
        except (OSError, shutil.Error) as exc:
            self._stats["errors"] += 1
            console_log(f"Auto-import: error — {path.name}: {exc}")
            _log_action({
                "action": "error",
                "source": str(path),
                "error": str(exc),
                "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
            })

    def status(self) -> dict[str, object]:
        return {
            "enabled": self._running,
            "source": str(self._source) if self._source else "",
            "destination": str(self._destination) if self._destination else "",
            "rules_count": len(self._rules),
            "stats": dict(self._stats),
        }
