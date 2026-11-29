"""Manage the safety copies taken before LensLedger writes into a photo.

Every embedded write copies the whole photo first, so the copies are the same
order of size as the library itself. Left alone they grow without limit on the
same disk as the photos they protect, which is how a safety measure turns into
the thing that fills the drive. This module measures them, keeps them inside a
budget, and answers whether there is room before a run starts.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import shutil
from pathlib import Path

# Headroom left free after a run, so filling the disk is never the outcome of
# pressing a button in LensLedger.
FREE_SPACE_MARGIN_BYTES = 2 * 1024 ** 3

BACKUP_SUFFIXES = (".before-", ".before-people-", ".before-write-tags-", ".before-repair-",
                   ".before-sidecar-removal-", ".before-restore-")


# NTFS and most other filesystems cap one path component at 255 characters.
MAX_NAME_LENGTH = 255


def backup_name(stem: str, label: str, timestamp: str, suffix: str) -> str:
    """Safety-copy filename for a photo, shortened to fit the filesystem limit.

    A photo whose own name is already near the limit would otherwise get a
    backup name the OS rejects, and the write would fail before it started.
    A shortened stem keeps a hash of the full one so two long names that share
    a prefix still get distinct copies.
    """
    tail = f".{label}{timestamp}{suffix}"
    name = f"{stem}{tail}"
    if len(name) <= MAX_NAME_LENGTH:
        return name
    marker = "~" + hashlib.sha256(stem.encode("utf-8")).hexdigest()[:10]
    keep = max(0, MAX_NAME_LENGTH - len(tail) - len(marker))
    return f"{stem[:keep].rstrip(' .')}{marker}{tail}"


def _is_backup(path: Path) -> bool:
    return ".before-" in path.name


_COPY_TIME = re.compile(r"\.before-(?:[a-z]+-)*(\d{8}T\d{6})(\d{0,6})Z", re.IGNORECASE)


def copy_time(path: Path, stat: os.stat_result | None = None) -> float:
    """When a safety copy was made, as a POSIX timestamp.

    The copy keeps the photo's own modification time, so that time says how old
    the photo is, not how old the copy is: a copy of a three-year-old photo would
    look three years old the moment it was made. The name carries the moment of
    the copy, so that is used; the file time is only the fallback for a name
    that does not.
    """
    matches = _COPY_TIME.findall(path.name)
    if matches:
        stamp, micro = matches[-1]
        try:
            moment = dt.datetime.strptime(stamp, "%Y%m%dT%H%M%S").replace(tzinfo=dt.timezone.utc)
            return moment.timestamp() + (int(micro.ljust(6, "0")) / 1_000_000 if micro else 0)
        except ValueError:
            pass
    return (stat or path.stat()).st_mtime


def usage(backup_root: Path) -> dict[str, object]:
    """Total size, count and age span of the safety copies kept on disk."""
    total = 0
    count = 0
    oldest: float | None = None
    newest: float | None = None
    if backup_root.is_dir():
        for path in backup_root.rglob("*"):
            if not path.is_file() or not _is_backup(path):
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            total += stat.st_size
            count += 1
            made = copy_time(path, stat)
            oldest = made if oldest is None else min(oldest, made)
            newest = made if newest is None else max(newest, made)
    return {
        "bytes": total,
        "count": count,
        "oldest": dt.datetime.fromtimestamp(oldest, dt.timezone.utc).isoformat() if oldest else None,
        "newest": dt.datetime.fromtimestamp(newest, dt.timezone.utc).isoformat() if newest else None,
        "root": str(backup_root),
    }


def free_bytes(path: Path) -> int:
    """Free space on the drive holding `path`, walking up to a folder that exists."""
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        return int(shutil.disk_usage(probe).free)
    except OSError:
        return 0


def space_check(backup_root: Path, required_bytes: int) -> dict[str, object]:
    """Whether `required_bytes` of safety copies will fit, with headroom."""
    free = free_bytes(backup_root)
    needed = int(required_bytes) + FREE_SPACE_MARGIN_BYTES
    return {
        "ok": free >= needed,
        "free_bytes": free,
        "required_bytes": int(required_bytes),
        "margin_bytes": FREE_SPACE_MARGIN_BYTES,
        "shortfall_bytes": max(0, needed - free),
    }


def prune(backup_root: Path, keep_days: int | None = None,
          max_bytes: int | None = None, keep=()) -> dict[str, object]:
    """Delete the oldest safety copies until they fit the retention budget.

    `keep_days` drops anything older than that many days. `max_bytes` then drops
    the oldest remaining copies until the total fits. Either may be None to skip
    that rule. Copies are only ever deleted here, never the photos themselves.
    A copy named in `keep` is left alone and takes no part in the budget.
    """
    if not backup_root.is_dir():
        return {"removed": 0, "freed_bytes": 0}
    # Compared as the file system spells them: one folder can be named by a
    # short or a long path, or reached through a junction.
    kept = {os.path.normcase(os.path.realpath(path)) for path in keep}

    entries: list[tuple[float, int, Path]] = []
    for path in backup_root.rglob("*"):
        if not path.is_file() or not _is_backup(path):
            continue
        if kept and os.path.normcase(os.path.realpath(path)) in kept:
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        entries.append((copy_time(path, stat), stat.st_size, path))
    entries.sort()

    removed = 0
    freed = 0

    def drop(entry) -> None:
        nonlocal removed, freed
        _mtime, size, path = entry
        try:
            path.unlink()
        except OSError:
            return
        removed += 1
        freed += size

    survivors = entries
    if keep_days is not None and keep_days >= 0:
        cutoff = dt.datetime.now().timestamp() - (keep_days * 86400)
        expired = [entry for entry in entries if entry[0] < cutoff]
        for entry in expired:
            drop(entry)
        survivors = [entry for entry in entries if entry[0] >= cutoff]

    if max_bytes is not None and max_bytes >= 0:
        total = sum(entry[1] for entry in survivors)
        index = 0
        while total > max_bytes and index < len(survivors):
            entry = survivors[index]
            size_before = entry[1]
            drop(entry)
            total -= size_before
            index += 1

    _remove_empty_directories(backup_root)
    return {"removed": removed, "freed_bytes": freed}


def clear_all(backup_root: Path) -> dict[str, object]:
    """Delete every safety copy. The photos themselves are untouched."""
    return prune(backup_root, keep_days=None, max_bytes=0)


def discard(backup_root: Path, copy: Path) -> None:
    """Delete one safety copy, and any folders under the root it leaves empty."""
    root = backup_root.resolve()
    target = copy.resolve()
    target.relative_to(root)
    try:
        target.unlink(missing_ok=True)
        for folder in target.parents:
            if folder == root:
                break
            folder.rmdir()
    except OSError:
        pass


def _remove_empty_directories(root: Path) -> None:
    if not root.is_dir():
        return
    for directory in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if directory.is_dir():
            try:
                next(directory.iterdir())
            except StopIteration:
                try:
                    directory.rmdir()
                except OSError:
                    pass
            except OSError:
                pass


def file_digest(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """SHA-256 of a file's bytes, for verifying a copy is really a copy."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def human_bytes(value: int | float) -> str:
    size = float(value or 0)
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "bytes":
                return f"{int(size):,} bytes"
            return f"{size:,.1f} {unit}"
        size /= 1024
    return f"{size:,.1f} TB"


def estimate_required_bytes(paths) -> int:
    """Total size of the photos about to be written, which is what gets copied."""
    return sum(_sizes(paths))


def largest_file_bytes(paths) -> int:
    """The room a run needs when each copy is removed before the next is made."""
    return max(_sizes(paths), default=0)


def _sizes(paths):
    for path in paths:
        try:
            yield os.path.getsize(path)
        except OSError:
            continue
