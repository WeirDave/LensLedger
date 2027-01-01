#!/usr/bin/env python3
"""Verified, rollback-capable updater for managed LensLedger installations."""

from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import hashlib
import http.client
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable


REPOSITORY = "WeirDave/LensLedger"
API_VERSION = "2022-11-28"
MARKER_NAME = ".lensledger-managed.json"
LEGACY_HANDOFF_REGISTRY = "legacy-launchers.json"
LEGACY_LAUNCHER_MARKER = "REM LensLedger managed-launcher handoff"
REQUIRED_FILES = {
    "src/app_paths.py", "assets/lensledger-logo.png", "assets/world-map.svg", "CHANGELOG.md",
    "src/database_tools.py", "src/library_config.py", "src/metadata_reader.py", "src/lensledger_updater.py",
    "src/generate_historical_folder_tags.py", "src/face_locations.py", "src/face_scan.py", "src/face_learning.py", "src/face_math.py", "src/face_threshold_report.py", "src/publish_failures.py", "src/tag_queue.py", "src/garbled_keywords.py",
    "src/photo_index.py", "src/photo_search.py", "src/product.py", "requirements.txt",
    "src/console_log.py", "src/browser_link.py", "src/environment_check.py", "tools/__init__.py", "tools/terminal_tab.py", "src/folder_watcher.py", "src/media_dates.py", "src/video_frames.py", "src/ingest_pipeline.py", "src/imported_folders.py", "src/metadata_backups.py", "src/catalog_backups.py", "src/file_moves.py",
    "src/person_duplicates.py", "src/photo_duplicates.py", "src/photo_filters.py", "src/photo_similar.py", "src/semantic_classify.py",
    "src/semantic_index.py", "src/gpu_support.py", "src/settings_config.py", "src/xmp_sidecar.py", "src/generate_face_suggestions.py",
    "Install LensLedger.cmd", "Start LensLedger.cmd",
    "THIRD_PARTY_NOTICES.md", "tools/ExifTool/ExifTool.exe", "src/windows_ocr.ps1",
    "LICENSE", "README.md",
    "web/css/onboarding.css", "web/js/onboarding.js", "web/css/viewer.css", "web/js/viewer.js",
    "web/js/release-changelog.js", "web/js/release-changelog.css",
    "web/css/map.css", "web/js/map.js", "web/css/people-review.css", "web/js/people-review.js",
    "web/css/scan-photos.css", "web/js/scan-photos.js",
    "assets/lensledger-favicon.png", "web/css/auto-import.css", "web/css/confirm-dialog.css",
    "web/css/dev-tools.css", "web/css/faces-review.css", "web/css/group-manager.css", "web/css/leaflet.css",
    "web/css/manual.css", "web/css/person-picker.css", "web/css/publish.css", "web/css/reconnect.css",
    "web/css/settings.css", "web/css/theme.css", "web/img/filmstrip.png", "web/img/search.svg",
    "web/js/activity-log.js", "web/js/alpha-bar.js",
    "web/js/auto-import.js", "web/js/confirm-dialog.js", "web/js/dev-tools.js", "web/js/faces-review.js",
    "web/js/group-manager.js", "web/js/leaflet.js", "web/js/lightbox-zoom.js", "web/js/manual.js",
    "web/js/person-picker.js", "web/js/publish.js", "web/js/reconnect.js", "web/js/set-aside.js",
    "web/js/settings.js", "web/js/theme.js", "web/js/three-min.js",
    "web/css/folder-namer.css", "web/js/folder-namer.js",
}
FORBIDDEN_ROOT_NAMES = {
    ".git", "Face Data", "Libraries", "Metadata Backups", "Database Backups",
    "Review Bin", "library-state.json", "photo-index.sqlite3",
}


class UpdateError(RuntimeError):
    """A user-actionable update failure."""


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag: str
    name: str
    page_url: str
    asset_api_url: str
    asset_name: str
    asset_size: int
    digest: str


def version_tuple(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", value.strip())
    if not match:
        raise UpdateError(f"Unsupported release version: {value}")
    return tuple(int(part) for part in match.groups())


def read_tree_version(root: Path) -> str:
    product = root / "src" / "product.py"
    try:
        text = product.read_text(encoding="utf-8")
    except OSError as exc:
        raise UpdateError(f"Cannot read {product}: {exc}") from exc
    match = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    if not match:
        raise UpdateError(f"Cannot find APP_VERSION in {product}")
    version_tuple(match.group(1))
    return match.group(1)


def data_root() -> Path:
    override = os.environ.get("LENSLEDGER_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return (base / "LensLedger").resolve()


def updates_root() -> Path:
    return data_root() / "Updates"


def managed_install_root() -> Path:
    override = os.environ.get("LENSLEDGER_INSTALL_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Programs"
    else:
        base = Path.home() / ".local" / "opt"
    return (base / "LensLedger").resolve()


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def github_token() -> str:
    for name in ("LENSLEDGER_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    if shutil.which("gh"):
        try:
            result = subprocess.run(
                ["gh", "auth", "token"], capture_output=True, text=True, timeout=15,
                check=False, creationflags=_creation_flags(),
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return ""


def _headers(token: str = "", accept: str = "application/vnd.github+json") -> dict[str, str]:
    headers = {
        "Accept": accept,
        "X-GitHub-Api-Version": API_VERSION,
        "User-Agent": "LensLedger-Updater",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Do not forward a GitHub token to a cross-host signed asset URL."""

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(request, fp, code, msg, headers, newurl)
        if redirected and urllib.parse.urlparse(request.full_url).netloc != urllib.parse.urlparse(newurl).netloc:
            redirected.headers.pop("Authorization", None)
            redirected.unredirected_hdrs.pop("Authorization", None)
        return redirected


def _opener():
    return urllib.request.build_opener(_SafeRedirectHandler())


def latest_release(token: str | None = None) -> ReleaseInfo:
    token = github_token() if token is None else token
    url = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
    request = urllib.request.Request(url, headers=_headers(token))
    try:
        with _opener().open(request, timeout=20) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403, 404}:
            raise UpdateError(
                "LensLedger could not access its private GitHub releases. "
                "Sign in with GitHub CLI (`gh auth login`) or set LENSLEDGER_GITHUB_TOKEN."
            ) from exc
        raise UpdateError(f"GitHub release check failed (HTTP {exc.code})") from exc
    except (OSError, ValueError) as exc:
        raise UpdateError(f"GitHub release check failed: {exc}") from exc

    tag = str(payload.get("tag_name", ""))
    version = tag.removeprefix("v")
    version_tuple(version)
    expected_name = f"LensLedger-{tag}.zip"
    assets = [asset for asset in payload.get("assets", []) if isinstance(asset, dict)]
    asset = next((item for item in assets if item.get("name") == expected_name), None)
    if asset is None:
        zip_assets = [item for item in assets if str(item.get("name", "")).lower().endswith(".zip")]
        asset = zip_assets[0] if len(zip_assets) == 1 else None
    if asset is None:
        raise UpdateError(f"Release {tag} does not contain one unambiguous LensLedger ZIP")
    digest = str(asset.get("digest") or "")
    if not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
        raise UpdateError(f"Release {tag} does not provide a valid SHA-256 digest")
    return ReleaseInfo(
        version=version,
        tag=tag,
        name=str(payload.get("name") or tag),
        page_url=str(payload.get("html_url") or ""),
        asset_api_url=str(asset.get("url") or ""),
        asset_name=str(asset.get("name") or expected_name),
        asset_size=int(asset.get("size") or 0),
        digest=digest.lower(),
    )


CHANGELOG_PAGE_SIZE = 30
CHANGELOG_MAX_RESPONSE_BYTES = 5_000_000
CHANGELOG_MAX_NOTES_CHARS = 6000
CHANGELOG_MAX_TITLE_CHARS = 160
_CUT_HEADING = re.compile(r"^##\s+(?:Files changed|Verified|Verification)\b", re.IGNORECASE | re.MULTILINE)
_LEADING_TITLE = re.compile(r"\A#[ \t]+([^\n]+)\n?")


def _bounded(text: str, limit: int) -> str:
    """Cut at a line boundary where one exists, so a note never ends mid-word."""
    if len(text) <= limit:
        return text
    cut = text.rfind("\n", 0, limit)
    return text[: cut if cut > limit // 2 else limit].rstrip() + "\n…"


def parse_release_list(payload: object) -> list[dict[str, str]]:
    """GitHub /releases JSON -> [{version, title, notes, url}], newest first.

    Same shape and rules as `ReleaseChangelog.parseApiList` in
    web/js/release-changelog.js: drafts and prereleases are skipped, a leading
    "# Title" on the first line becomes `title`, and everything from a
    "## Files changed", "## Verified" or "## Verification" heading onward is dropped.
    Entries whose tag is not a plain X.Y.Z version are skipped.
    """
    if not isinstance(payload, list):
        return []
    found: list[tuple[tuple[int, int, int], dict[str, str]]] = []
    for item in payload:
        if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
            continue
        tag = str(item.get("tag_name") or "")
        try:
            key = version_tuple(tag)
        except UpdateError:
            continue
        notes = str(item.get("body") or "").replace("\r\n", "\n").replace("\r", "\n")
        cut = _CUT_HEADING.search(notes)
        if cut:
            notes = notes[: cut.start()]
        notes = notes.strip()
        title = ""
        lead = _LEADING_TITLE.match(notes)
        if lead:
            title = lead.group(1).strip()[:CHANGELOG_MAX_TITLE_CHARS]
            notes = notes[lead.end():].strip()
        found.append((key, {
            "version": tag.removeprefix("v"),
            "title": title,
            "notes": _bounded(notes, CHANGELOG_MAX_NOTES_CHARS),
            "url": str(item.get("html_url") or "")[:300],
        }))
    found.sort(key=lambda pair: pair[0], reverse=True)
    return [entry for _key, entry in found]


def release_changelog(current_version: str, token: str | None = None) -> dict[str, object]:
    """Every published release newer than `current_version`, newest first.

    Returns {"releases": [...], "truncated": bool}; `truncated` means the page
    held nothing but newer releases, so older ones may exist beyond it. Any
    failure gives an empty changelog: the notes are a courtesy and must never
    stand between the user and the update itself.
    """
    empty: dict[str, object] = {"releases": [], "truncated": False}
    token = github_token() if token is None else token
    url = f"https://api.github.com/repos/{REPOSITORY}/releases?per_page={CHANGELOG_PAGE_SIZE}"
    try:
        current = version_tuple(current_version)
        request = urllib.request.Request(url, headers=_headers(token))
        with _opener().open(request, timeout=20) as response:
            raw = response.read(CHANGELOG_MAX_RESPONSE_BYTES + 1)
        if len(raw) > CHANGELOG_MAX_RESPONSE_BYTES:
            return empty
        payload = json.loads(raw)
        listed = parse_release_list(payload)
    except (OSError, ValueError, UpdateError, http.client.HTTPException):
        return empty
    newer = [entry for entry in listed if version_tuple(entry["version"]) > current]
    return {
        "releases": newer,
        "truncated": len(payload) >= CHANGELOG_PAGE_SIZE and len(newer) == len(listed),
    }


def check_for_update(current_version: str, token: str | None = None) -> dict[str, object]:
    current = version_tuple(current_version)
    token = github_token() if token is None else token
    release = latest_release(token)
    available = version_tuple(release.version) > current
    return {
        "current_version": current_version,
        "available": available,
        "release": asdict(release),
        "changelog": release_changelog(current_version, token) if available
        else {"releases": [], "truncated": False},
    }


# ---------------------------------------------------------------- git path --
# A checkout installed with `git clone` can update itself by fetching and
# checking out the newest release tag, which is far cheaper than downloading and
# swapping a whole tree. Before this existed, a source checkout was told to run
# `git pull` by hand — the one install shape that could not update itself.
#
# The managed-install path below is untouched: it stays the ZIP mechanism, with
# its staging, verification and rollback. This only fills the source-checkout
# gap. FORBIDDEN_ROOT_NAMES already refuses to let a ZIP install stomp a .git
# directory, so the two mechanisms cannot collide.

GIT_TIMEOUT = 120
TAG_PATTERN = re.compile(r"^v[0-9]+(?:\.[0-9]+)+$")


def _run_git(args: list[str], cwd: Path, check: bool = True):
    try:
        proc = subprocess.run(
            ["git", *args], cwd=str(cwd), capture_output=True, text=True,
            timeout=GIT_TIMEOUT, creationflags=_creation_flags(),
        )
    except FileNotFoundError:
        raise UpdateError("Git is not installed or not on PATH.")
    except subprocess.TimeoutExpired:
        raise UpdateError(f"git {' '.join(args)} timed out.")
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise UpdateError(
            f"git {' '.join(args)} failed: {detail[-1] if detail else 'unknown error'}"
        )
    return proc


def git_available() -> bool:
    try:
        subprocess.run(["git", "--version"], capture_output=True, timeout=10,
                       creationflags=_creation_flags())
        return True
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return False


def is_git_install(root: Path) -> bool:
    return (root / ".git").exists()


def _latest_release_tag(root: Path) -> str | None:
    """Newest release tag known locally, by version order (not commit date)."""
    tags = [
        line.strip()
        for line in _run_git(["tag", "--list", "v*"], root).stdout.splitlines()
        if TAG_PATTERN.match(line.strip())
    ]
    return max(tags, key=version_tuple) if tags else None


def _dirty_paths(root: Path) -> list[str]:
    out = []
    for line in _run_git(["status", "--porcelain"], root).stdout.splitlines():
        if not line.strip():
            continue
        status, path = line[:2], line[3:]
        if status.strip() == "??":
            continue  # untracked files never block a checkout
        out.append(path.strip().strip('"'))
    return out


def is_dev_checkout(root: Path) -> bool:
    """True for a working copy with work in progress, which must not be updated.

    Deliberately not based on which files are present — a user who installs by
    cloning gets tests/ and .github/ too. Installing leaves HEAD detached at a
    release tag, so a detached HEAD is always a plain install; an attached
    branch only counts as a dev checkout when there is something to lose.
    """
    if not is_git_install(root):
        return False
    head = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], root, check=False)
    ref = (head.stdout or "").strip()
    if head.returncode != 0 or not ref or ref == "HEAD":
        return False
    ahead = _run_git(["rev-list", "--count", "@{u}..HEAD"], root, check=False)
    count = (ahead.stdout or "").strip()
    if ahead.returncode == 0 and count.isdigit() and int(count) > 0:
        return True
    try:
        return bool(_dirty_paths(root))
    except UpdateError:
        return False


def git_update(root: Path, log: Callable[[str], None] | None = None) -> dict[str, object]:
    """Fetch and check out the newest release tag in an existing checkout."""
    say = log or (lambda message: None)
    root = root.resolve()
    if not is_git_install(root):
        raise UpdateError("This copy is not a git checkout.")
    if not git_available():
        raise UpdateError("Git is not installed or not on PATH.")
    if is_dev_checkout(root):
        raise UpdateError(
            "This checkout has local work — unpushed commits or edited files. "
            "Updating would check a release tag out over it. Use git directly."
        )

    before = read_tree_version(root)
    dirty = _dirty_paths(root)
    if dirty:
        listed = ", ".join(dirty[:5]) + ("…" if len(dirty) > 5 else "")
        raise UpdateError(
            f"This copy has local edits that an update would overwrite: {listed}. "
            "Revert or move them, then try again."
        )

    say("Fetching from GitHub…")
    # --force: git refuses to replace a tag it already has, and fails the whole
    # fetch, so a release tag moved on GitHub would end updates for good.
    _run_git(["fetch", "--tags", "--force", "--prune", "origin"], root)
    tag = _latest_release_tag(root)
    if not tag:
        raise UpdateError("No release tags found on the remote.")

    # Nothing newer: return without checking anything out. Skipping this would
    # detach HEAD from a branch to land on the commit it already points at,
    # which changes nothing but looks alarming in an otherwise healthy clone.
    if version_tuple(tag) <= version_tuple(before):
        say(f"Already on the newest release ({before}).")
        return {
            "ok": True, "mode": "git", "previous_version": before,
            "new_version": before, "target": tag, "changed": False,
        }

    say(f"Checking out {tag}…")
    _run_git(["-c", "advice.detachedHead=false", "checkout", "--force", tag], root)
    after = read_tree_version(root)
    say(f"Now on {after}.")
    return {
        "ok": True,
        "mode": "git",
        "previous_version": before,
        "new_version": after,
        "target": tag,
        "changed": version_tuple(after) != version_tuple(before),
    }


def _download_release(release: ReleaseInfo, destination: Path, token: str,
                      progress: Callable[[int, int], None] | None = None) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    partial.unlink(missing_ok=True)
    request = urllib.request.Request(
        release.asset_api_url,
        headers=_headers(token, "application/octet-stream"),
    )
    digest = hashlib.sha256()
    downloaded = 0
    try:
        with _opener().open(request, timeout=60) as response, partial.open("wb") as stream:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                stream.write(chunk)
                digest.update(chunk)
                downloaded += len(chunk)
                if progress:
                    progress(downloaded, release.asset_size)
    except (OSError, urllib.error.URLError) as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"Release download failed: {exc}") from exc
    actual = f"sha256:{digest.hexdigest()}"
    if actual != release.digest:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"Downloaded release digest mismatch: expected {release.digest}, got {actual}")
    if release.asset_size and downloaded != release.asset_size:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"Downloaded release size mismatch: expected {release.asset_size}, got {downloaded}")
    os.replace(partial, destination)
    return destination


def _assert_within(path: Path, parent: Path) -> None:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError as exc:
        raise UpdateError(f"Unsafe update path outside {parent}: {path}") from exc


def _remove_staging(path: Path, parent: Path) -> None:
    _assert_within(path, parent)
    if path.exists():
        shutil.rmtree(path)


def _extract_release(archive: Path, destination: Path) -> Path:
    parent = destination.parent.resolve()
    _remove_staging(destination, parent)
    destination.mkdir(parents=True)
    try:
        with zipfile.ZipFile(archive) as package:
            for item in package.infolist():
                relative = Path(item.filename.replace("\\", "/"))
                if relative.is_absolute() or ".." in relative.parts:
                    raise UpdateError(f"Release contains an unsafe path: {item.filename}")
                mode = (item.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise UpdateError(f"Release contains an unsupported symbolic link: {item.filename}")
                _assert_within(destination / relative, destination)
            package.extractall(destination)
    except (OSError, zipfile.BadZipFile) as exc:
        _remove_staging(destination, parent)
        raise UpdateError(f"Release ZIP could not be extracted: {exc}") from exc
    return destination


def validate_release_tree(root: Path, expected_version: str | None = None) -> str:
    root = root.resolve()
    missing = sorted(name for name in REQUIRED_FILES if not (root / name).is_file())
    if missing:
        raise UpdateError("Release is incomplete; missing: " + ", ".join(missing))
    if (root / ".git").exists() or any((child / ".git").exists() for child in root.iterdir() if child.is_dir()):
        raise UpdateError("Git working copies cannot be installed or replaced by the updater")
    present_forbidden = sorted(name for name in FORBIDDEN_ROOT_NAMES if name != ".git" and (root / name).exists())
    if present_forbidden:
        raise UpdateError("Release contains private runtime data: " + ", ".join(present_forbidden))
    version = read_tree_version(root)
    if expected_version and version != expected_version:
        raise UpdateError(f"Release version mismatch: expected {expected_version}, found {version}")
    return version


def stage_latest(current_version: str, token: str | None = None,
                 progress: Callable[[int, int], None] | None = None) -> tuple[ReleaseInfo, Path]:
    token = github_token() if token is None else token
    release = latest_release(token)
    if version_tuple(release.version) <= version_tuple(current_version):
        raise UpdateError(f"LensLedger {current_version} is already up to date")
    root = updates_root()
    archive = root / "Downloads" / release.asset_name
    _download_release(release, archive, token, progress)
    staged = root / f"Staged-{release.version}"
    _extract_release(archive, staged)
    validate_release_tree(staged, release.version)
    return release, staged


def _safe_install_target(path: Path) -> Path:
    path = path.resolve()
    if path == Path(path.anchor) or path == Path.home().resolve() or len(path.parts) < 3:
        raise UpdateError(f"Refusing unsafe installation target: {path}")
    return path


def is_managed_install(path: Path) -> bool:
    try:
        marker = json.loads((path / MARKER_NAME).read_text(encoding="utf-8"))
        return marker.get("managed_by") == "LensLedger updater"
    except (OSError, ValueError, json.JSONDecodeError):
        return False


def _legacy_handoff_registry_path() -> Path:
    return data_root() / LEGACY_HANDOFF_REGISTRY


def _registered_legacy_roots() -> list[Path]:
    """Return the legacy shortcut locations explicitly adopted by this user."""
    registry = _legacy_handoff_registry_path()
    try:
        payload = json.loads(registry.read_text(encoding="utf-8"))
        roots = payload.get("roots", [])
    except (OSError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(roots, list):
        return []
    result: list[Path] = []
    for value in roots:
        if not isinstance(value, str) or not value.strip():
            continue
        root = Path(value).expanduser().resolve()
        if root not in result:
            result.append(root)
    return result


def _register_legacy_root(legacy_root: Path) -> None:
    registry = _legacy_handoff_registry_path()
    roots = _registered_legacy_roots()
    if legacy_root not in roots:
        roots.append(legacy_root)
    registry.parent.mkdir(parents=True, exist_ok=True)
    temporary = registry.with_name(f".{registry.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps({
            "roots": sorted(str(root) for root in roots),
        }, indent=2), encoding="utf-8")
        os.replace(temporary, registry)
    finally:
        temporary.unlink(missing_ok=True)


def _legacy_launcher_backup_path(legacy_root: Path) -> Path:
    return legacy_root / "Start LensLedger.pre-managed.cmd"


def _managed_handoff_script(install_root: Path) -> str:
    target = install_root / "Start LensLedger.cmd"
    return "\r\n".join((
        "@echo off",
        LEGACY_LAUNCHER_MARKER,
        "REM This preserves older shortcuts while always starting the managed, updated app.",
        "setlocal",
        f'set "LENSLEDGER_MANAGED_START={target}"',
        'if not exist "%LENSLEDGER_MANAGED_START%" (',
        "    echo.",
        "    echo LensLedger's managed installation is missing.",
        "    echo Run Install LensLedger.cmd from a current LensLedger release to repair it.",
        "    echo.",
        "    pause",
        "    exit /b 1",
        ")",
        'call "%LENSLEDGER_MANAGED_START%"',
        "exit /b %ERRORLEVEL%",
        "",
    ))


def handoff_legacy_launcher(legacy_root: Path, install_root: Path,
                             register: bool = True) -> dict[str, str]:
    """Replace an explicitly adopted pre-managed launcher with a reversible handoff."""
    legacy_root = legacy_root.resolve()
    install_root = install_root.resolve()
    start_script = legacy_root / "Start LensLedger.cmd"
    if legacy_root == install_root:
        raise UpdateError("A managed LensLedger installation cannot be adopted as a legacy launcher")
    if is_managed_install(legacy_root) or (legacy_root / ".git").exists():
        raise UpdateError(f"Refusing to replace a managed installation or Git working copy: {legacy_root}")
    if not (legacy_root / "photo_search.py").is_file() or not start_script.is_file():
        raise UpdateError(f"Not a recognizable legacy LensLedger installation: {legacy_root}")
    if not is_managed_install(install_root) or not (install_root / "Start LensLedger.cmd").is_file():
        raise UpdateError(f"Managed LensLedger installation is unavailable: {install_root}")
    try:
        current = start_script.read_text(encoding="utf-8")
    except OSError as exc:
        raise UpdateError(f"Cannot read legacy launcher {start_script}: {exc}") from exc

    backup = _legacy_launcher_backup_path(legacy_root)
    status = "already_handed_off" if LEGACY_LAUNCHER_MARKER in current else "handed_off"
    if status == "handed_off":
        try:
            if not backup.exists():
                shutil.copy2(start_script, backup)
            temporary = start_script.with_name(f".{start_script.name}.{uuid.uuid4().hex}.tmp")
            try:
                temporary.write_text(_managed_handoff_script(install_root), encoding="utf-8")
                os.replace(temporary, start_script)
            finally:
                temporary.unlink(missing_ok=True)
        except OSError as exc:
            raise UpdateError(f"Cannot create managed launcher handoff in {legacy_root}: {exc}") from exc
    if register:
        _register_legacy_root(legacy_root)
    return {
        "legacy_root": str(legacy_root),
        "launcher": str(start_script),
        "backup_launcher": str(backup),
        "status": status,
    }


def refresh_legacy_launcher_handoffs(install_root: Path) -> list[dict[str, str]]:
    """Reapply known shortcut handoffs without letting an unavailable old folder block an update."""
    results: list[dict[str, str]] = []
    for legacy_root in _registered_legacy_roots():
        try:
            results.append(handoff_legacy_launcher(legacy_root, install_root, register=False))
        except UpdateError as exc:
            results.append({
                "legacy_root": str(legacy_root),
                "status": "unavailable",
                "message": str(exc),
            })
    return results


# How many previous installations to keep after an update. Two is enough to
# step back from a bad release and then back again, without the copies growing
# without limit -- each one is a complete installation, tens of megabytes,
# and nothing was ever removing them.
ROLLBACK_COPIES_KEPT = 2


def rollback_copies(target: Path) -> list[Path]:
    """Previous installations left beside `target`, newest first.

    Only directories named exactly like this installation's rollbacks, and only
    ones carrying the managed-install marker, so nothing a user happens to have
    put alongside can be mistaken for one.
    """
    target = Path(target)
    parent = target.parent
    if not parent.is_dir():
        return []
    found = []
    for candidate in parent.glob(f"{target.name}.previous-*"):
        if not candidate.is_dir() or candidate == target:
            continue
        if not is_managed_install(candidate):
            continue
        try:
            found.append((candidate.stat().st_mtime, candidate))
        except OSError:
            continue
    return [path for _mtime, path in sorted(found, reverse=True)]


def prune_rollback_copies(target: Path, keep: int = ROLLBACK_COPIES_KEPT,
                          log: Callable[[str], None] | None = None) -> list[str]:
    """Delete all but the newest `keep` previous installations."""
    removed = []
    for path in rollback_copies(target)[max(0, keep):]:
        try:
            shutil.rmtree(path)
        except OSError as exc:
            if log:
                log(f"Could not remove the old installation {path.name}: {exc}")
            continue
        removed.append(path.name)
        if log:
            log(f"Removed the old installation {path.name}")
    return removed


def install_tree(source: Path, target: Path) -> dict[str, str]:
    source = source.resolve()
    version = validate_release_tree(source)
    target = _safe_install_target(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = target.parent / f".{target.name}.stage-{uuid.uuid4().hex}"
    rollback = None
    try:
        shutil.copytree(source, stage)
        marker = {
            "managed_by": "LensLedger updater",
            "version": version,
            "installed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        }
        (stage / MARKER_NAME).write_text(json.dumps(marker, indent=2), encoding="utf-8")
        validate_release_tree(stage, version)
        if target.exists():
            if not is_managed_install(target):
                raise UpdateError(
                    f"The existing target is not a managed LensLedger installation: {target}. "
                    "Choose an empty managed-install folder."
                )
            old_version = read_tree_version(target)
            timestamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            rollback = target.parent / f"{target.name}.previous-{old_version}-{timestamp}"
            if rollback.exists():
                raise UpdateError(f"Rollback destination already exists: {rollback}")
            target.rename(rollback)
        stage.rename(target)
    except Exception:
        if rollback and rollback.exists() and not target.exists():
            rollback.rename(target)
        if stage.exists():
            _remove_staging(stage, target.parent)
        raise
    pruned = prune_rollback_copies(target)
    return {
        "version": version,
        "install_root": str(target),
        "rollback_root": str(rollback) if rollback else "",
        "pruned_rollbacks": pruned,
    }


def _library_database_path(root: Path, runtime_root: Path) -> Path:
    pictures = Path.home() / "Pictures"
    default = pictures if pictures.is_dir() else Path.home()
    if root.resolve() == default.resolve():
        return runtime_root / "Libraries" / "default.sqlite3"
    label = re.sub(r"[^A-Za-z0-9._-]+", "-", root.name).strip("-") or "photo-library"
    digest = hashlib.sha256(str(root.resolve()).casefold().encode("utf-8")).hexdigest()[:12]
    return runtime_root / "Libraries" / f"{label}-{digest}.sqlite3"


def _legacy_library_root(database: Path) -> Path:
    source = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)
    try:
        paths = [row[0] for row in source.execute(
            "SELECT path FROM assets WHERE path<>'' AND COALESCE(in_review_bin, 0)=0"
        )]
        if not paths:
            paths = [row[0] for row in source.execute(
                "SELECT original_path FROM review_bin WHERE restored_at IS NULL AND original_path<>''"
            )]
        if not paths:
            raise UpdateError("Cannot determine the legacy photo-library root: the catalog has no photo paths")
        common = os.path.commonpath(paths)
    except (sqlite3.DatabaseError, ValueError) as exc:
        raise UpdateError(f"Cannot determine the legacy photo-library root: {exc}") from exc
    finally:
        source.close()
    root = Path(common).resolve()
    if root.is_file() or (len(paths) == 1 and Path(paths[0]).suffix):
        root = root.parent
    if not root.is_dir():
        raise UpdateError(f"Legacy photo-library root is unavailable: {root}")
    return root


def _remap_path(value: str, old_root: Path, new_root: Path) -> str:
    try:
        relative = Path(value).resolve().relative_to(old_root.resolve())
    except (OSError, ValueError):
        return value
    return str((new_root / relative).resolve())


def _remap_migrated_paths(database: Path, legacy_root: Path, runtime: Path) -> None:
    mappings = [
        ("review_bin", "review_path", legacy_root / "Review Bin", runtime / "Review Bin"),
        ("metadata_publications", "backup_path", legacy_root / "Metadata Backups", runtime / "Metadata Backups"),
    ]
    con = sqlite3.connect(database)
    try:
        for table, column, old_root, new_root in mappings:
            rows = con.execute(f"SELECT id,{column} FROM {table} WHERE {column}<>''").fetchall()
            con.executemany(
                f"UPDATE {table} SET {column}=? WHERE id=?",
                [(_remap_path(value, old_root, new_root), row_id) for row_id, value in rows],
            )
        rows = con.execute("SELECT id,path FROM assets WHERE in_review_bin=1").fetchall()
        con.executemany(
            "UPDATE assets SET path=? WHERE id=?",
            [
                (_remap_path(value, legacy_root / "Review Bin", runtime / "Review Bin"), asset_id)
                for asset_id, value in rows
            ],
        )
        if str(con.execute("PRAGMA quick_check").fetchone()[0]) != "ok":
            raise UpdateError("Migrated database failed verification after recovery-path remapping")
        con.commit()
    finally:
        con.close()


def migrate_legacy_data(legacy_root: Path, install_root: Path) -> dict[str, str]:
    legacy_root = legacy_root.resolve()
    source_database = legacy_root / "photo-index.sqlite3"
    if not source_database.is_file():
        return {}
    runtime = data_root()
    library_root = _legacy_library_root(source_database)
    target_database = _library_database_path(library_root, runtime)
    if target_database.exists():
        raise UpdateError(
            f"A managed catalog already exists at {target_database}; the legacy catalog was not overwritten"
        )
    target_database.parent.mkdir(parents=True, exist_ok=True)
    temporary = target_database.with_suffix(".migrating")
    temporary.unlink(missing_ok=True)
    source = sqlite3.connect(f"file:{source_database.as_posix()}?mode=ro", uri=True)
    target = sqlite3.connect(temporary)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    staged_directories: list[tuple[Path, Path]] = []
    created_directories: list[Path] = []
    try:
        for command in ("migrate", "verify"):
            result = subprocess.run(
                [sys.executable, str(install_root / "src" / "database_tools.py"), "--db", str(temporary), command],
                capture_output=True, text=True, timeout=180, check=False,
                creationflags=_creation_flags(),
            )
            if result.returncode:
                raise UpdateError((result.stderr or result.stdout or f"Database {command} failed").strip())
        runtime.mkdir(parents=True, exist_ok=True)
        for name in ("Face Data", "Metadata Backups", "Review Bin"):
            source_directory = legacy_root / name
            target_directory = runtime / name
            if source_directory.is_dir() and not target_directory.exists():
                staged_directory = runtime / f".{name}.migrating-{uuid.uuid4().hex}"
                shutil.copytree(source_directory, staged_directory)
                staged_directories.append((staged_directory, target_directory))
        _remap_migrated_paths(temporary, legacy_root, runtime)
        state = runtime / "library-state.json"
        state_temp = state.with_suffix(".tmp")
        state_temp.write_text(json.dumps({
            "current_root": str(library_root),
            "libraries": [str(library_root)],
        }, indent=2), encoding="utf-8")
        for staged_directory, target_directory in staged_directories:
            staged_directory.rename(target_directory)
            created_directories.append(target_directory)
        os.replace(temporary, target_database)
        os.replace(state_temp, state)
    except Exception:
        temporary.unlink(missing_ok=True)
        for staged_directory, _target_directory in staged_directories:
            if staged_directory.exists():
                shutil.rmtree(staged_directory)
        if not target_database.exists():
            for created_directory in created_directories:
                if created_directory.exists():
                    shutil.rmtree(created_directory)
        raise
    return {
        "legacy_database": str(source_database),
        "database": str(target_database),
        "library_root": str(library_root),
    }


def wait_for_process(process_id: int, timeout_seconds: int = 180) -> None:
    if process_id <= 0 or process_id == os.getpid():
        return
    if os.name == "nt":
        synchronize = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(synchronize, False, process_id)
        if not handle:
            return
        try:
            result = ctypes.windll.kernel32.WaitForSingleObject(handle, timeout_seconds * 1000)
            if result == 0x00000102:
                raise UpdateError("LensLedger did not close in time; the update was not installed")
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
        return
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            os.kill(process_id, 0)
        except OSError:
            return
        time.sleep(.2)
    raise UpdateError("LensLedger did not close in time; the update was not installed")


def close_old_launcher_window(pid: int, started_before: dt.datetime | None = None) -> None:
    """Best-effort cleanup for the disposable cmd.exe console that ran the
    previous instance via Start LensLedger.cmd -- that script always ends
    with `pause`, so the window it opened never closes itself once Python
    exits; left alone, every restart leaves one more dead "Press any key to
    continue" window behind.

    Only ever acts on a PID positively identified as that exact launcher: a
    cmd.exe process whose own command line names Start LensLedger.cmd. The
    given PID is whatever the caller's os.getppid() was -- for a plain
    `python src/photo_search.py` run from an interactive shell (as in
    development, or any launch not via the .cmd), that parent won't match
    and is left untouched, since it could be a shell the user is otherwise
    using.

    `started_before` guards against Windows reusing the PID: the old window
    usually closes itself once its server exits for a restart, and the new
    launcher window can be handed the very same PID -- it matches the name
    and script too, so only its creation time tells them apart."""
    if os.name != "nt" or pid <= 0:
        return
    age_check = ""
    if started_before is not None:
        cutoff = started_before.strftime("%Y-%m-%dT%H:%M:%S.%f")
        age_check = (f" -and $p.CreationDate -lt [datetime]::ParseExact('{cutoff}', "
                     "'yyyy-MM-ddTHH:mm:ss.ffffff', [Globalization.CultureInfo]::InvariantCulture)")
    script = (
        f"$p = Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\" -ErrorAction SilentlyContinue; "
        f"if ($p -and $p.Name -eq 'cmd.exe' -and $p.CommandLine -like '*Start LensLedger.cmd*'{age_check}) {{ "
        f"Stop-Process -Id {pid} -Force -ErrorAction SilentlyContinue }}"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            timeout=10, capture_output=True, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def _restart_in_terminal_tab(install_root: Path, launcher: str, extra_args: tuple[str, ...]) -> bool:
    """Open the replacement launcher as a Windows Terminal tab; False to fall
    back to a console of its own. The helper runs from a copy outside the
    install, so the tab helper is imported from the install it is restarting,
    and a tree that does not have it (an install that failed on an older
    version) just falls back."""
    try:
        if str(install_root) not in sys.path:
            sys.path.insert(0, str(install_root))
        from tools import terminal_tab
        return terminal_tab.restart_in_tab(launcher, extra_args=extra_args)
    except Exception:
        return False


def launch_lensledger(install_root: Path, old_window_pid: int | None = None) -> None:
    """Start a fresh LensLedger. When `old_window_pid` is given, the new
    copy is started first and only then is the old launcher window closed
    (see close_old_launcher_window) -- so a failure to launch never leaves
    the user with no LensLedger window at all, just a stale extra one."""
    launched_at = dt.datetime.now()
    in_tab = False
    if os.name == "nt":
        launcher = str(install_root / "Start LensLedger.cmd")
        extra_args = ("--restarted",) if old_window_pid else ()
        in_tab = _restart_in_terminal_tab(install_root, launcher, extra_args)
        if not in_tab:
            subprocess.Popen(
                ["cmd.exe", "/c", launcher, *extra_args], cwd=install_root,
                close_fds=True,
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )
    else:
        subprocess.Popen(
            [sys.executable, str(install_root / "src" / "photo_search.py")], cwd=install_root,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    if old_window_pid:
        # A current Start LensLedger.cmd lingers a few seconds after a restart
        # exit and then closes itself cleanly; closing it from here instead
        # would leave Windows Terminal holding a tab for the non-zero exit. So
        # give it the chance first, and only force a launcher that is still
        # sitting there afterwards -- an older script paused at "Press any key".
        try:
            wait_for_process(old_window_pid, timeout_seconds=15)
        except UpdateError:
            pass
        if not in_tab:
            close_old_launcher_window(old_window_pid, started_before=launched_at)


def install_current(source: Path, target: Path | None = None, legacy_root: Path | None = None,
                    launch: bool = True) -> dict[str, object]:
    source = source.resolve()
    validate_release_tree(source)
    target = (target or managed_install_root()).resolve()
    result: dict[str, object] = install_tree(source, target)
    if legacy_root:
        result["migration"] = migrate_legacy_data(legacy_root, target)
        result["legacy_launcher"] = handoff_legacy_launcher(legacy_root, target)
    handoffs = refresh_legacy_launcher_handoffs(target)
    if handoffs:
        result["legacy_launchers"] = handoffs
    if launch:
        launch_lensledger(target)
    return result


def install_latest(current_root: Path, current_version: str, wait_pid: int = 0,
                   legacy_root: Path | None = None, launch: bool = True,
                   token: str | None = None, old_window_pid: int | None = None) -> dict[str, object]:
    release, staged = stage_latest(current_version, token)
    target = current_root.resolve() if is_managed_install(current_root) else managed_install_root()
    wait_for_process(wait_pid)
    result: dict[str, object] = install_tree(staged, target)
    if legacy_root:
        result["migration"] = migrate_legacy_data(legacy_root, target)
        result["legacy_launcher"] = handoff_legacy_launcher(legacy_root, target)
    handoffs = refresh_legacy_launcher_handoffs(target)
    if handoffs:
        result["legacy_launchers"] = handoffs
    if launch:
        launch_lensledger(target, old_window_pid)
    result["release"] = asdict(release)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    check = subparsers.add_parser("check", help="check GitHub for a newer verified release")
    check.add_argument("--current", required=True)
    current = subparsers.add_parser("install-current", help="install this extracted release into the managed app folder")
    current.add_argument("--source", type=Path, default=Path(__file__).parent.parent)
    current.add_argument("--target", type=Path)
    current.add_argument("--legacy-root", type=Path)
    current.add_argument("--no-launch", action="store_true")
    latest = subparsers.add_parser("install-latest", help="download, verify, and install the latest release")
    latest.add_argument("--current-root", type=Path, required=True)
    latest.add_argument("--current", required=True)
    latest.add_argument("--wait-pid", type=int, default=0)
    latest.add_argument("--old-window-pid", type=int, default=0)
    latest.add_argument("--legacy-root", type=Path)
    latest.add_argument("--no-launch", action="store_true")
    latest.add_argument(
        "--restart-marker", type=Path,
        help="file the launcher window waits on before relaunching in place; removed when the install ends",
    )
    restart = subparsers.add_parser(
        "restart-source",
        help="restart a source checkout once its running process exits, with no download or file changes",
    )
    restart.add_argument("--current-root", type=Path, required=True)
    restart.add_argument("--wait-pid", type=int, default=0)
    restart.add_argument("--old-window-pid", type=int, default=0)
    handoff = subparsers.add_parser(
        "handoff-legacy-launcher",
        help="redirect one legacy LensLedger shortcut to the managed installation",
    )
    handoff.add_argument("--legacy-root", type=Path, required=True)
    handoff.add_argument("--target", type=Path, default=managed_install_root())
    args = parser.parse_args()
    try:
        if args.command == "check":
            result = check_for_update(args.current)
        elif args.command == "install-current":
            result = install_current(args.source, args.target, args.legacy_root, not args.no_launch)
        elif args.command == "handoff-legacy-launcher":
            result = handoff_legacy_launcher(args.legacy_root, args.target)
        elif args.command == "restart-source":
            wait_for_process(args.wait_pid)
            current_root = args.current_root.resolve()
            launch_lensledger(current_root, args.old_window_pid or None)
            result = {"restarted": True, "root": str(current_root)}
        else:
            result = install_latest(
                args.current_root, args.current, args.wait_pid, args.legacy_root,
                not args.no_launch, old_window_pid=args.old_window_pid or None,
            )
        print(json.dumps(result, indent=2))
        return 0
    except UpdateError as exc:
        print(f"Update failed: {exc}", file=sys.stderr)
        if args.command == "install-latest" and args.wait_pid and not args.restart_marker:
            current_root = args.current_root.resolve()
            if (current_root / "src" / "photo_search.py").is_file():
                try:
                    launch_lensledger(current_root, args.old_window_pid or None)
                    print("The previous LensLedger copy was restarted.", file=sys.stderr)
                except OSError as restart_error:
                    print(f"The previous copy could not restart: {restart_error}", file=sys.stderr)
        return 1
    finally:
        if args.command == "install-latest" and args.restart_marker:
            args.restart_marker.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
