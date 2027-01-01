#!/usr/bin/env python3
"""LensLedger localhost-only photo review and metadata staging interface."""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import html
import io
import hashlib
import json
import mimetypes
import os
import re
import secrets
import signal
import shutil
import sqlite3
import subprocess
import tempfile
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageFile, ImageOps
ImageFile.LOAD_TRUNCATED_IMAGES = True
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

from console_log import Action, log as console_log, recent_lines as recent_log_lines
from app_paths import (
    backup_root, data_root, database_backup_root, review_bin_root, thumbnail_cache_root,
)
from face_learning import (
    BULK_CONFIRM_SIMILARITY, REVIEW_SIMILARITY, SUGGESTION_THRESHOLD,
    decode_vector, dot, learn as learn_faces,
)
from face_math import EmbeddingSet, modal_dimension, numpy_available, ranked_groups
from publish_failures import REPAIRABLE_SUFFIXES, explain_failure
from face_locations import (
    face_device_status, face_gpu_switch_available, switch_faces_to_gpu,
    is_available as face_is_available, model_cache_info as face_model_cache_info,
)
from photo_filters import (
    LOCATIONS, KINDS, SHAPES, collection_query, delete_collection, filter_clauses, keep_matching_ids,
    list_collections, parse_filters, parse_spots, save_collection, search_date, selected_year, spot_clause,
    year_counts,
)
from photo_duplicates import (
    hash_candidates as hash_duplicate_candidates,
    cached_groups, find_exact_duplicate_groups, library_has_identical_file, merge_into_keeper,
    one_run, plan_keep_best, plan_token,
)
from photo_similar import find_similar_groups
from person_duplicates import dismiss_pair as dismiss_duplicate_pair, find_possible_duplicates
from face_scan import list_errors as face_scan_list_errors, scan_for_faces, status as face_scan_status
from library_config import (
    associate_db_path, choose_file, choose_library_folder, forget_library, library_db_path, library_db_path_appdata,
    has_chosen_library, load_all_known_libraries, load_library_config, load_library_state, move_library_record,
    save_library_state, suggested_library_roots,
)
from folder_watcher import FolderWatcher
from ingest_pipeline import IngestPipeline
import imported_folders
from settings_config import (
    AVAILABLE_MODELS, get_setting, load_settings, save_settings, validate_settings,
)
from lensledger_updater import (check_for_update, is_managed_install, managed_install_root,
                                updates_root, git_available, git_update, is_dev_checkout,
                                is_git_install,
                                UpdateError)
from metadata_reader import pixel_hash as _pixel_hash, read_embedded_metadata
from video_frames import video_frame
import browser_link
import metadata_backups
import catalog_backups
import file_moves
import garbled_keywords
import tag_queue
from photo_index import (
    EMBEDDED_TAG_EXTENSIONS, EMBEDDED_TAGS_VERSION, IMAGE_EXTENSIONS, MEDIA_EXTENSIONS, SCHEMA_VERSION, VIDEO_EXTENSIONS, content_hash, SQLITE_BUSY_TIMEOUT_MS, connect,
    REMOVAL_BATCH, REMOVAL_PAUSE_SECONDS, delete_search_rows,
    extract_embedded_rating, extract_embedded_tags, is_cloud_placeholder, record_file_rating,
    refresh_embedded_tags, relink_people_from_embedded_names, store_embedded_tags, ocr_assets,
    ocr_is_available, pending_scan_counts, rebuild_search_row, scan_library,
    set_source_tags, sync_person_tags, sync_rating_from_file, utc_now,
    move_path_records, set_aside_binned_record,
    DESCRIPTION_WAITING, DESCRIPTION_WRITTEN, save_description,
)
from product import APP_NAME, APP_TAGLINE, APP_VERSION

_STARTUP_VERSION = APP_VERSION
_STARTED_AT = dt.datetime.now(dt.timezone.utc).isoformat()
from semantic_classify import classify_library
from semantic_index import (
    BUILD_MODES as SEMANTIC_BUILD_MODES,
    SUPPORTED_MODELS as SEMANTIC_SUPPORTED_MODELS,
    blend_person_faces as semantic_blend_person_faces,
    build_face_index as build_semantic_face_index,
    build_index as build_semantic_index,
    clear_available_cache as semantic_clear_cache,
    delete_cached_model as semantic_delete_model,
    cuda_torch_pip_args as semantic_cuda_torch_pip_args,
    cuda_wheel_tag as semantic_cuda_wheel_tag,
    device_status as semantic_device_status,
    gpu_switch_available as semantic_gpu_switch_available,
    GPU_SWITCH_MARKER as SEMANTIC_GPU_SWITCH_MARKER,
    run_pip as semantic_run_pip,
    encoder_for as semantic_encoder_for,
    search_encoder as semantic_search_encoder,
    face_crop_pending as semantic_face_crop_pending,
    is_available as semantic_is_available,
    model_cache_info as semantic_model_cache_info,
    search as semantic_search,
    strong_matches as semantic_strong,
    status as semantic_status,
)
from xmp_sidecar import SidecarRefused, is_lensledger_sidecar, write_sidecar


TOKEN_RE = re.compile(r"[\w'-]+", re.UNICODE)
SEARCHABLE_RE = re.compile(r"[^\W_]")
LIKE_ESCAPE_RE = re.compile(r"([\\%_])")
PAGE_SIZE = 250  # default; overridden per-request from settings
KEEP_BEST_LIMIT = 1000  # copies moved to the Review Bin by one "keep best" run
PUBLISHABLE_EXTENSIONS = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".webp", ".tif", ".tiff"}
_PUBLISHABLE_SQL = "a.extension IN ('.jpg','.jpeg','.heic','.heif','.png','.webp','.tif','.tiff')"
# Repair re-saves the picture as JPEG, so it stays limited to these.
REPAIRABLE_EXTENSIONS = set(REPAIRABLE_SUFFIXES)

# Sidecar (.xmp) files are turned on or off per file type in Settings. A type
# LensLedger can embed into defaults to off; any other defaults to on, since a
# sidecar is the only place its tags can go.
SIDECAR_FILE_TYPES = (
    ("jpeg", "JPEG", (".jpg", ".jpeg")),
    ("heic", "HEIC / HEIF", (".heic", ".heif")),
    ("png", "PNG", (".png",)),
    ("webp", "WebP", (".webp",)),
    ("tiff", "TIFF", (".tif", ".tiff")),
    ("gif", "GIF", (".gif",)),
    ("bmp", "BMP", (".bmp",)),
)


def _sidecar_type(suffix: str) -> str | None:
    suffix = suffix.lower()
    return next((key for key, _label, extensions in SIDECAR_FILE_TYPES if suffix in extensions), None)


def publish_write_settings() -> dict:
    """Whether to embed, and which file types get a sidecar.

    Settings saved before per-type sidecars carry only "write_mode"; that is
    read as the choice it stood for until the settings are saved again.
    """
    publish = load_settings().get("publish", {})
    defaults = {key: not any(ext in PUBLISHABLE_EXTENSIONS for ext in extensions)
                for key, _label, extensions in SIDECAR_FILE_TYPES}
    chosen = publish.get("sidecar_types")
    if isinstance(chosen, dict):
        return {"embed": bool(publish.get("embed", True)),
                "sidecar_types": {key: bool(chosen.get(key, default)) for key, default in defaults.items()}}
    legacy = str(publish.get("write_mode") or "embedded")
    every = legacy in ("sidecar", "both")
    return {"embed": legacy != "sidecar",
            "sidecar_types": {key: every or default for key, default in defaults.items()}}


def keep_write_copies() -> bool:
    """Whether a tag-writing run keeps each safety copy after the photo passes its check."""
    return bool(get_setting("publish", "keep_write_copies", default=False))


def auto_write_enabled() -> bool:
    """Whether a change is written into its photo shortly after it is made."""
    return bool(get_setting("publish", "auto_write", default=True))


def _not_queued_sql() -> str:
    """Leaves a count of names not yet written without the ones the automatic
    writer is about to write."""
    if not auto_write_enabled():
        return ""
    return (" AND NOT EXISTS (SELECT 1 FROM tag_write_queue q "
            "WHERE q.asset_id=ap.asset_id AND q.error='')")


def viewer_write_hint() -> str:
    if auto_write_enabled():
        return "Changes are written into the photo a few seconds after you make them."
    return "Changes stay in LensLedger until you publish them to the photo."


def review_write_hint() -> str:
    if auto_write_enabled():
        return "The photos are written a few seconds later."
    return "The photos are written when you click Write outstanding tags on the Publish photos page."


def publish_intro() -> str:
    if auto_write_enabled():
        return ("Changes made in LensLedger are saved in its database straight away and written into "
                "your photos a few seconds later, so other apps (Lightroom, Google Photos, etc.) can "
                "read them. <strong>Write outstanding tags</strong> catches up anything not yet "
                "written and tries failed photos again.")
    return ("Changes made in LensLedger are saved in its database straight away. <strong>Write "
            "outstanding tags</strong> puts them into your photos, so other apps (Lightroom, Google "
            "Photos, etc.) can read them. Automatic writing is off; it can be turned on in "
            '<a href="/settings#metadata-publishing">Settings</a>.')


def _clean_description(value) -> str:
    return str(value).replace("\r\n", "\n").replace("\r", "\n").strip()[:2000].strip()


def write_plan(suffix: str, write_mode: str = "", settings: dict | None = None) -> tuple[bool, bool]:
    """(embed, sidecar) for one file. An explicit write_mode -- the older
    request field -- overrides the settings: every file gets what that mode
    names, and a file that cannot be embedded gets a sidecar instead."""
    can_embed = suffix.lower() in PUBLISHABLE_EXTENSIONS
    if write_mode:
        return (can_embed and write_mode in ("embedded", "both"),
                write_mode in ("sidecar", "both") or not can_embed)
    settings = settings or publish_write_settings()
    key = _sidecar_type(suffix)
    sidecar = settings["sidecar_types"][key] if key else not can_embed
    return can_embed and settings["embed"], sidecar


def _plan_mode(embed: bool, sidecar: bool) -> str:
    return "both" if embed and sidecar else "embedded" if embed else "sidecar" if sidecar else ""


def describe_write_settings(settings: dict) -> str:
    sidecars = [label for key, label, _extensions in SIDECAR_FILE_TYPES if settings["sidecar_types"][key]]
    return ("embedded" if settings["embed"] else "not embedded") + ", sidecar files for " + (
        ", ".join(sidecars) if sidecars else "no file types")


def retire_sidecar(photo: Path, relative: str) -> bool:
    """Move LensLedger's own sidecar for this photo to the safety copies.

    Left alone: a sidecar another program wrote, and one whose name another
    file of the same stem in that folder also answers to (IMG_1.jpg and
    IMG_1.cr2 both use IMG_1.xmp).
    """
    sidecar = photo.with_suffix(".xmp")
    try:
        if not sidecar.is_file() or not is_lensledger_sidecar(sidecar.read_text(encoding="utf-8")):
            return False
        stem = photo.stem.casefold()
        for sibling in photo.parent.iterdir():
            if (sibling.name != photo.name and sibling.stem.casefold() == stem
                    and sibling.suffix.lower() in MEDIA_EXTENSIONS):
                return False
    except (OSError, UnicodeDecodeError):
        return False
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    parent = Path(relative).parent
    destination = (metadata_backup_root() / parent /
                   metadata_backups.backup_name(sidecar.stem, "before-sidecar-removal-", timestamp, ".xmp")).resolve()
    destination.relative_to(metadata_backup_root().resolve())
    destination.parent.mkdir(parents=True, exist_ok=True)
    file_moves.safe_move(sidecar, destination)
    return True


def sidecar_owner(photo: Path) -> Path:
    """The one picture whose tags go into the sidecar all same-named pictures share.

    IMG_1.jpg and IMG_1.cr2 both answer to IMG_1.xmp. A file that cannot carry
    tags itself (a RAW file, a GIF) owns it, since the sidecar is the only place
    its tags can go; among equals the first name does. Videos are not written to,
    so they never compete.
    """
    stem = photo.stem.casefold()
    candidates = [photo]
    try:
        for sibling in photo.parent.iterdir():
            if (sibling.name != photo.name and sibling.stem.casefold() == stem
                    and sibling.suffix.lower() in MEDIA_EXTENSIONS
                    and sibling.suffix.lower() not in VIDEO_EXTENSIONS):
                candidates.append(sibling)
    except OSError:
        return photo
    return min(candidates, key=lambda item: (item.suffix.lower() in PUBLISHABLE_EXTENSIONS, item.name.casefold()))


def write_photo_sidecar(photo: Path, data: dict) -> Path:
    """Write the sidecar for one photo, or raise SidecarRefused saying why not."""
    owner = sidecar_owner(photo)
    if owner != photo:
        raise SidecarRefused(
            f"{photo.name} shares the name {photo.with_suffix('.xmp').name} with {owner.name}, "
            f"which keeps its tags there, so no sidecar was written for it")
    return write_sidecar(
        photo,
        title=data["subject"],
        description=data["description"],
        keywords=data["keywords"],
        people=data["people"],
        rating=data["rating"],
    )
WEB_ROOT = Path(__file__).parent.parent / "web"
WEB_ASSET_NAME_RE = re.compile(r"(?:css|js)/[a-z][a-z0-9-]*\.(?:css|js)|img/[a-z][a-z0-9-]*\.(?:png|jpg|svg)")
WEB_ASSET_CONTENT_TYPES = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml"}


def asset_url(name: str) -> str:
    """A web asset URL that changes on every release, so the browser cache
    is safely bypassed after an update without needing any other cache-busting."""
    return f"/web/{name}?v={APP_VERSION}"


def _on_disk_app_version(install_root: Path) -> str | None:
    """Read APP_VERSION straight from product.py on disk, bypassing the
    already-imported APP_VERSION above -- which stays frozen at whatever it
    was when this process started, even after `git pull` changes the file."""
    try:
        text = (install_root / "src" / "product.py").read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
    return match.group(1) if match else None


def bootstrap_attr(values: dict[str, object]) -> str:
    """A data-ll="..." <body> attribute that hands page data to an externally-
    served JS file, which reads it with JSON.parse(document.body.dataset.ll).

    Kept to one JSON.stringify per page instead of interpolating individual
    values into hand-written JS, so there is exactly one place per page where
    server data crosses the HTML boundary -- and one place to escape it. Using
    an attribute rather than an inline <script> means no page needs inline
    script content, so the CSP below can omit 'unsafe-inline' for scripts.
    """
    return f'data-ll="{html.escape(json.dumps(values), quote=True)}"'


_NAV_ICONS = {
    "home": '<path d="M3 11.5 12 4l9 7.5"/><path d="M5.5 10v9.5h4.5V14h4v5.5h4.5V10"/>',
    "scan": '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>',
    "people": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6"/><path d="M16 4.7a3.3 3.3 0 0 1 0 6.1"/><path d="M18 14.3c2 .8 3.5 2.8 3.5 5.7"/>',
    "tag": '<path d="M3.5 12.5V4.5h8l9 9-8 8z"/><circle cx="7.8" cy="8.8" r="1.1"/>',
    "archive": '<rect x="3" y="4" width="18" height="4.5" rx="1"/><path d="M5 8.5V19h14V8.5"/><path d="M10 12.5h4"/>',
    "publish": '<path d="M12 15.5V4"/><path d="m7 8.5 5-4.5 5 4.5"/><path d="M4 15.5V20h16v-4.5"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3c3 3.2 3 14.8 0 18-3-3.2-3-14.8 0-18z"/>',
    "copy": '<rect x="8.5" y="8.5" width="12" height="12" rx="2"/><path d="M15.5 8.5V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7.5a2 2 0 0 0 2 2h2.5"/>',
    "camera": '<path d="M3.5 8h3.7l1.8-3h6l1.8 3h3.7v11.5h-17z"/><circle cx="12" cy="13.5" r="3.5"/>',
    "sliders": '<path d="M4 7h9"/><path d="M19 7h1"/><circle cx="16" cy="7" r="2.2"/><path d="M4 17h1"/><path d="M11 17h9"/><circle cx="8" cy="17" r="2.2"/>',
    "book": '<path d="M4 19V5.5A2.5 2.5 0 0 1 6.5 3H19v15H6.5A2.5 2.5 0 0 0 4 20.5 2.5 2.5 0 0 0 6.5 21H19"/>',
    "file": '<path d="M6 3h8l5 5v13H6z"/><path d="M14 3v5h5"/><path d="M9 13h6"/><path d="M9 17h6"/>',
    "help": '<circle cx="12" cy="12" r="9"/><path d="M9.6 9.4a2.5 2.5 0 1 1 3.6 2.2c-.8.4-1.2.9-1.2 1.8"/><path d="M12 17.2v.01"/>',
    "bug": '<path d="M9 9h6v6a3 3 0 0 1-6 0z"/><path d="M9 8a3 3 0 0 1 6 0"/><path d="M5 12.5h4"/><path d="M15 12.5h4"/><path d="m6 6 3 2"/><path d="m18 6-3 2"/><path d="m6 19.5 3-2.5"/><path d="m18 19.5-3-2.5"/>',
    "clipboard": '<path d="M9 4h6v3H9z"/><path d="M8 5.5H6.5a1 1 0 0 0-1 1V20a1 1 0 0 0 1 1h11a1 1 0 0 0 1-1V6.5a1 1 0 0 0-1-1H16"/>',
    "update": '<circle cx="12" cy="12" r="9"/><path d="M12 16.5v-9"/><path d="m8.2 11.2 3.8-3.7 3.8 3.7"/>',
    "restart": '<path d="M20 12a8 8 0 1 1-2.6-5.9"/><path d="M20.5 4v4.5H16"/>',
    "terminal": '<rect x="3" y="4.5" width="18" height="15" rx="2"/><path d="m7 10 3 2.5L7 15"/><path d="M13 15h4"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5"/><path d="M12 7.7v.01"/>',
    "trash": '<path d="M4 7h16"/><path d="M9 7V4.5h6V7"/><path d="M6.5 7l1 13h9l1-13"/><path d="M10 11v5.5"/><path d="M14 11v5.5"/>',
}


def nav_icon(name: str) -> str:
    return (
        '<svg class="menu-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
        f'{_NAV_ICONS[name]}</svg>'
    )



def nav_menu(current_page: str = "", library_root: str = "") -> str:
    def _link(href, label, page_key, icon):
        active = " active" if current_page == page_key else ""
        return f'<a class="menu-item{active}" href="{href}">{nav_icon(icon)}<span>{label}</span></a>'

    lib_display = html.escape(library_root) if library_root else ""
    lib_footer = (
        '<div class="menu-library">'
        f'<span class="menu-library-label">Current library</span>'
        f'<a href="/settings#libraries" class="menu-library-path" title="{html.escape(library_root)}">{lib_display}</a>'
        '</div>'
    ) if library_root else ""

    lib_line = f'<p>Current photo library: <code>{html.escape(library_root)}</code></p>' if library_root else ""

    about_modal = (
        '<div class="about-overlay" id="aboutOverlay">'
        '<div class="about-panel">'
        '<button type="button" class="about-close" id="aboutClose">&times;</button>'
        '<div class="about-hero">'
        f'<img src="/logo.png?v={APP_VERSION}" alt="LensLedger" class="about-logo">'
        f'<h2 class="about-title">{APP_NAME}</h2>'
        f'<p class="about-tagline">{APP_TAGLINE}</p>'
        f'<span class="about-version">v{APP_VERSION}</span>'
        '</div>'
        '<div class="about-body">'
        + (f'<div class="about-library"><span class="about-library-label">Current library</span>'
           f'<span class="about-library-path">{html.escape(library_root)}</span></div>'
           if library_root else "")
        + '<p>Local-first photo and video indexing, search, people review, and safe metadata publishing for Windows. '
        'Your photos stay on your machine &mdash; nothing is uploaded, no cloud required.</p>'
        '<p>Each library has a separate index. Changes are written into your photos shortly after you make them, or on your schedule from '
        '<a href="/publish">Publish photos</a> when automatic writing is off. '
        'Every write creates a safety backup and verifies the picture pixels afterward.</p>'
        '<div class="about-divider"></div>'
        '<p class="about-section-label">Other projects by the developer</p>'
        '<div class="about-projects">'
        '<a href="https://github.com/WeirDave/WaxFrame-Professional" target="_blank" rel="noopener" class="about-project">'
        '<strong>WaxFrame Professional</strong><span>Multi-AI document refinement in your browser.</span></a>'
        '<a href="https://github.com/WeirDave/WaxFrame-Free" target="_blank" rel="noopener" class="about-project">'
        '<strong>WaxFrame Free</strong><span>Standalone browser-based free version. No install required.</span></a>'
        '<a href="https://github.com/WeirDave/Subscription-Wizard" target="_blank" rel="noopener" class="about-project">'
        '<strong>Subscription Wizard</strong><span>Firefox extension to compare and manage Amazon Subscribe &amp; Save subscriptions.</span></a>'
        '<a href="https://github.com/WeirDave/WD-Wireless-Tools" target="_blank" rel="noopener" class="about-project">'
        '<strong>WD Wireless Tools</strong><span>Ekahau workflow tools for wireless network professionals.</span></a>'
        '</div>'
        '</div></div></div>'
    )

    return (
        '<div class="menu-backdrop" id="menuBackdrop"></div>'
        '<nav class="menu-panel" id="menuPanel" aria-label="Main menu">'
        '<div class="menu-panel-header">'
        '<div class="menu-panel-brand">'
        f'<img src="/logo.png?v={APP_VERSION}" alt="">'
        '<div class="menu-panel-brand-text">'
        f'<span class="menu-panel-title">{APP_NAME}</span>'
        f'<span class="menu-panel-tagline">{APP_TAGLINE}</span>'
        f'<span class="menu-panel-version">v{APP_VERSION}</span>'
        '<button type="button" class="menu-panel-about-btn" data-panel="about">' + nav_icon("info") + 'About</button>'
        '</div></div>'
        '<button type="button" class="menu-close-btn" id="menuClose">&times;</button>'
        '</div>'
        '<div class="menu-body">'
        '<details class="menu-section" open>'
        '<summary class="menu-section-label">Navigation</summary>'
        + _link("/", "Home", "home", "home")
        + _link("/scan-photos", "Scan photos", "scan-photos", "scan")
        + _link("/?scope=people", "People Index", "people-directory", "people")
        + _link("/people", "Tag faces", "people", "tag")
        + _link("/people/set-aside", "Set-aside faces", "set-aside", "archive")
        + _link("/publish", "Publish photos", "publish", "publish")
        + _link("/map", "Photo map", "map", "globe")
        + _link("/?scope=duplicates", "Duplicate photos", "duplicates", "copy")
        + '<button type="button" class="menu-item" data-panel="trash">' + nav_icon("trash") + '<span>Trash &amp; restore</span></button>'
        + _link("/auto-import", "Auto-import photos", "auto-import", "camera")
        + _link("/settings", "Settings", "settings", "sliders")
        + '</details>'
        '<div class="menu-divider"></div>'
        '<details class="menu-section">'
        '<summary class="menu-section-label">Help &amp; Support</summary>'
        '<button type="button" class="menu-item" data-panel="guide">' + nav_icon("book") + '<span>Quick guide</span></button>'
        + '<a class="menu-item" href="/manual" target="_blank" rel="noopener">' + nav_icon("file") + '<span>User manual</span></a>'
        + '<a class="menu-item" href="https://github.com/WeirDave/LensLedger/issues" target="_blank" rel="noopener">' + nav_icon("help") + '<span>Help &amp; support</span></a>'
        '<button type="button" class="menu-item" id="reportIssueMenu">' + nav_icon("bug") + '<span>Report an issue</span></button>'
        '<button type="button" class="menu-item" id="copyDiagnosticsMenu">' + nav_icon("clipboard") + '<span>Copy diagnostics</span></button>'
        '<button type="button" class="menu-item" id="updateMenu" data-panel="update">' + nav_icon("update") + '<span>Check for updates</span></button>'
        '<button type="button" class="menu-item" id="restartServerMenu">' + nav_icon("restart") + '<span>Restart server</span></button>'
        '</details>'
        '<div class="menu-divider"></div>'
        '<details class="menu-section">'
        '<summary class="menu-section-label">Advanced</summary>'
        + _link("/dev-tools", "Dev tools", "dev-tools", "terminal")
        + '</details>'
        + lib_footer
        + '</div></nav>'
        + about_modal
    )


def optional_requirements(section: str) -> list[str]:
    """The packages listed, commented out, under `# [section]` in
    requirements.txt -- kept as comments so the first-launch
    `pip install -r requirements.txt` leaves the optional features out."""
    lines = (Path(__file__).parent.parent / "requirements.txt").read_text(encoding="utf-8").splitlines()
    packages: list[str] = []
    inside = False
    for line in lines:
        if line.startswith("# ["):
            inside = line.startswith(f"# [{section}]")
        elif not line.strip():
            inside = False
        elif inside and line.startswith("#   "):
            packages.append(line[4:].strip())
    if not packages:
        raise ValueError(f"requirements.txt lists no packages for {section}")
    return packages


def torch_requirement(packages: list[str]) -> str:
    """The torch line from a requirements section ("torch>=2.13,<3")."""
    return next((package for package in packages if package.lower().startswith("torch")), "torch")


def apply_pending_gpu_switch() -> None:
    """Carry out a queued switch to the NVIDIA build of PyTorch. Runs at the very
    start, before anything has loaded PyTorch, because Windows will not replace
    files a running program holds open."""
    marker = data_root() / SEMANTIC_GPU_SWITCH_MARKER
    if not marker.exists():
        return
    try:
        parts = list(json.loads(marker.read_text(encoding="ascii")).get("parts", []))
    except (OSError, ValueError, AttributeError):
        parts = ["torch", "faces"]
    try:
        marker.unlink()
    except OSError:
        pass
    tag = semantic_cuda_wheel_tag()
    if not tag:
        console_log("Graphics-card support: no NVIDIA card found, nothing to switch")
        return
    if "torch" in parts:
        requirement = torch_requirement(optional_requirements("meaning-search"))
        console_log("Graphics-card support: downloading PyTorch with NVIDIA support (about 2.5 GB). "
                    "LensLedger opens when this finishes.")
        ok, _tail = semantic_run_pip(semantic_cuda_torch_pip_args(requirement, tag), timeout=3600, stream=True)
        console_log("Graphics-card support: installed, meaning search will now use your graphics card" if ok
                    else "Graphics-card support: the download failed, meaning search keeps using the processor. "
                         "Try again from the Scan your photos page.")
    # After PyTorch, so face detection can share its CUDA libraries.
    if "faces" in parts and face_gpu_switch_available():
        console_log("Graphics-card support: switching face detection to the graphics-card runtime…")
        ok, _tail = switch_faces_to_gpu(optional_requirements("face-locations"))
        console_log("Graphics-card support: installed, face detection will now use your graphics card" if ok
                    else "Graphics-card support: the download failed, face detection keeps using the processor. "
                         "Try again from the Scan your photos page.")


EXIFTOOL_PATH = Path(__file__).parent.parent / "tools" / "ExifTool" / "ExifTool.exe"
def metadata_backup_root() -> Path:
    """Where safety copies of photos are kept.

    Resolved on every call. Held as a module constant this pointed at whatever
    the data folder was when the module first loaded, so anything that changed
    it afterwards still wrote copies of photos into the original location.
    """
    return backup_root()


def clean_tag(value: str) -> str:
    return " ".join(value.strip().split())[:120]


def like_pattern(value: str) -> str:
    """Build a SQL LIKE '%...%' pattern that matches a value literally.

    Without escaping, a user typing "%" or "_" gets surprisingly broad
    matches instead of searching for those literal characters. Pair with
    ``LIKE ? ESCAPE '\\'`` in the query.
    """
    escaped = LIKE_ESCAPE_RE.sub(r"\\\1", value)
    return f"%{escaped}%"


def asset_rating(con: sqlite3.Connection, relative_path: str) -> int:
    row = con.execute("SELECT rating FROM asset_ratings WHERE relative_path=?", (relative_path,)).fetchone()
    return int(row[0]) if row else 0


# A photo counts as described once it has a subject, tags from its own
# metadata, or a confirmed person. Tags inferred from the folder name do not
# count, and neither do tags the user has hidden for that photo.
UNTAGGED_CLAUSE = """NOT EXISTS (
    SELECT 1 FROM asset_tags at JOIN tags t ON t.id=at.tag_id
    WHERE at.asset_id=a.id
      AND at.source IN ('subject','asset_rule','embedded_xmp','embedded_people','person')
      AND NOT EXISTS (
          SELECT 1 FROM asset_tag_exclusions e
          WHERE e.relative_path=a.relative_path AND e.tag=t.name
      )
)"""


def newest_photo_id(con: sqlite3.Connection) -> int:
    """The id of the most recently added photo. Photos are numbered as they are
    found, so a page can tell that a scan has added more since it opened."""
    return int(con.execute("SELECT COALESCE(MAX(id), 0) FROM assets").fetchone()[0])


def count_untagged(con: sqlite3.Connection) -> int:
    return int(con.execute(
        f"SELECT COUNT(*) FROM assets a WHERE a.in_review_bin=0 AND {UNTAGGED_CLAUSE}"
    ).fetchone()[0])


def attach_ratings(con: sqlite3.Connection, items: list[dict]) -> list[dict]:
    """Add each photo's star rating (0 when unrated) for the filmstrip."""
    if not items:
        return items
    ids = [int(item["id"]) for item in items]
    placeholders = ",".join("?" for _ in ids)
    ratings = {int(row[0]): int(row[1]) for row in con.execute(
        f"""SELECT a.id, r.rating FROM assets a JOIN asset_ratings r ON r.relative_path=a.relative_path
            WHERE a.id IN ({placeholders})""", ids,
    )}
    for item in items:
        item["rating"] = ratings.get(int(item["id"]), 0)
    return items


def _search_word(con: sqlite3.Connection, word: str) -> str:
    """The word as search_fts is asked for it. A word no photo holds whole is
    taken as the beginning of one, so "pic" finds "picnic" while "cat" does not
    also bring up "cathedral"."""
    quoted = f'"{word}"'
    if len(word) < 3 or not any(character.isalpha() for character in word):
        return quoted
    if con.execute("SELECT 1 FROM search_fts WHERE search_fts MATCH ? LIMIT 1", (quoted,)).fetchone():
        return quoted
    return quoted + "*"


def _is_part_of_a_name(con: sqlite3.Connection, word: str) -> bool:
    pattern = like_pattern(f" {word} ")
    return con.execute(
        """SELECT 1 FROM people WHERE ' ' || name || ' ' LIKE ? ESCAPE '\\'
           UNION ALL SELECT 1 FROM person_aliases WHERE ' ' || alias || ' ' LIKE ? ESCAPE '\\' LIMIT 1""",
        (pattern, pattern),
    ).fetchone() is not None


def _matching_photos(
    con: sqlite3.Connection, where: str, values: list[object], words: list[str], phrase: str,
) -> tuple[list[tuple[int, str]], str]:
    """(id, capture date) of the photos passing ``where`` whose text holds every
    word, or that show a person or group ``phrase`` names, and the full-text
    expression used. Without words, every photo passing ``where``."""
    if not words:
        rows = con.execute(f"SELECT a.id, a.capture_date FROM assets a WHERE {where}", values)
        return [(int(row[0]), row[1]) for row in rows], ""
    match_expr = " AND ".join(_search_word(con, word) for word in words)
    person_pattern = like_pattern(phrase)
    ids_sql = f"""
        SELECT a.id, a.capture_date FROM search_fts JOIN assets a ON a.id=search_fts.asset_id
        WHERE search_fts MATCH ? AND {where}
        UNION
        SELECT a.id, a.capture_date FROM assets a
        WHERE {where} AND EXISTS (
            SELECT 1 FROM asset_people ap JOIN people p ON p.id=ap.person_id
            LEFT JOIN person_aliases pa ON pa.person_id=p.id
            WHERE ap.asset_id=a.id AND ap.state='confirmed'
              AND (p.name LIKE ? ESCAPE '\\' OR pa.alias LIKE ? ESCAPE '\\')
        )
        UNION
        SELECT a.id, a.capture_date FROM assets a
        WHERE {where} AND EXISTS (
            SELECT 1 FROM asset_people ap
            JOIN person_group_members pgm ON pgm.person_id=ap.person_id
            JOIN person_groups pg ON pg.id=pgm.group_id
            WHERE ap.asset_id=a.id AND ap.state='confirmed'
              AND pg.name LIKE ? ESCAPE '\\'
        )
    """
    ids_values = [match_expr, *values, *values, person_pattern, person_pattern, *values, person_pattern]
    return [(int(row[0]), row[1]) for row in con.execute(ids_sql, ids_values)], match_expr


def search_everything_scope(
    con: sqlite3.Connection, base_where: str, base_values: list[object],
    tokens: list[str], query: str, sort: str, order: str, page_number: int,
) -> tuple[list[dict], int]:
    """Fetch one page of scope='all' search results (base_where has no
    leading WHERE and applies only the non-search filters: review-bin state,
    selected date).

    A photo can match three independent ways here: its indexed text/tags, a
    confirmed person's name/alias, or, when the search names a date, being taken
    then and matching the other words. FTS5 refuses to use MATCH at all -- not
    even to just list ids, let alone rank them -- once it sits inside an OR
    with anything else in the same WHERE clause. The previous version of
    this query did exactly that (`search_fts MATCH ? OR EXISTS(...)`), which
    meant every scope='all' search with a real query raised
    "unable to use function MATCH in the requested context" and silently
    returned zero results. Querying each way independently and combining
    with UNION sidesteps the restriction entirely, and as a side benefit
    gives the FTS branch a real bm25 rank to sort by.
    """
    # Punctuation standing alone matches no photo, so it is not asked for.
    words = [token for token in tokens if SEARCHABLE_RE.search(token)]
    if not words:
        return [], 0
    found_dates: dict[int, str] = {}
    expressions: list[str] = []
    searches = [(base_where, base_values, words, query)]
    named = search_date(words)
    # A month on its own that is also someone's name means the person.
    if named and not (named.month and not (named.year or named.day) and any(
            _is_part_of_a_name(con, word) for word in set(words) - set(named.words))):
        date_clauses, date_values = named.clauses()
        searches.append((" AND ".join([base_where, *date_clauses]), [*base_values, *date_values],
                         list(named.words), " ".join(named.words)))
    for where, values, wanted, phrase in searches:
        matched, expression = _matching_photos(con, where, values, wanted, phrase)
        found_dates.update(matched)
        if expression:
            expressions.append(expression)
    matches = list(found_dates.items())
    total = len(matches)
    if not matches:
        return [], 0

    # The matches go into a temporary table instead of an IN (?,?,...) list,
    # which SQLite refuses once a search matches more than about 32,000 photos.
    con.execute("CREATE TEMP TABLE IF NOT EXISTS _match_ids(id INTEGER PRIMARY KEY)")
    con.execute("DELETE FROM _match_ids")
    con.executemany("INSERT OR IGNORE INTO _match_ids(id) VALUES (?)", ((asset_id,) for asset_id, _date in matches))

    if sort != "relevance":
        rows = con.execute(
            f"""SELECT id,filename,folder,capture_date,media_type FROM assets AS a
                WHERE id IN (SELECT id FROM _match_ids) ORDER BY {order} LIMIT ? OFFSET ?""",
            [PAGE_SIZE, (page_number - 1) * PAGE_SIZE],
        ).fetchall()
        return [dict(row) for row in rows], total

    scores: dict[int, float] = {}
    # The whole search comes first, so its rank is the one a photo keeps.
    for expression in expressions:
        for asset_id, rank in con.execute(
            "SELECT search_fts.asset_id, search_fts.rank FROM search_fts "
            "WHERE search_fts MATCH ? AND search_fts.asset_id IN (SELECT id FROM _match_ids)",
            [expression],
        ):
            scores.setdefault(int(asset_id), float(rank))
    # Best FTS matches first; ids with no FTS hit at all (a person's name or a
    # date alone) fall back to newest-first.
    ranked_ids = sorted((aid for aid in found_dates if aid in scores), key=scores.__getitem__)
    unranked_ids = sorted(
        (aid for aid in found_dates if aid not in scores),
        key=lambda aid: found_dates[aid] or "",
        reverse=True,
    )
    page_ids = (ranked_ids + unranked_ids)[(page_number - 1) * PAGE_SIZE: page_number * PAGE_SIZE]
    if not page_ids:
        return [], total
    placeholders = ",".join("?" for _ in page_ids)
    found = {
        int(row["id"]): dict(row) for row in con.execute(
            f"SELECT id,filename,folder,capture_date,media_type FROM assets WHERE id IN ({placeholders})",
            page_ids,
        )
    }
    items = [found[aid] for aid in page_ids if aid in found]
    return items, total


def rating_place_filters(min_rating: int, near_point) -> tuple[list[str], list[object]]:
    """The minimum-rating and map-location clauses shared by the photo list and
    the duplicate clean-up, so both always mean the same set of photos."""
    clauses: list[str] = []
    values: list[object] = []
    if min_rating:
        clauses.append("""EXISTS (
                SELECT 1 FROM asset_ratings r WHERE r.relative_path=a.relative_path AND r.rating>=?
            )""")
        values.append(min_rating)
    if near_point:
        clauses.append("ROUND(a.gps_latitude,1)=? AND ROUND(a.gps_longitude,1)=?")
        values.extend(near_point)
    return clauses, values


def split_tags(value: str) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for part in value.split(";"):
        tag = clean_tag(part)
        if tag and tag.casefold() not in seen:
            result.append(tag)
            seen.add(tag.casefold())
    return result


# "-m" lets ExifTool write past its "[minor]" errors. Older cameras and some
# photo editors leave maker-note offsets ExifTool cannot vouch for, and without
# it every EXIF write to such a photo is refused outright. The maker note is
# carried over unchanged, and every write still keeps a safety copy and
# verifies the pixels afterwards.
EXIFTOOL_WRITE_OPTIONS = ("-m", "-overwrite_original", "-charset", "iptc=UTF8")


class EmbeddingRefused(ValueError):
    """ExifTool will not rewrite this file because the file itself is damaged."""


# ExifTool refuses to rewrite a JPEG whose image data never reaches an end
# marker when a maker trailer follows it (some phone panoramas are saved this
# way). Nothing short of rewriting the image data could change that.
_DAMAGED_FILE_ERRORS = ("JPEG EOI marker not found",)

# A broken offset in the EXIF block stops ExifTool rebuilding that block, while
# XMP and IPTC -- separate segments -- still write normally.
_BROKEN_EXIF_BLOCK = re.compile(r"Error reading \w+ data in IFD\d")


def _exiftool_argument_line(argument: str, escaped: bool) -> str:
    if escaped and argument.startswith("-") and "=" in argument:
        name, value = argument.split("=", 1)
        value = (value.replace("\\", "\\\\").replace("\n", "\\n")
                 .replace("\r", "\\r").replace("\t", "\\t"))
        if value[:1] == " ":
            value = "\\x20" + value[1:]
        argument = f"{name}={value}"
    return argument + "\n"


def _run_exiftool(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    if not EXIFTOOL_PATH.is_file():
        raise ValueError("The metadata publishing tool is not installed")
    # Arguments go through a UTF-8 argument file, never the command line:
    # ExifTool reads its command line in the Windows ANSI code page, which
    # turns any other character -- in a keyword, a name, or a file name --
    # into "?". A "?" in a file name is then taken as a wildcard ("No
    # matching files"). -ec lets a value carry line breaks in that file.
    escaped = any(a.startswith("-") and "=" in a for a in arguments)
    handle, argfile = tempfile.mkstemp(prefix="lensledger-exiftool-", suffix=".args")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.writelines(_exiftool_argument_line(a, escaped) for a in arguments)
        result = subprocess.run(
            [str(EXIFTOOL_PATH), "-charset", "filename=utf8", *(["-ec"] if escaped else []),
             "-@", argfile],
            capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=120, check=False,
        )
    finally:
        Path(argfile).unlink(missing_ok=True)
    if result.returncode:
        message = (result.stderr or result.stdout or "Metadata publishing failed").strip()
        if any(error in message for error in _DAMAGED_FILE_ERRORS):
            raise EmbeddingRefused(
                "the image data in this file is incomplete (it has no end marker), "
                "so tags cannot be embedded without rewriting the picture"
            )
        raise ValueError(message)
    return result


def _write_in_place(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    """Write, and if the EXIF block is unreadable, write everything else."""
    try:
        return _run_exiftool(arguments)
    except EmbeddingRefused:
        raise
    except ValueError as exc:
        if not _BROKEN_EXIF_BLOCK.search(str(exc)):
            raise
        kept = [a for a in arguments if not a.startswith(("-EXIF:", "-IFD0:"))]
        if kept == arguments:
            raise
        return _run_exiftool(kept)


_MISNAMED_FILE = re.compile(r"Not a valid \w+ \(looks more like an? (\w+)\)")


def _work_copy_suffix(message: str, target: Path) -> str | None:
    """The extension a short-named working copy needs, when the photo itself
    cannot be written where it is: ExifTool refuses a file whose extension
    does not match its contents (a PNG saved as .jpg), and one whose name is
    too long for its own temporary file (the name plus "_exiftool_tmp" past
    the 255-character limit)."""
    misnamed = _MISNAMED_FILE.search(message)
    if misnamed:
        return "." + misnamed.group(1).lower()
    if "Error creating file" in message:
        return target.suffix
    return None


def _run_exiftool_write(options: list[str], target: Path) -> subprocess.CompletedProcess[str]:
    """Write `options` to the photo at `target`; if it cannot be written where
    it is, write a short-named copy and put that back over it.

    The photo is a parameter of its own rather than read back off the end of
    the argument list, because the copy below overwrites it: a caller that
    appended one more option after the path would otherwise have that value
    treated as the file to replace."""
    try:
        return _write_in_place([*options, str(target)])
    except EmbeddingRefused:
        raise
    except ValueError as exc:
        suffix = _work_copy_suffix(str(exc), target)
        if suffix is None:
            raise
    folder = Path(tempfile.mkdtemp(prefix="lensledger-write-"))
    try:
        work = folder / f"photo{suffix}"
        shutil.copy2(target, work)
        result = _write_in_place([*options, str(work)])
        shutil.copy2(work, target)
        return result
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _replace_file(target: Path, source: Path) -> None:
    """Put a copy of `source` at `target` in one step, so the photo ends up as
    one file or the other and never as part of each."""
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".lensledger-", suffix=".restoring")
    os.close(handle)
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _put_back_after_failed_write(path: Path, backup: Path, before: os.stat_result) -> None:
    """Undo a write that failed. A file the write never changed, such as one
    another program is holding, is left alone."""
    try:
        now = path.stat()
    except FileNotFoundError:
        pass
    else:
        if (now.st_size, now.st_mtime_ns) == (before.st_size, before.st_mtime_ns):
            return
    _replace_file(path, backup)


def _decode_unmarked_iptc(value: object) -> object:
    """Read IPTC text from a file that does not declare a character set.

    ExifTool reads such text as cp1252, one character per byte, but LensLedger
    and much other software store UTF-8 there. Asking ExifTool for UTF-8
    instead would turn genuine cp1252 letters into "?", so the stored bytes are
    recovered here and read as UTF-8 only when they are valid UTF-8.
    """
    if isinstance(value, list):
        return [_decode_unmarked_iptc(item) for item in value]
    if not isinstance(value, str):
        return value
    try:
        stored = bytearray()
        for character in value:
            try:
                stored += character.encode("cp1252")
            except UnicodeEncodeError:
                # The bytes cp1252 leaves undefined arrive as the same number.
                stored += character.encode("latin-1")
        return stored.decode("utf-8")
    except UnicodeError:
        return value


def _exiftool_values(path: Path) -> dict[str, object]:
    result = _run_exiftool([
        "-j", "-G1", "-struct", "-EXIF:ImageDescription", "-XMP-dc:Description",
        "-IPTC:Caption-Abstract", "-XMP-dc:Title", "-IPTC:ObjectName",
        "-XMP-photoshop:Headline", "-XMP-dc:Subject", "-IPTC:Keywords",
        "-XMP-microsoft:LastKeywordXMP", "-XMP-iptcExt:PersonInImage",
        "-XMP-xmp:Rating", "-IPTC:CodedCharacterSet", str(path),
    ])
    rows = json.loads(result.stdout)
    values = rows[0] if rows else {}
    if values.pop("IPTC:CodedCharacterSet", None) != "UTF8":
        for field in values:
            if field.startswith("IPTC:"):
                values[field] = _decode_unmarked_iptc(values[field])
    return values


def create_verified_database_backup(db_path: Path) -> Path:
    """Create an SQLite online backup and refuse to keep an invalid copy."""
    return catalog_backups.create(db_path)


_due_backup_lock = threading.Lock()


def _take_due_backup(database, opening: bool = False) -> None:
    """The daily copy of the catalog, if one is due. A failure is reported and
    never stops what was about to happen. `opening` is the copy taken before the
    page is available: only a new version needs one there, and a daily copy
    waits until LensLedger is open."""
    def announce(size: int) -> None:
        wait = (f" This can take a minute or more. {APP_NAME} opens when it finishes; "
                "keep this window open.") if opening else ""
        shown = f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{max(1, round(size / 1e6))} MB"
        console_log(f"Database backup: copying the database ({shown}).{wait}")

    try:
        # A scan and the hourly check can both find the same copy due.
        with _due_backup_lock:
            made = catalog_backups.ensure_recent(Path(database), on_start=announce, new_version_only=opening)
    except (OSError, ValueError, sqlite3.Error) as exc:
        console_log(f"Database backup: could not be taken — {exc}")
        return
    if made:
        console_log(f"Database backup: saved {made.name}")


def _settle_interrupted_moves(database) -> None:
    """Undo moves to or from the Review Bin that were cut off part way."""
    try:
        # No move is in progress while this is held.
        with SearchHandler.photo_file_lock:
            report = file_moves.settle(database)
    except (OSError, sqlite3.Error) as exc:
        console_log(f"Review Bin: unfinished moves could not be checked — {exc}")
        return
    for line in report:
        console_log(f"Review Bin: {line}")


_CUT_OFF = "A write to this photo was cut off, and "


def settle_unfinished_write(con, root: Path, record) -> str:
    """Close the record of a write that never recorded finishing, when there is
    nothing for the person to decide. Returns "" when it is closed, otherwise
    what stops LensLedger from closing it. The caller holds photo_file_lock."""
    photo = Path(root) / record["relative_path"]
    copy = Path(record["backup_path"])
    try:
        if copy.is_file():
            if not photo.is_file():
                return _CUT_OFF + ("the photo is no longer in its folder. Put back the safety "
                                   "copy to return it.")
            if is_cloud_placeholder(photo.stat(), photo):
                return _CUT_OFF + ("the photo is stored online only, so LensLedger cannot check "
                                   "it. Make it available offline and open it, then choose below.")
            if metadata_backups.file_digest(photo) == metadata_backups.file_digest(copy):
                # The write never reached the photo.
                con.execute("DELETE FROM metadata_publications WHERE id=?", (record["id"],))
                return ""
            if _pixel_hash(photo) != _pixel_hash(copy):
                return _CUT_OFF + ("the picture no longer matches the safety copy made just "
                                   "before. Open the photo: keep it if it looks right, otherwise "
                                   "put back the safety copy.")
        elif not copy.resolve().is_relative_to(metadata_backup_root().resolve()):
            # A copy kept somewhere else, such as by another computer sharing
            # this library, may still exist there.
            return _CUT_OFF + ("its safety copy is not on this computer. Open the photo and, if "
                               "it looks right, keep it.")
    except Exception as exc:
        return _CUT_OFF + (f"LensLedger could not check the picture ({exc}). Open the photo, "
                           "then choose below.")
    # written_digest stays empty, so restoring over this photo asks first.
    con.execute("UPDATE metadata_publications SET completed_at=? WHERE id=?",
                (utc_now(), record["id"]))
    return ""


def settle_unfinished_writes_of(con, root: Path, asset_id: int) -> str:
    """settle_unfinished_write for each of one photo's. Returns the first reason
    one is left open, or ""."""
    reasons = [settle_unfinished_write(con, root, record) for record in con.execute(
        """SELECT * FROM metadata_publications
           WHERE asset_id=? AND completed_at IS NULL AND restored_at IS NULL ORDER BY id""",
        (asset_id,),
    ).fetchall()]
    return next((reason for reason in reasons if reason), "")


def _settle_unfinished_writes(database, root) -> None:
    """Close every unfinished write that needs no decision, and list the rest
    as not written, where they can be decided."""
    database = Path(database)
    if not database.is_file():
        return
    try:
        # No write is in progress while this is held.
        with SearchHandler.photo_file_lock:
            with connect(database) as con:
                rows = con.execute(
                    """SELECT DISTINCT asset_id, relative_path FROM metadata_publications
                       WHERE completed_at IS NULL AND restored_at IS NULL
                             AND asset_id IS NOT NULL"""
                ).fetchall()
                for row in rows:
                    asset_id = int(row["asset_id"])
                    reason = settle_unfinished_writes_of(con, root, asset_id)
                    queued = tag_queue.token_for(con, asset_id)
                    # A photo already waiting or listed starts again.
                    if queued or reason:
                        tag_queue.add(con, [asset_id])
                    if reason:
                        tag_queue.note_failure(con, asset_id, reason)
                    con.commit()
                    console_log(f"Unfinished write: {row['relative_path']} — "
                                f"{reason or 'checked and cleared'}")
    except (OSError, sqlite3.Error) as exc:
        console_log(f"Unfinished writes could not be checked — {exc}")


def _keep_backups_current(handler_class) -> None:
    """Looks soon after opening, then every hour, so a LensLedger left running
    still gets daily copies."""
    time.sleep(60)
    while True:
        _take_due_backup(handler_class.db_path)
        time.sleep(3600)


def _run_library_scan_job(handler_class, root, database, started_at):
    """Run one location/library scan pass, updating handler_class.library_job as it goes."""
    console_log(f"Photo locations: scanning {root}")
    _take_due_backup(database)
    # Before the scan: a photo missing from its place would be taken for deleted.
    _settle_interrupted_moves(database)
    _settle_unfinished_writes(database, root)
    try:
        _lib_started_logged = False
        _lib_last_log_time = time.monotonic()

        def update_progress(counts):
            nonlocal _lib_started_logged, _lib_last_log_time
            scanned = int(counts["scanned"])
            changed = int(counts["changed"])
            errors = int(counts["errors"])
            total_estimate = int(counts.get("total_estimate", 0))
            if not _lib_started_logged and total_estimate > 0:
                console_log(f"Photo locations: ~{total_estimate:,} files to check")
                _lib_started_logged = True
            removed = int(counts.get("removed", 0))
            removing_total = int(counts.get("removing_total", 0))
            now = time.monotonic()
            if removing_total:
                message = f"Removing deleted files from the index — {removed:,} / {removing_total:,}…"
                if now - _lib_last_log_time >= 10 or removed == 0:
                    _lib_last_log_time = now
                    console_log(f"Photo locations: removing deleted files — {removed:,} / {removing_total:,}")
            else:
                message = f"Discovered {scanned:,} media files…"
            if not removing_total and scanned > 0 and now - _lib_last_log_time >= 10:
                _lib_last_log_time = now
                parts = [f"Photo locations: {scanned:,} / ~{total_estimate:,} files checked, {changed:,} changed"]
                if errors:
                    parts.append(f"{errors:,} errors")
                console_log(" — ".join(parts))
            job_counts = {k: v for k, v in counts.items() if k != "error_details"}
            with handler_class.library_lock:
                handler_class.library_job = {
                    "state": "scanning", "message": message,
                    "target_root": str(root), "started_at": started_at,
                    "error_details": counts.get("error_details", []),
                    **job_counts,
                }

        result = scan_library(
            root, database, progress=update_progress,
            should_cancel=handler_class.library_cancel.is_set,
            quiet=True,
        )
        if result not in {0, 2, 3}:
            raise ValueError("the library index did not complete")
        with handler_class.library_lock:
            handler_class.current_library = (root, database)
        try:
            save_library_state(root)
        except OSError as exc:
            # The photos are indexed; only the note of which library is open
            # failed to save. Losing that is not worth discarding the scan.
            console_log(
                "Photo locations: the scan finished, but the record of the current "
                f"library could not be saved — {exc}"
            )
        with connect(database) as con:
            summary = {
                "assets": int(con.execute("SELECT COUNT(*) FROM assets WHERE in_review_bin=0").fetchone()[0]),
                "images": int(con.execute("SELECT COUNT(*) FROM assets WHERE media_type='image' AND in_review_bin=0").fetchone()[0]),
                "videos": int(con.execute("SELECT COUNT(*) FROM assets WHERE media_type='video' AND in_review_bin=0").fetchone()[0]),
                "raw_files": int(con.execute("SELECT COUNT(*) FROM assets WHERE media_type='raw' AND in_review_bin=0").fetchone()[0]),
                "metadata_ready": int(con.execute("SELECT COUNT(*) FROM assets WHERE metadata_scanned=1 AND in_review_bin=0").fetchone()[0]),
                "placeholders": int(con.execute("SELECT COUNT(*) FROM assets WHERE metadata_scanned=0 AND in_review_bin=0").fetchone()[0]),
            }
        with handler_class.library_lock:
            progress_counts = {key: handler_class.library_job.get(key, 0) for key in (
                "scanned", "changed", "unchanged", "removed", "errors", "placeholders"
            )}
            error_details = handler_class.library_job.get("error_details", [])
            state = "cancelled" if result == 3 else "complete"
            error_count = int(progress_counts.get("errors", 0))
            if result == 3:
                message = "Scan paused. Run it again to resume."
            elif error_count:
                message = f"Scan complete with {error_count:,} error{'s' if error_count != 1 else ''} — click the Errors count below for details."
            else:
                message = f"Library ready: {root}"
            handler_class.library_job = {
                "state": state, "message": message,
                "target_root": str(root), "error_details": error_details,
                **progress_counts, "summary": summary,
            }
        changed = int(progress_counts.get("changed", 0))
        removed = int(progress_counts.get("removed", 0))
        errors = int(progress_counts.get("errors", 0))
        total = summary.get("assets", 0)
        if state == "cancelled":
            console_log(f"Photo locations: paused — {changed:,} changed, {total:,} total assets")
        elif errors:
            console_log(f"Photo locations: done with {errors:,} error(s) — {changed:,} changed, {removed:,} removed, {total:,} total assets")
        else:
            console_log(f"Photo locations: done — {changed:,} changed, {removed:,} removed, {total:,} total assets")
        if state == "complete":
            try:
                with connect(database) as con:
                    restored = relink_people_from_embedded_names(con)
                if restored["links"]:
                    console_log(f"[People] Restored {restored['links']:,} link(s) for {restored['people']:,} "
                                f"people on {restored['photos']:,} photos from the names in the photo files")
            except Exception as exc:
                console_log(f"[People] Could not restore links from photo names — {exc}")
        if state == "complete":
            try:
                with connect(database) as con:
                    hash_duplicate_candidates(con)
            except Exception as exc:
                console_log(f"Exact duplicates: files could not be compared ahead of time — {exc}")
        if state == "complete":
            try:
                pending = pending_scan_counts(database, _configured_semantic_model())
                parts = []
                if pending["ocr"]:
                    parts.append(f"{pending['ocr']:,} need OCR")
                if pending["semantic"]:
                    parts.append(f"{pending['semantic']:,} need meaning search")
                if pending["face"]:
                    parts.append(f"{pending['face']:,} need face detection")
                if parts:
                    console_log("Scan status: " + ", ".join(parts))
                else:
                    console_log("Scan status: no photos waiting to be scanned")
            except Exception:
                pass
    except Exception as exc:
        console_log(f"Photo locations: failed — {exc}")
        with handler_class.library_lock:
            handler_class.library_job = {
                "state": "error", "message": str(exc), "target_root": str(root),
            }


# Every state-changing request is logged by the name the user sees on the
# button, so nothing they press can happen invisibly. Routes absent from this
# map are deliberately quiet: they read state or poll, and logging them would
# bury the things that matter.
ACTION_LABELS = {
    "/api/scan-all/start": "Run all scans",
    "/api/scan-all/cancel": "Run all scans — stop requested",
    "/api/library/cancel": "Photo location scan — stop requested",
    "/api/ocr/start": "Text recognition",
    "/api/ocr/cancel": "Text recognition — stop requested",
    "/api/semantic/start": "Meaning search",
    "/api/semantic/cancel": "Meaning search — stop requested",
    "/api/semantic/install": "Meaning search setup",
    "/api/semantic/gpu-setup": "Use my graphics card",
    "/api/semantic/download-model": "Meaning search model download",
    "/api/semantic/delete-model": "Meaning search model removal",
    "/api/faces/start": "Face detection",
    "/api/faces/cancel": "Face detection — stop requested",
    "/api/faces/install": "Face detection setup",
    "/api/faces/find-more": "Find more of this person",
    "/api/faces/name": "Name a face",
    "/api/faces/name-batch": "Name faces in bulk",
    "/api/faces/confirm-remaining": "Confirm all remaining faces",
    "/api/faces/ignore": "Mark as not a person",
    "/api/faces/unknown": "Mark as unknown person",
    "/api/faces/restore": "Put set-aside faces back for review",
    "/api/faces/skip": "Skip faces",
    "/api/faces/unskip": "Show skipped faces again",
    "/api/classify/start": "Classify photos",
    "/api/classify/cancel": "Classify photos — stop requested",
    "/api/write-tags": "Write tags to one photo",
    "/api/write-tags/check": "Check which photos need tags written",
    "/api/write-tags/batch": "Write outstanding tags",
    "/api/write-tags/cancel": "Write outstanding tags — stop requested",
    "/api/publish": "Publish metadata to one photo",
    "/api/publish/restore": "Restore a photo from its safety copy",
    "/api/publish/interrupted": "Settle interrupted photo writes",
    "/api/publish/repair": "Repair a photo",
    "/api/write-queue/retry": "Try writing a photo again",
    "/api/garbled-keywords/check": "Check photos for garbled keywords",
    "/api/garbled-keywords/remove": "Remove garbled keywords",
    "/api/garbled-keywords/cancel": "Garbled keywords — stop requested",
    "/api/photo-backups/clear": "Clear photo safety copies",
    "/api/database/backup": "Create database backup",
    "/api/database/restore": "Restore a database backup",
    "/api/settings/save": "Save settings",
    "/api/settings/export": "Export database",
    "/api/settings/import": "Import database",
    "/api/settings/remove-library": "Remove a library",
    "/api/library/add": "Add a library",
    "/api/library/open": "Open library",
    "/api/library/relocate": "Move a library",
    "/api/ingest/save": "Save auto-import settings",
    "/api/ingest/run": "Run auto-import now",
    "/api/ingest/rename-folder": "Rename an imported folder",
    "/api/ingest/cancel-rename": "Cancel a waiting folder rename",
    "/api/review-bin": "Move a photo to the Review Bin",
    "/api/review-bin/batch": "Move photos to the Review Bin",
    "/api/duplicates/keep-best": "Keep the best copy of each duplicate set",
    "/api/collections/save": "Save a collection",
    "/api/collections/delete": "Delete a collection",
    "/api/review-bin/restore": "Restore from the Review Bin",
    "/api/review-bin/restore-batch": "Restore photos from the Review Bin",
    "/api/review-bin/delete": "Delete from the Review Bin",
    "/api/review-bin/empty": "Empty the Review Bin",
    "/api/subject": "Set a photo's subject",
    "/api/description": "Set a photo's description",
    "/api/rating": "Rate photos",
    "/api/tag/add": "Add a tag",
    "/api/tag/add-batch": "Add tags in bulk",
    "/api/tag/remove": "Remove a tag",
    "/api/tag/restore": "Restore a tag",
    "/api/folder-tag/add": "Add a folder tag",
    "/api/folder-tag/remove": "Remove a folder tag",
    "/api/person/add": "Add a person",
    "/api/person/state": "Change a person's state",
    "/api/person/aliases": "Edit a person's other names",
    "/api/person/groups": "Change a person's groups",
    "/api/person/names": "Rename a person",
    "/api/person/merge": "Merge two people",
    "/api/people/duplicates/dismiss": "Mark two people as not the same person",
    "/api/person/card-photo": "Change a person's photo",
    "/api/people/learn": "Learn from confirmed people",
    "/api/people/review/decision": "People review decision",
    "/api/people/review/batch": "People review, bulk decision",
    "/api/people/review/undo": "Undo a people review decision",
    "/api/people/review/batch-undo": "Undo a bulk people review decision",
    "/api/people/review/defer": "Set a person aside for now",
    "/api/groups/bulk-assign": "Add people to a group",
    "/api/groups/bulk-remove": "Remove people from a group",
    "/api/group/delete": "Delete a group",
    "/api/update/install": "Install update",
    "/api/update/restart-source": "Restart LensLedger",
    "/api/restart": "Restart LensLedger",
}

# Body fields safe to name in the log: they describe the scope of the action,
# never the content of the library. Photo paths and people's names are logged
# by the handlers that genuinely need them, not by every request line.
ACTION_SCOPE_FIELDS = ("mode", "scope", "rescan", "write_mode", "since", "workers", "batch_size")

SEMANTIC_ACTION_NAMES = {
    "new": "Build meaning index",
    "missing": "Fill in missing",
    "all": "Re-scan everything",
}

SEMANTIC_MODE_LABELS = {
    "new": "photos not yet indexed",
    "missing": "every photo with no meaning data, including ones an earlier run could not read",
    "all": "every photo again from scratch, including ones already indexed",
}


FACE_SCAN_MODES = ("new", "all")

FACE_ACTION_NAMES = {
    "new": "Face detection",
    "all": "Re-scan everything for faces",
}

FACE_MODE_LABELS = {
    "new": "photos not yet looked at",
    "all": "every photo again, including ones already scanned; faces already found are kept",
}


LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "::1"}


def is_local_host_header(value: str | None) -> bool:
    """Binding to localhost does not stop a web page on another site from
    reaching the server: a domain that re-resolves to 127.0.0.1 (DNS
    rebinding) makes the browser treat LensLedger as that site's own origin,
    so it could read pages -- including the request token -- and photos.
    The Host header still carries the other site's name, so refuse it."""
    if not value:
        return False
    try:
        hostname = urllib.parse.urlsplit(f"//{value.strip()}").hostname
    except ValueError:
        return False
    return hostname in LOCAL_HOSTNAMES


def is_same_origin_request(origin: str | None, host: str | None, fetch_site: str | None = None) -> bool:
    """A page on another site can make the browser send a POST here, and the
    request token is the only thing standing in its way. Browsers also say
    where a request came from, so a POST naming any other origin is refused
    as well. A request that names no origin (a script, curl) is not a
    browser cross-site request and is left to the token."""
    if fetch_site is not None and fetch_site.strip().lower() not in ("same-origin", "none"):
        return False
    if origin is None:
        return True
    try:
        parts = urllib.parse.urlsplit(origin.strip())
    except ValueError:
        return False
    if parts.scheme != "http" or not parts.netloc or parts.path not in ("", "/"):
        return False
    return parts.hostname in LOCAL_HOSTNAMES and parts.netloc.lower() == (host or "").strip().lower()


MEDIA_CONTENT_SECURITY_POLICY = "default-src 'none'; sandbox"
# Pictures are asked for by number and every library numbers from 1, so a browser
# may keep one but has to ask each time whether it is still what that number means.
INTEGRITY_EVERY_SECONDS = 600
# Database path to (when checked, what SQLite said).
_integrity_answers: dict[str, tuple[float, str]] = {}
PICTURE_CACHE_CONTROL = "private, no-cache"
# How much of a refused request's body is taken in, and for how long, before
# the connection is closed anyway.
REFUSED_BODY_LIMIT = 16 * 1024 * 1024
REFUSED_BODY_SECONDS = 5.0


def resolve_inside(root: Path, relative) -> Path:
    base = os.path.realpath(root)
    full = os.path.realpath(os.path.join(base, os.fspath(relative)))
    if not full.startswith(base.rstrip(os.sep) + os.sep):
        raise ValueError("Path is outside the library")
    return Path(full)


THUMBNAIL_SIZES = (160, 320, 640)
THUMBNAIL_DEFAULT_SIZE = 320
THUMBNAIL_CACHE_LIMIT_BYTES = 1024 * 1024 * 1024
THUMBNAIL_PRUNE_EVERY = 200


def thumbnail_bucket(requested: int) -> int | None:
    """The smallest stored thumbnail size that is at least `requested`, or None
    when the picture is wanted larger than any thumbnail."""
    return next((size for size in THUMBNAIL_SIZES if requested <= size), None)


def picture_etag(source: Path, variant: str) -> str:
    """Names the picture made from `source` as the file is now, so it differs
    for another file and for the same file after a change."""
    stat = source.stat()
    key = f"{source}|{stat.st_mtime_ns}|{stat.st_size}|{variant}"
    return f'"{hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()[:32]}"'


def thumbnail_cache_file(source: Path, bucket: int) -> Path:
    """Where the thumbnail of `source` is kept. The name comes from the photo's
    place, size and modified time, so an edited photo gets a new thumbnail and
    two libraries whose photos share database ids never share one."""
    stat = source.stat()
    key = hashlib.sha256(f"{source}|{stat.st_mtime_ns}|{stat.st_size}|{bucket}".encode("utf-8")).hexdigest()
    return thumbnail_cache_root() / str(bucket) / key[:2] / f"{key}.jpg"


def render_thumbnail(source: Path, bucket: int) -> bytes:
    with Image.open(source) as image:
        if image.format == "JPEG":
            image.draft("RGB", (bucket, bucket))
        image = ImageOps.exif_transpose(image)
        if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
            flat = image.convert("RGBA")
            image = Image.new("RGB", flat.size, (255, 255, 255))
            image.paste(flat, mask=flat.getchannel("A"))
        else:
            image = image.convert("RGB")
        image.thumbnail((bucket, bucket))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=82)
    return buffer.getvalue()


def render_video_thumbnail(source: Path, bucket: int) -> bytes:
    """A JPEG poster frame of a video. Raises when no frame can be read."""
    frame = video_frame(source, bucket)
    if frame is None:
        raise OSError("No frame could be read from this video")
    frame.thumbnail((bucket, bucket))
    buffer = io.BytesIO()
    frame.convert("RGB").save(buffer, format="JPEG", quality=82)
    return buffer.getvalue()


_thumbnail_pruning = threading.Lock()


def _prune_thumbnails_once() -> None:
    if _thumbnail_pruning.acquire(blocking=False):
        try:
            prune_thumbnail_cache()
        finally:
            _thumbnail_pruning.release()


def prune_thumbnail_cache(limit: int = THUMBNAIL_CACHE_LIMIT_BYTES) -> int:
    """Delete the oldest thumbnails until the folder is under 80% of `limit`.
    Returns how many were removed. Anything removed is simply made again."""
    entries = []
    total = 0
    for path in thumbnail_cache_root().rglob("*.jpg"):
        try:
            stat = path.stat()
        except OSError:
            continue
        entries.append((stat.st_mtime, stat.st_size, path))
        total += stat.st_size
    if total <= limit:
        return 0
    removed = 0
    for _modified, size, path in sorted(entries):
        if total <= limit * 0.8:
            break
        try:
            path.unlink()
        except OSError:
            continue
        total -= size
        removed += 1
    return removed


def check_imported_database(path: Path) -> None:
    """Refuse an exported database that is damaged or is not a LensLedger catalog."""
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("the database in this export is damaged and was not imported")
            tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "assets" not in tables:
                raise ValueError("the database in this export is not a LensLedger catalog and was not imported")
            if int(con.execute("PRAGMA user_version").fetchone()[0]) > SCHEMA_VERSION:
                raise ValueError("the database in this export is newer than this version of LensLedger supports")
        finally:
            con.close()
    except sqlite3.DatabaseError:
        raise ValueError("the database in this export could not be read and was not imported") from None


def unused_review_path(con: sqlite3.Connection, wanted: Path) -> Path:
    """A Review Bin name that no file holds and no entry has recorded. An entry
    outlives its restore, and each recorded path may appear only once."""
    candidate, attempt = wanted, 0
    stamp = f"{dt.datetime.now():%Y%m%d-%H%M%S}"
    while candidate.exists() or con.execute(
            "SELECT 1 FROM review_bin WHERE review_path=?", (str(candidate),)).fetchone():
        attempt += 1
        extra = stamp if attempt == 1 else f"{stamp}-{attempt}"
        candidate = wanted.with_name(f"{wanted.stem}-{extra}{wanted.suffix}")
    return candidate


def review_bin_file(recorded_path) -> Path:
    """The file a Review Bin entry names, refused when it is not inside the Review Bin.

    The path comes from the database, which an imported export can fill with
    anything. Deleting or moving what it names without this check would act on a
    file anywhere the user's account can reach.
    """
    root = review_bin_root().resolve()
    path = Path(str(recorded_path)).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise ValueError("this Review Bin entry points outside the Review Bin, so its file was left alone") from None
    return path


def refine_action_label(route: str, body: dict, label: str, current_root) -> str:
    """Name the action the way the button the user pressed names it.

    Re-scanning the current library and switching to a different one share a
    route, but they are not the same thing to read about in a log.
    """
    if route == "/api/library/open":
        try:
            same = Path(str(body.get("path", ""))).resolve() == Path(str(current_root)).resolve()
        except (OSError, ValueError):
            same = False
        return "Scan for photo locations" if same else "Switch library"
    return label


def describe_action_scope(route: str, body: dict) -> str:
    """A short, readable description of what the user asked for."""
    parts: list[str] = []
    if route == "/api/semantic/start":
        mode = str(body.get("mode", "new") or "new")
        parts.append(SEMANTIC_ACTION_NAMES.get(mode, mode))
        parts.append(SEMANTIC_MODE_LABELS.get(mode, mode))
    elif route == "/api/faces/start":
        mode = str(body.get("mode", "new") or "new")
        parts.append(FACE_ACTION_NAMES.get(mode, mode))
        parts.append(FACE_MODE_LABELS.get(mode, mode))
    elif route == "/api/ocr/start":
        parts.append("re-reading photos already read" if body.get("rescan")
                     else "photos not yet read")
        if body.get("since"):
            parts.append(f"from {body['since']} onwards")
    elif route in ("/api/write-tags/check", "/api/write-tags/batch"):
        scope = str(body.get("scope", "all"))
        parts.append({"all": "every photo with tags", "classified": "auto-classified photos only",
                      "people": "photos with confirmed people only"}.get(scope, scope))
        mode = body.get("write_mode")
        parts.append(f"write mode: {mode}" if mode else describe_write_settings(publish_write_settings()))
    elif route == "/api/photo-backups/clear":
        parts.append("everything" if body.get("scope") == "all" else "past the retention limit")
    else:
        for field in ACTION_SCOPE_FIELDS:
            if field in body and body[field] not in ("", None, False):
                parts.append(f"{field}: {body[field]}")
    return ", ".join(str(part) for part in parts)


def backup_retention_settings() -> tuple[int | None, int | None]:
    """How long and how much to keep, as configured. None means no limit."""
    keep_days = get_setting("publish", "backup_keep_days", default=30)
    max_gb = get_setting("publish", "backup_max_gb", default=20)
    try:
        keep_days = int(keep_days)
    except (TypeError, ValueError):
        keep_days = 30
    try:
        max_gb = float(max_gb)
    except (TypeError, ValueError):
        max_gb = 20
    return (
        None if keep_days <= 0 else keep_days,
        None if max_gb <= 0 else int(max_gb * 1024 ** 3),
    )


def unsettled_safety_copies(databases) -> list[str]:
    """The safety copies of writes that never recorded finishing. Each may be
    the only good copy of its photo until the person has chosen what to do."""
    copies: list[str] = []
    for database in databases:
        database = Path(database)
        if not database.is_file():
            continue
        try:
            # Read only: another library's catalog is not to be touched.
            con = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)
            try:
                copies.extend(row[0] for row in con.execute(
                    "SELECT backup_path FROM metadata_publications "
                    "WHERE completed_at IS NULL AND restored_at IS NULL"))
            finally:
                con.close()
        except sqlite3.Error:
            continue
    return copies


def prune_metadata_backups() -> dict[str, object]:
    keep_days, max_bytes = backup_retention_settings()
    if keep_days is None and max_bytes is None:
        return {"removed": 0, "freed_bytes": 0}
    # Safety copies of every library share one folder.
    databases = {Path(SearchHandler.db_path)}
    for library in load_all_known_libraries():
        try:
            databases.add(library_db_path(Path(str(library["path"]))))
        except OSError:
            continue
    return metadata_backups.prune(metadata_backup_root(), keep_days=keep_days, max_bytes=max_bytes,
                                  keep=unsettled_safety_copies(databases))


def interrupted_publications(db_path) -> list[dict]:
    """Writes that began and never recorded finishing -- a crash mid-write."""
    try:
        with connect(db_path) as con:
            columns = {row[1] for row in con.execute("PRAGMA table_info(metadata_publications)")}
            if "completed_at" not in columns:
                return []
            rows = con.execute(
                """SELECT id, relative_path, backup_path, published_at
                   FROM metadata_publications
                   WHERE completed_at IS NULL AND restored_at IS NULL
                   ORDER BY published_at DESC"""
            ).fetchall()
    except Exception:
        return []
    return [{
        "id": int(row["id"]),
        "path": row["relative_path"],
        "backup_path": row["backup_path"],
        "backup_exists": Path(row["backup_path"]).is_file(),
        "published_at": row["published_at"],
    } for row in rows]


def _run_ocr_job(handler_class, database, since, workers, started_at, rescan=False):
    """Run one OCR pass, updating handler_class.ocr_job as it goes."""
    action = Action(
        "Text recognition",
        "re-reading photos already read" if rescan else "photos not yet read",
    )
    try:

        _ocr_started_logged = False
        _reported_failures = 0

        def update_progress(counts):
            nonlocal _ocr_started_logged, _reported_failures
            attempted = int(counts["attempted"])
            total = int(counts["total"])
            errors = int(counts["errors"])
            if not _ocr_started_logged:
                _ocr_started_logged = True
                action.note(f"{total:,} photos to read" if total else "no photos need reading")
            for failure in (counts.get("failures") or [])[_reported_failures:]:
                action.failure(failure["path"], failure["error"])
                _reported_failures += 1
            if attempted > 0:
                suffix = f", {errors:,} could not be read" if errors else ""
                action.progress(f"{attempted:,} of {total:,} photos read{suffix}")
            with handler_class.ocr_lock:
                handler_class.ocr_job = {
                    "state": "running",
                    "message": f"Processed {int(counts['attempted']):,} of {int(counts['total']):,} images…",
                    "started_at": started_at,
                    **counts,
                }

        result = ocr_assets(
            database, since, workers, progress=update_progress,
            should_cancel=handler_class.ocr_cancel.is_set,
            quiet=True, rescan=rescan,
        )
        with handler_class.ocr_lock:
            current = dict(handler_class.ocr_job)
            state = "cancelled" if result == 3 else "complete"
            error_count = int(current.get("errors", 0))
            if result == 3:
                message = "OCR paused safely. Start it again to resume."
            elif error_count:
                message = f"OCR complete with {error_count:,} error{'s' if error_count != 1 else ''} — click the Errors count below for details."
            else:
                message = "OCR pass complete."
            current.update({"state": state, "message": message})
            handler_class.ocr_job = current
        attempted = int(current.get("attempted", 0))
        with_text = int(current.get("with_text", 0))
        summary = f"{attempted:,} photos read, {with_text:,} had text"
        if error_count:
            summary += f", {error_count:,} could not be read"
        if not attempted:
            summary = "nothing needed reading"
        if state == "cancelled":
            action.cancelled(summary)
        else:
            action.finish(summary)
    except Exception as exc:
        action.failed(str(exc))
        with handler_class.ocr_lock:
            handler_class.ocr_job = {"state": "error", "message": str(exc)}


def _configured_semantic_model() -> str:
    """The meaning search model chosen under Settings."""
    model_id = load_settings().get("scan", {}).get("semantic_model", "ViT-B-32/openai")
    return model_id if model_id in SEMANTIC_SUPPORTED_MODELS else "ViT-B-32/openai"


# Held while face crops are read from the photo files.
face_crop_lock = threading.Lock()


def _run_face_crop_pass(database, encoder=None, should_cancel=None):
    """Index the crop around each located face so a person's appearance (a
    beard, a bald head) can be searched. Quietly does nothing unless meaning
    search is installed with its model already downloaded, and never raises:
    it runs after another job has finished its own work."""
    try:
        if not semantic_is_available():
            return
        model_id = _configured_semantic_model()
        if not semantic_model_cache_info().get(model_id, {}).get("downloaded"):
            return
        if not semantic_face_crop_pending(database, model_id):
            return
    except Exception:
        return
    action = Action("Face appearance index", "faces without meaning data")
    try:
        encoder = encoder or semantic_encoder_for(model_id)

        def report(counts):
            if int(counts["indexed"]):
                action.progress(f"{int(counts['indexed']):,} of {int(counts['total']):,} faces indexed")

        with face_crop_lock:
            result = build_semantic_face_index(database, encoder=encoder, progress=report,
                                               should_cancel=should_cancel)
        summary = f"{int(result['indexed']):,} faces indexed"
        if int(result["errors"]):
            summary += f", {int(result['errors']):,} could not be read"
        (action.cancelled if result["cancelled"] else action.finish)(summary)
    except Exception as exc:
        action.failed(str(exc))


def _semantic_batch_size() -> int:
    """The "Meaning search batch" setting, kept within what the model can take."""
    return max(1, min(64, int(get_setting("scan", "semantic_batch_size", default=16))))


def _run_semantic_index_job(handler_class, database, batch_size, started_at, mode="new",
                            tag_new=False):
    """Run one meaning-search indexing pass, updating handler_class.semantic_job as it goes.

    ``tag_new`` tags the photos this pass indexed even when the setting for
    tagging after meaning search is off."""
    model_id = _configured_semantic_model()

    action_name = SEMANTIC_ACTION_NAMES.get(mode, "Meaning search")
    action = Action(action_name, SEMANTIC_MODE_LABELS.get(mode, mode))
    try:
        cache = semantic_model_cache_info()
        model_info = cache.get(model_id, {})
        if not model_info.get("downloaded"):
            model_name = model_id.split("/")[0]
            size_label = next((m["size"] for m in AVAILABLE_MODELS if m["id"] == model_id), "")
            dl_msg = f"Downloading model {model_name} ({size_label})… this may take several minutes"
            action.note(dl_msg)
            with handler_class.semantic_lock:
                handler_class.semantic_job.update({"message": dl_msg})
        else:
            # Loading the model can take a while on a cold start, and used to
            # happen in silence -- which is what a run with nothing to do looked
            # like from the outside.
            action.note(f"loading the {model_id} model…")

        encoder = semantic_encoder_for(model_id)
        action.note("model ready. " + (semantic_device_status().get("summary") or "")
                    + " Looking for photos to index")

        _sem_started_logged = False
        _reported_failures = 0

        def update_progress(counts):
            nonlocal _sem_started_logged, _reported_failures
            indexed = int(counts["indexed"])
            total = int(counts["total"])
            errors = int(counts["errors"])
            if not _sem_started_logged:
                _sem_started_logged = True
                if total:
                    action.note(f"{total:,} photos to index")
                else:
                    action.note("no photos need indexing")
            for failure in (counts.get("failures") or [])[_reported_failures:]:
                action.failure(failure["path"], failure["error"])
                _reported_failures += 1
            if indexed > 0:
                suffix = f", {errors:,} could not be read" if errors else ""
                action.progress(f"{indexed:,} of {total:,} photos indexed{suffix}")
            with handler_class.semantic_lock:
                handler_class.semantic_job = {
                    "state": "running",
                    "message": f"Indexed {int(counts['indexed']):,} of {int(counts['total']):,} images this pass…",
                    "total": int(counts["total"]),
                    "indexed_this_pass": int(counts["indexed"]),
                    "errors": int(counts["errors"]),
                    "failures": list(counts.get("failures") or []),
                    "mode": mode,
                    "started_at": started_at,
                }

        result = build_semantic_index(
            database, encoder=encoder, batch_size=batch_size, progress=update_progress,
            should_cancel=handler_class.semantic_cancel.is_set, mode=mode,
        )
        summary_parts = [f"{int(result['indexed']):,} photos indexed"]
        if int(result["errors"]):
            summary_parts.append(f"{int(result['errors']):,} could not be read")
        if not int(result["total"]):
            summary_parts = ["nothing needed indexing"]
        if result["cancelled"]:
            action.cancelled(", ".join(summary_parts))
        else:
            action.finish(", ".join(summary_parts))

        with handler_class.semantic_lock:
            error_count = int(result["errors"])
            if result["cancelled"]:
                sem_message = "Meaning indexing paused safely."
            elif error_count:
                sem_message = f"Meaning index complete with {error_count:,} error{'s' if error_count != 1 else ''} — some images could not be indexed."
            else:
                sem_message = "Meaning index is ready."
            handler_class.semantic_job = {
                "state": "cancelled" if result["cancelled"] else "complete",
                "message": sem_message,
                "total": int(result["total"]),
                "indexed_this_pass": int(result["indexed"]),
                "errors": int(result["errors"]),
                "failures": list(result.get("failures") or []),
                "mode": mode,
            }
        if not result["cancelled"]:
            _run_face_crop_pass(database, encoder, handler_class.semantic_cancel.is_set)
        if not result["cancelled"] and (
            (tag_new and int(result["indexed"]))
            or get_setting("publish", "auto_classify", default=False)
        ):
            if not handler_class.classify_lock.acquire(blocking=False):
                console_log("Auto-classify: skipped because classification is already running")
            else:
                classify_action = Action("Auto-classify", "runs automatically after meaning search")
                handler_class.classify_job = {"state": "running", "message": "Classifying after meaning search…"}
                try:
                    cls_result = classify_library(database, encoder=encoder)
                    classify_action.finish(
                        f"{cls_result['classified']:,} photos looked at, "
                        f"{cls_result['tags_added']:,} tags added"
                    )
                    handler_class.classify_job = {
                        "state": "complete",
                        "message": f"Classified {cls_result['classified']} photos, added {cls_result['tags_added']} tags",
                    }
                except Exception as cls_exc:
                    classify_action.failed(str(cls_exc))
                    handler_class.classify_job = {"state": "error", "message": str(cls_exc)}
                finally:
                    handler_class.classify_lock.release()
    except Exception as exc:
        action.failed(str(exc))
        with handler_class.semantic_lock:
            handler_class.semantic_job = {"state": "error", "message": str(exc)}


def _run_face_scan_job(handler_class, database, library_root, started_at, mode="new"):
    """Run one face-detection pass, updating handler_class.face_scan_job as it goes."""
    action = Action(FACE_ACTION_NAMES.get(mode, "Face detection"), FACE_MODE_LABELS.get(mode, mode))
    try:

        _face_started_logged = False

        def update_progress(counts):
            nonlocal _face_started_logged
            processed = int(counts["processed"])
            total = int(counts["total"])
            faces = int(counts["faces_found"])
            errors = int(counts["errors"])
            if not _face_started_logged:
                _face_started_logged = True
                action.note((face_device_status().get("summary", "") + " ").lstrip()
                            + (f"{total:,} photos to scan" if total else "no photos need scanning"))
            if processed > 0:
                suffix = f", {errors:,} could not be scanned" if errors else ""
                action.progress(f"{processed:,} of {total:,} photos, {faces:,} faces found{suffix}")
            with handler_class.face_scan_lock:
                handler_class.face_scan_job = {
                    "state": "running",
                    "message": f"Scanned {int(counts['processed']):,} of {int(counts['total']):,} photos, "
                               f"{int(counts['faces_found']):,} faces found…",
                    "started_at": started_at,
                    **counts,
                }

        result = scan_for_faces(
            database, library_root, progress=update_progress,
            should_cancel=handler_class.face_scan_cancel.is_set, rescan=(mode == "all"),
        )
        with handler_class.face_scan_lock:
            current = dict(handler_class.face_scan_job)
            state = "cancelled" if result["cancelled"] else "complete"
            face_error_count = int(result.get("errors", 0))
            if result["cancelled"]:
                face_message = "Face detection paused safely. Start it again to resume."
            elif face_error_count:
                face_message = (
                    f"Face detection complete with {face_error_count:,} error{'s' if face_error_count != 1 else ''}: "
                    f"{result['faces_found']:,} faces found — click the Errors count below for details."
                )
            else:
                face_message = (
                    f"Face detection complete: {result['faces_found']:,} faces found. "
                    f"Go to People to name a few faces — LensLedger will find the rest across your whole library."
                )
            current.update({"state": state, "message": face_message})
            handler_class.face_scan_job = current
        faces = int(result.get("faces_found", 0))
        processed = int(result.get("processed", 0))
        summary = f"{processed:,} photos scanned, {faces:,} faces found"
        if face_error_count:
            summary += f", {face_error_count:,} could not be scanned"
        if not processed:
            summary = "nothing needed scanning"
        if result["cancelled"]:
            action.cancelled(summary)
        else:
            action.finish(summary)
            _run_face_crop_pass(database, should_cancel=handler_class.face_scan_cancel.is_set)
    except Exception as exc:
        action.failed(str(exc))
        with handler_class.face_scan_lock:
            handler_class.face_scan_job = {"state": "error", "message": str(exc)}


def _run_classify_job(handler_class, database, retag=False, should_cancel=None):
    """Tag photos with what they show, updating handler_class.classify_job as it goes.

    The caller holds handler_class.classify_lock."""
    action = Action("Classify photos", "every photo with meaning data, replacing earlier automatic tags"
                                       if retag else "photos with meaning data but no tags yet")
    try:
        started_reported = False

        def on_progress(c):
            nonlocal started_reported
            if not started_reported:
                started_reported = True
                action.note(f"{int(c['total']):,} photos to look at" if c["total"]
                            else "no photos need classifying")
            action.progress(
                f"{int(c['classified']):,} of {int(c['total']):,} photos, "
                f"{int(c['tags_added']):,} tags added"
            )
            handler_class.classify_job = {
                "state": "running",
                "message": f"Classified {c['classified']}/{c['total']} photos ({c['tags_added']} tags)",
            }

        result = classify_library(
            database, progress=on_progress, should_cancel=should_cancel, retag=retag,
        )
        summary = (f"{result['classified']:,} photos looked at, "
                   f"{result['tags_added']:,} tags added")
        if not result["total"]:
            summary = "nothing needed classifying"
        if result["cancelled"]:
            action.cancelled(summary)
            handler_class.classify_job = {"state": "cancelled", "message": "Classification was cancelled"}
        else:
            action.finish(summary)
            handler_class.classify_job = {
                "state": "complete",
                "message": f"Classified {result['classified']} photos, added {result['tags_added']} tags",
            }
    except Exception as exc:
        action.failed(str(exc))
        handler_class.classify_job = {"state": "error", "message": str(exc)}


class _ScanAllStopped(Exception):
    """Raised internally to unwind _run_scan_all_job after a cancel request."""


_SCAN_ALL_LABELS = {
    "location": "Scanning photo locations",
    "ocr": "Running local text recognition (OCR)",
    "semantic": "Building the meaning-search index",
    "classify": "Tagging photos with what they show",
    "face": "Scanning for faces",
}


def _run_scan_all_job(handler_class, root, database, scan_all_started_at):
    """Run location -> OCR -> meaning search -> photo tagging -> face detection back to back.

    Meaning search and face detection are only run if the user already
    installed their optional local models; installing is a separate,
    explicit, consenting action (large downloads) that this orchestrator
    never triggers on its own.
    """

    def set_step(step):
        action.note(f"step: {_SCAN_ALL_LABELS[step].lower()}")
        with handler_class.scan_all_lock:
            handler_class.scan_all_job = {
                "state": "running", "step": step,
                "message": _SCAN_ALL_LABELS[step] + "…",
                "started_at": scan_all_started_at,
            }

    def check_step(job_dict, failure_message):
        if job_dict.get("state") == "error":
            raise ValueError(job_dict.get("message") or failure_message)
        if handler_class.scan_all_cancel.is_set() or job_dict.get("state") == "cancelled":
            raise _ScanAllStopped()

    action = Action("Run all scans", "photo locations, then text recognition, "
                                    "then meaning search, photo tagging and face detection if set up")
    ran: list[str] = []
    skipped: list[str] = []
    tagging_problem = ""
    try:
        set_step("location")
        with handler_class.library_lock:
            handler_class.library_job = {
                "state": "scanning", "message": "Discovering photos and videos…",
                "target_root": str(root), "scanned": 0, "changed": 0,
                "unchanged": 0, "removed": 0, "errors": 0, "placeholders": 0,
                "started_at": utc_now(),
            }
            handler_class.library_cancel.clear()
        _run_library_scan_job(handler_class, root, database, handler_class.library_job["started_at"])
        check_step(handler_class.library_job, "the location scan failed")
        ran.append("photo locations")

        if ocr_is_available():
            set_step("ocr")
            with handler_class.ocr_lock:
                handler_class.ocr_job = {
                    "state": "running", "message": "Preparing local text recognition…",
                    "total": 0, "attempted": 0, "with_text": 0, "errors": 0, "started_at": utc_now(),
                }
                handler_class.ocr_cancel.clear()
            _run_ocr_job(handler_class, database, None, 4, handler_class.ocr_job["started_at"])
            check_step(handler_class.ocr_job, "OCR failed")
            ran.append("OCR")

        if semantic_is_available():
            set_step("semantic")
            with handler_class.semantic_lock:
                handler_class.semantic_job = {
                    "state": "running", "message": "Loading the optional local meaning model…",
                    "total": 0, "indexed_this_pass": 0, "errors": 0, "started_at": utc_now(),
                }
                handler_class.semantic_cancel.clear()
            _run_semantic_index_job(handler_class, database, _semantic_batch_size(),
                                    handler_class.semantic_job["started_at"])
            check_step(handler_class.semantic_job, "meaning indexing failed")
            ran.append("meaning search")

            set_step("classify")
            if handler_class.classify_lock.acquire(blocking=False):
                try:
                    handler_class.classify_cancel.clear()
                    handler_class.classify_job = {"state": "running", "message": "Tagging photos…"}
                    _run_classify_job(handler_class, database, False,
                                      lambda: handler_class.scan_all_cancel.is_set()
                                      or handler_class.classify_cancel.is_set())
                finally:
                    handler_class.classify_lock.release()
                if handler_class.scan_all_cancel.is_set():
                    raise _ScanAllStopped()
                if handler_class.classify_job.get("state") == "error":
                    tagging_problem = str(handler_class.classify_job.get("message") or "")
                else:
                    ran.append("photo tagging")
            else:
                console_log("Run all scans: photo tagging skipped because classification is already running")
        else:
            skipped.append("meaning search")

        if face_is_available():
            set_step("face")
            with handler_class.face_scan_lock:
                handler_class.face_scan_job = {
                    "state": "running", "message": "Preparing local face detection…",
                    "total": 0, "processed": 0, "faces_found": 0, "errors": 0, "started_at": utc_now(),
                }
                handler_class.face_scan_cancel.clear()
            _run_face_scan_job(handler_class, database, root, handler_class.face_scan_job["started_at"])
            check_step(handler_class.face_scan_job, "face detection failed")
            ran.append("face detection")
        else:
            skipped.append("face detection")

        total_errors = (
            int(handler_class.library_job.get("errors", 0))
            + int(handler_class.ocr_job.get("errors", 0))
            + int(handler_class.semantic_job.get("errors", 0))
            + int(handler_class.face_scan_job.get("errors", 0))
        )
        message = "Ran: " + ", ".join(ran) + "."
        if total_errors:
            message += f" {total_errors:,} error{'s' if total_errors != 1 else ''} — check each section below for details."
        if tagging_problem:
            message += f" Photo tagging failed: {tagging_problem}"
        if skipped:
            message += " Skipped (not set up yet): " + ", ".join(skipped) + " — set up below."
        summary = "ran " + ", ".join(ran) if ran else "nothing ran"
        if tagging_problem:
            summary += f"; photo tagging failed: {tagging_problem}"
        if total_errors:
            summary += f", {total_errors:,} problem{'s' if total_errors != 1 else ''}"
        if skipped:
            summary += "; skipped (not set up): " + ", ".join(skipped)
        action.finish(summary)
        try:
            pending = pending_scan_counts(database, _configured_semantic_model())
            parts = []
            if pending["ocr"]:
                parts.append(f"{pending['ocr']:,} need OCR")
            if pending["semantic"]:
                parts.append(f"{pending['semantic']:,} need meaning search")
            if pending["face"]:
                parts.append(f"{pending['face']:,} need face detection")
            if parts:
                console_log("Scan status: " + ", ".join(parts))
            else:
                console_log("Scan status: no photos waiting to be scanned")
        except Exception:
            pass
        with handler_class.scan_all_lock:
            handler_class.scan_all_job = {
                "state": "complete", "step": None, "message": message,
            }
    except _ScanAllStopped:
        action.cancelled("stopped after the current step" + (f"; ran {', '.join(ran)}" if ran else ""))
        with handler_class.scan_all_lock:
            handler_class.scan_all_job = {
                "state": "cancelled", "step": None,
                "message": "Stopped after the current step. Run it again to continue.",
            }
    except Exception as exc:
        action.failed(str(exc))
        with handler_class.scan_all_lock:
            handler_class.scan_all_job = {"state": "error", "step": None, "message": str(exc)}


def _run_automatic_scan(handler_class):
    """The scan behind folder watching and Auto-import: every step "Run all
    scans" has, each one only when something is waiting for it.

    Returns False when it did nothing because another scan was running, so a
    requested scan can be tried again.
    """
    def _any_scan_running():
        with handler_class.library_lock:
            if (handler_class.library_job.get("state") == "scanning"
                    or handler_class.automatic_scan_active.is_set()):
                return True
        for lock_attr, job_attr in (
            ("scan_all_lock", "scan_all_job"),
            ("semantic_lock", "semantic_job"),
            ("ocr_lock", "ocr_job"),
            ("face_scan_lock", "face_scan_job"),
        ):
            with getattr(handler_class, lock_attr):
                if getattr(handler_class, job_attr).get("state") == "running":
                    return True
        return False

    if _any_scan_running():
        console_log("Automatic check: skipped this time — a scan is already running")
        return False
    if not handler_class.library_is_chosen():
        # The startup root is only a guess until a library is picked;
        # scanning it would index and OCR the whole Pictures or home
        # folder unasked, then greet the user with "Welcome back".
        console_log("Automatic check: skipped — no photo library has been chosen yet")
        return

    root = handler_class.library_root
    db = handler_class.db_path
    ran = []
    watcher_action = Action("Automatic check", "scheduled folder watch")
    try:
        # Step 1: library/location scan
        with handler_class.library_lock:
            handler_class.automatic_scan_active.set()
            handler_class.library_job = {
                "state": "scanning", "message": "Discovering photos and videos…",
                "target_root": str(root), "scanned": 0, "changed": 0,
                "unchanged": 0, "removed": 0, "errors": 0, "placeholders": 0,
                "started_at": utc_now(),
            }
            handler_class.library_cancel.clear()
        _run_library_scan_job(handler_class, root, db, handler_class.library_job["started_at"])
        lib_state = handler_class.library_job.get("state")
        if lib_state not in ("complete",):
            watcher_action.cancelled(
                f"stopped at the photo location scan ({lib_state or 'no result'})"
            )
            return
        ran.append("photo locations")

        pending = pending_scan_counts(db, _configured_semantic_model())

        # Step 2: OCR
        if pending["ocr"] > 0:
            with handler_class.ocr_lock:
                handler_class.ocr_job = {
                    "state": "running", "message": "Preparing local text recognition…",
                    "total": 0, "attempted": 0, "with_text": 0, "errors": 0,
                    "started_at": utc_now(),
                }
                handler_class.ocr_cancel.clear()
            _run_ocr_job(handler_class, db, None, 4, handler_class.ocr_job["started_at"])
            if handler_class.ocr_job.get("state") == "complete":
                ran.append("OCR")
            else:
                watcher_action.cancelled(
                    "stopped at text recognition"
                    + (f"; ran {', '.join(ran)}" if ran else "")
                )
                return

        # Step 3: semantic indexing (only if installed)
        if semantic_is_available() and pending["semantic"] > 0:
            with handler_class.semantic_lock:
                handler_class.semantic_job = {
                    "state": "running", "message": "Loading the optional local meaning model…",
                    "total": 0, "indexed_this_pass": 0, "errors": 0,
                    "started_at": utc_now(),
                }
                handler_class.semantic_cancel.clear()
            tagging_before = handler_class.classify_job
            _run_semantic_index_job(handler_class, db, _semantic_batch_size(),
                                    handler_class.semantic_job["started_at"], tag_new=True)
            if handler_class.semantic_job.get("state") == "complete":
                ran.append("meaning search")
                tagging = handler_class.classify_job
                if tagging is not tagging_before and tagging.get("state") == "complete":
                    ran.append("photo tagging")
            else:
                watcher_action.cancelled(
                    "stopped at meaning search"
                    + (f"; ran {', '.join(ran)}" if ran else "")
                )
                return

        # Step 4: face detection (only if installed)
        if face_is_available() and pending["face"] > 0:
            with handler_class.face_scan_lock:
                handler_class.face_scan_job = {
                    "state": "running", "message": "Preparing local face detection…",
                    "total": 0, "processed": 0, "faces_found": 0, "errors": 0,
                    "started_at": utc_now(),
                }
                handler_class.face_scan_cancel.clear()
            _run_face_scan_job(handler_class, db, root, handler_class.face_scan_job["started_at"])
            if handler_class.face_scan_job.get("state") == "complete":
                ran.append("face detection")

        watcher_action.finish("ran " + ", ".join(ran) if ran else "nothing needed doing")
    except Exception as exc:
        watcher_action.failed(str(exc))
    finally:
        handler_class.automatic_scan_active.clear()


class _LibraryAttr:
    """Read library_root/db_path from one atomically-swapped pair.

    A request reads both as a pair (opening the catalog, then checking a
    path against the library root it came from). Storing them separately let
    a library switch update one and then the other, so a concurrent request
    could briefly observe a new root paired with the old database, or vice
    versa. Reading through this descriptor from a single `current_library`
    tuple means every reader sees either the fully-old pair or the fully-new
    one, whether accessed as `self.library_root` or `SearchHandler.db_path`.
    """

    def __init__(self, index: int):
        self.index = index

    def __get__(self, obj, objtype=None) -> Path:
        owner = objtype if obj is None else type(obj)
        return owner.current_library[self.index]


RESTART_EXIT_CODE = 75
RESTART_MARKER_ENV = "LENSLEDGER_RESTART_MARKER"


def launcher_restart_marker() -> Path | None:
    """Set by Start LensLedger.cmd when it will relaunch this server in its own
    window after exit code 75. The path is a file the launcher waits on."""
    value = os.environ.get(RESTART_MARKER_ENV, "").strip()
    return Path(value) if value else None

# Requests that rewrite, replace or move photo files, or take back a change the
# automatic writer may be carrying out. Each waits for the photo being written
# and holds the writer off until it has been answered.
PHOTO_FILE_ROUTES = frozenset({
    "/api/write-tags", "/api/publish", "/api/publish/restore", "/api/publish/interrupted",
    "/api/publish/repair", "/api/review-bin", "/api/review-bin/batch", "/api/review-bin/restore",
    "/api/review-bin/restore-batch", "/api/duplicates/keep-best", "/api/library/relocate",
    "/api/people/review/undo", "/api/people/review/batch-undo",
})


def _explorer_window_titled(user32, folder_name: str):
    import ctypes
    from ctypes import wintypes
    found = []
    wanted = folder_name.casefold()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, name, 64)
        if name.value == "CabinetWClass" and user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title, 512)
            text = title.value.casefold()
            if text == wanted or text.startswith(wanted + " - "):
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(visit, 0)
    return found[0] if found else None


def _open_explorer_in_front(arguments: list[str], folder: Path) -> None:
    # The server is a background process, so Windows' foreground lock opens
    # the Explorer window behind the browser the click came from, and it looks
    # as if nothing happened. Find the window and raise it while attached to
    # the browser's input queue, which is what lets the raise go through.
    subprocess.Popen(["explorer", *arguments])

    def raise_window():
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
            hwnd = None
            for _ in range(30):
                time.sleep(0.1)
                hwnd = _explorer_window_titled(user32, folder.name or str(folder))
                if hwnd:
                    break
            if not hwnd:
                return
            foreground_thread = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
            this_thread = ctypes.windll.kernel32.GetCurrentThreadId()
            attached = bool(foreground_thread and foreground_thread != this_thread
                            and user32.AttachThreadInput(this_thread, foreground_thread, True))
            try:
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
            finally:
                if attached:
                    user32.AttachThreadInput(this_thread, foreground_thread, False)
        except Exception:
            pass

    threading.Thread(target=raise_window, name="raise-explorer", daemon=True).start()


def _undo_file_moves(moves: list[tuple[Path, Path]]) -> None:
    """Put photos back where they were after the database change that went with the move failed.

    Without this the database rolls back to "the photo is in the library" while
    the file sits in the Review Bin, and the catalog points at nothing.
    """
    for source, destination in reversed(moves):
        try:
            source.parent.mkdir(parents=True, exist_ok=True)
            file_moves.safe_move(destination, source)
        except OSError as exc:
            console_log(f"Review Bin: could not put a photo back after an error — {destination} — {exc}")


class SearchHandler(BaseHTTPRequestHandler):
    current_library: tuple[Path, Path]
    library_root = _LibraryAttr(0)
    db_path = _LibraryAttr(1)
    csrf_token: str
    library_lock = threading.Lock()
    library_job: dict[str, object] = {"state": "idle", "message": ""}
    library_cancel = threading.Event()
    ocr_lock = threading.Lock()
    ocr_job: dict[str, object] = {"state": "idle", "message": ""}
    ocr_cancel = threading.Event()
    semantic_lock = threading.Lock()
    semantic_job: dict[str, object] = {"state": "idle", "message": ""}
    semantic_cancel = threading.Event()
    semantic_install_lock = threading.Lock()
    semantic_install_job: dict[str, object] = {"state": "idle", "message": ""}
    model_download_lock = threading.Lock()
    model_download_job: dict[str, object] = {"state": "idle", "message": ""}
    face_scan_lock = threading.Lock()
    face_scan_job: dict[str, object] = {"state": "idle", "message": ""}
    face_scan_cancel = threading.Event()
    face_install_lock = threading.Lock()
    face_install_job: dict[str, object] = {"state": "idle", "message": ""}
    write_tags_lock = threading.Lock()
    write_tags_job: dict[str, object] = {"state": "idle", "message": ""}
    write_tags_cancel = threading.Event()
    # The photos the last check found to need writing, held until the run is
    # confirmed or declined.
    write_tags_plan: dict[str, object] | None = None
    keyword_cleanup_lock = threading.Lock()
    keyword_cleanup_job: dict[str, object] = {"state": "idle", "message": ""}
    keyword_cleanup_cancel = threading.Event()
    # The keywords the last check listed for removal, photo by photo.
    keyword_cleanup_plan: dict[str, object] | None = None
    scan_all_lock = threading.Lock()
    scan_all_job: dict[str, object] = {"state": "idle", "message": ""}
    scan_all_cancel = threading.Event()
    # Held while anything rewrites, replaces or moves a photo file, so only one
    # thing does at a time. Never wait for it with a catalog write open.
    photo_file_lock = threading.RLock()
    tag_writer: tag_queue.TagWriter | None = None
    # Set when the automatic writer has written since safety copies were last pruned.
    auto_write_unpruned = False
    classify_lock = threading.Lock()
    classify_job: dict[str, object] = {"state": "idle", "message": ""}
    classify_cancel = threading.Event()
    people_merge_lock = threading.Lock()
    update_lock = threading.Lock()
    update_job: dict[str, object] = {"state": "idle", "message": "Checking has not started."}
    # Opening the viewer asks for the status, and the status starts a check once
    # the last answer is older than this. A failed check waits a shorter time
    # rather than none, so a blocked network is retried gently instead of on
    # every page load.
    update_check_interval = dt.timedelta(hours=1)
    update_error_retry = dt.timedelta(minutes=30)
    dev_override: str = ""
    folder_watcher: FolderWatcher | None = None
    root_given_at_launch: bool = False
    # Set at startup. Off for tests and test servers, which must leave the registry alone.
    owns_browser_link: bool = False

    @classmethod
    def library_is_chosen(cls) -> bool:
        # An existing database means this library was built before, by this
        # version or one that predates the record of chosen libraries.
        return cls.root_given_at_launch or has_chosen_library() or Path(cls.db_path).exists()
    ingest_pipeline: IngestPipeline | None = None
    automatic_scan_active = threading.Event()
    waiting_renames = imported_folders.WaitingRenames(
        lambda path, description: SearchHandler.try_folder_rename(path, description)[1],
    )

    def db(self):
        return connect(self.db_path)

    def send_bytes(self, data: bytes, content_type: str, status: int = 200, cache: str = "no-store", media: bool = False,
                   etag: str = ""):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        if etag:
            self.send_header("ETag", etag)
        if media:
            self.send_media_headers()
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        # No inline <script> or <style> anywhere in the app -- page data crosses
        # into JS through a data-ll="..." attribute instead -- so this omits
        # 'unsafe-inline' entirely rather than weakening it for convenience.
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' https://*.tile.openstreetmap.org; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
            "frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def send_media_headers(self):
        """The headers every file or picture sent straight from disk carries.
        A library file opened on its own address must not run anything, so
        it is sandboxed and never sniffed into another type."""
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", MEDIA_CONTENT_SECURITY_POLICY)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")

    def send_if_held(self, etag: str) -> bool:
        """Answer "not modified" when the browser already has this picture."""
        held = {value.strip() for value in self.headers.get("If-None-Match", "").split(",")}
        if etag not in held:
            return False
        self.send_response(304)
        self.send_header("Cache-Control", PICTURE_CACHE_CONTROL)
        self.send_header("ETag", etag)
        self.send_media_headers()
        self.end_headers()
        return True

    def send_html(self, body: str, status: int = 200):
        self.send_bytes(body.encode("utf-8"), "text/html; charset=utf-8", status)

    def send_json(self, value, status: int = 200):
        self.send_bytes(json.dumps(value).encode("utf-8"), "application/json; charset=utf-8", status)

    def do_GET(self):
        try:
            return self._route_get()
        except ConnectionError:
            return None
        except Exception as exc:
            self.log_action_failure(exc)
            status = 400 if isinstance(exc, (ValueError, KeyError)) else 500
            try:
                return self.send_json({"error": str(exc)}, status)
            except OSError:
                return None

    def _route_get(self):
        if not is_local_host_header(self.headers.get("Host")):
            return self.send_error(403)
        url = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(url.query)
        if url.path.startswith("/web/"):
            return self.serve_web_asset(url.path.removeprefix("/web/"))
        if url.path == "/logo.png":
            return self.serve_logo()
        if url.path == "/favicon.png":
            return self.serve_favicon()
        if url.path == "/world-map.svg":
            return self.serve_world_map()
        if url.path == "/media":
            return self.serve_media(params)
        if url.path == "/thumb":
            return self.serve_thumb(params)
        if url.path == "/media-face":
            return self.serve_face_media(params)
        if url.path == "/api/asset":
            return self.asset_detail(params)
        if url.path == "/api/trash":
            return self.trash_history()
        if url.path == "/api/library/status":
            return self.library_status()
        if url.path == "/api/library/errors":
            return self.library_errors()
        if url.path == "/api/library/options":
            return self.library_options()
        if url.path == "/api/library/reconnect-options":
            return self.reconnect_options()
        if url.path == "/api/collections":
            return self.collections_api()
        if url.path == "/api/library/items":
            return self.library_items_api(params)
        if url.path == "/api/map/points":
            return self.map_points()
        if url.path == "/api/map/photos":
            return self.map_photos(params)
        if url.path == "/api/diagnostics":
            return self.diagnostics()
        if url.path == "/api/log/recent":
            return self.recent_log()
        if url.path == "/api/database/backups":
            return self.database_backups()
        if url.path == "/api/ocr/status":
            return self.ocr_status()
        if url.path == "/api/ocr/errors":
            return self.ocr_errors()
        if url.path == "/api/semantic/status":
            return self.semantic_job_status()
        if url.path == "/api/semantic/models":
            return self.send_json({"models": semantic_model_cache_info()})
        if url.path == "/api/semantic/errors":
            return self.semantic_errors()
        if url.path == "/api/faces/status":
            return self.face_scan_job_status()
        if url.path == "/api/faces/errors":
            return self.face_scan_errors()
        if url.path == "/api/scan-all/status":
            return self.scan_all_status()
        if url.path == "/api/version":
            return self.version_info()
        if url.path == "/api/update/status":
            return self.update_status()
        if url.path == "/api/person/photos":
            return self.person_photo_thumbnails(params)
        if url.path == "/api/groups":
            return self.list_groups()
        if url.path == "/api/people/all-with-groups":
            return self.all_people_with_groups()
        if url.path == "/api/people/duplicates":
            return self.possible_duplicate_people()
        if url.path == "/api/people/review/queue":
            return self.people_review_queue(params)
        if url.path == "/api/faces/unidentified":
            return self.unidentified_faces(params)
        if url.path == "/api/faces/set-aside":
            return self.set_aside_faces(params)
        if url.path == "/people":
            return self.faces_review_page()
        if url.path == "/people/set-aside":
            return self.set_aside_page()
        if url.path == "/people/review":
            return self.people_review_page(params)
        if url.path == "/people/groups":
            return self.group_manager_page()
        if url.path == "/faces-review":
            self.send_response(301)
            self.send_header("Location", "/people")
            self.end_headers()
            return
        if url.path == "/people-review":
            person = params.get("person", [""])[0]
            qs = f"?person={int(person)}" if person.isdecimal() else ""
            self.send_response(301)
            self.send_header("Location", f"/people/review{qs}")
            self.end_headers()
            return
        if url.path == "/publish":
            return self.publish_page()
        if url.path == "/api/publish/pending":
            return self.publish_pending()
        if url.path == "/api/write-queue/status":
            return self.write_queue_status(params)
        if url.path == "/api/photo-backups/status":
            return self.photo_backups_status()
        if url.path == "/api/write-tags/status":
            return self.write_tags_status()
        if url.path == "/api/garbled-keywords/status":
            return self.garbled_keywords_status(params)
        if url.path == "/api/log/live":
            after = params.get("after", ["0"])[0]
            return self.send_json({"ok": True, **recent_log_lines(int(after) if after.lstrip("-").isdecimal() else 0)})
        if url.path == "/api/classify/status":
            return self.send_json(SearchHandler.classify_job)
        if url.path == "/map":
            return self.map_page()
        if url.path == "/scan-photos":
            return self.scan_photos_page()
        if url.path == "/auto-import":
            return self.auto_import_page()
        if url.path == "/auto-ingest":
            self.send_response(301)
            self.send_header("Location", "/auto-import")
            self.end_headers()
            return
        if url.path == "/settings":
            return self.settings_page()
        if url.path == "/dev-tools":
            return self.dev_tools_page()
        if url.path == "/api/dev/status":
            return self.send_json({"override": type(self).dev_override})
        if url.path == "/manual":
            return self.manual_page()
        if url.path == "/api/settings":
            return self.get_settings()
        if url.path == "/api/settings/export-status":
            return self.export_status()
        if url.path == "/api/watcher/status":
            return self.watcher_status()
        if url.path == "/api/ingest/status":
            return self.ingest_status()
        if url.path == "/api/ingest/log":
            return self.ingest_log()
        if url.path == "/api/ingest/folders":
            return self.ingest_folders()
        if url.path != "/":
            return self.send_error(404)
        return self.viewer_page(params)

    def discard_request_body(self):
        """Take in, unparsed, the body of a POST that was refused without it.

        Closing the connection while a body is unread, or still on its way,
        makes Windows reset it, and the client loses the reply it was sent.
        Call this after replying. Size and time are both capped."""
        deadline = time.monotonic() + REFUSED_BODY_SECONDS
        try:
            remaining = min(int(self.headers.get("Content-Length", "0")), REFUSED_BODY_LIMIT)
            while remaining > 0:
                self.connection.settimeout(max(deadline - time.monotonic(), 0.001))
                chunk = self.rfile.read1(min(remaining, 65536))
                if not chunk or time.monotonic() >= deadline:
                    return
                remaining -= len(chunk)
        except (ValueError, OSError):
            return

    def do_POST(self):
        self.body_was_read = False
        try:
            return self._route_post()
        finally:
            if not self.body_was_read:
                self.discard_request_body()

    def _route_post(self):
        if not is_local_host_header(self.headers.get("Host")):
            return self.send_error(403)
        if not is_same_origin_request(self.headers.get("Origin"), self.headers.get("Host"), self.headers.get("Sec-Fetch-Site")):
            return self.send_json({"error": "request came from another site"}, 403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 100_000:
                raise ValueError("invalid request size")
            raw = self.rfile.read(length)
            self.body_was_read = True
            body = json.loads(raw.decode("utf-8"))
            if not secrets.compare_digest(str(body.get("csrf", "")), self.csrf_token):
                return self.send_json({"error": "invalid request token"}, 403)
            route = urllib.parse.urlparse(self.path).path
            self.log_action_request(route, body)
            with (SearchHandler.photo_file_lock if route in PHOTO_FILE_ROUTES
                  else contextlib.nullcontext()):
                return self._answer_post(route, body)
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            self.log_action_failure(exc)
            return self.send_json({"error": str(exc)}, 400)
        except sqlite3.OperationalError as exc:
            self.log_action_failure(exc)
            if "locked" in str(exc).casefold() or "busy" in str(exc).casefold():
                return self.send_json({
                    "error": "This change did not go through -- a scan or another change is using the "
                             "catalog right now. It's not stuck, just slower than usual because of that; "
                             "try again in a few seconds.",
                    "busy": True,
                }, 409)
            return self.send_json({"error": str(exc)}, 500)
        except Exception as exc:
            self.log_action_failure(exc)
            return self.send_json({"error": str(exc)}, 500)

    def _answer_post(self, route: str, body: dict):
        if route == "/api/subject":
            return self.update_subject(body)
        if route == "/api/description":
            return self.update_description(body)
        if route == "/api/rating":
            return self.set_rating(body)
        if route == "/api/tag/add":
            return self.add_tag(body)
        if route == "/api/folder-tag/add":
            return self.add_folder_tag(body)
        if route == "/api/folder-tag/remove":
            return self.remove_folder_tag(body)
        if route == "/api/tag/remove":
            return self.remove_tag(body)
        if route == "/api/tag/restore":
            return self.restore_tag(body)
        if route == "/api/person/add":
            return self.add_person(body)
        if route == "/api/faces/name":
            return self.name_face(body)
        if route == "/api/faces/ignore":
            return self.ignore_face(body)
        if route == "/api/faces/unknown":
            return self.mark_face_unknown(body)
        if route == "/api/faces/find-more":
            return self.find_more_faces(body)
        if route == "/api/faces/name-batch":
            return self.name_face_batch(body)
        if route == "/api/faces/confirm-remaining":
            return self.confirm_remaining_faces(body)
        if route == "/api/faces/restore":
            return self.restore_set_aside_faces(body)
        if route == "/api/faces/skip":
            return self.skip_faces(body)
        if route == "/api/faces/unskip":
            return self.unskip_all_faces(body)
        if route == "/api/person/state":
            return self.set_person_state(body)
        if route == "/api/person/aliases":
            return self.set_person_aliases(body)
        if route == "/api/person/groups":
            return self.set_person_groups(body)
        if route == "/api/group/delete":
            return self.delete_group(body)
        if route == "/api/groups/bulk-assign":
            return self.bulk_assign_group(body)
        if route == "/api/groups/bulk-remove":
            return self.bulk_remove_group(body)
        if route == "/api/person/names":
            return self.set_person_names(body)
        if route == "/api/person/card-photo":
            return self.set_person_card_photo(body)
        if route == "/api/person/merge":
            return self.merge_people(body)
        if route == "/api/people/duplicates/dismiss":
            return self.dismiss_duplicate_people(body)
        if route == "/api/people/review/decision":
            return self.people_review_decision(body)
        if route == "/api/people/review/batch":
            return self.people_review_batch_decision(body)
        if route == "/api/people/review/undo":
            return self.undo_people_review(body)
        if route == "/api/people/review/batch-undo":
            return self.undo_people_review_batch(body)
        if route == "/api/people/learn":
            return self.learn_people(body)
        if route == "/api/people/review/defer":
            return self.defer_people_review(body)
        if route == "/api/tag/add-batch":
            return self.add_tag_batch(body)
        if route == "/api/review-bin":
            return self.move_to_review_bin(body)
        if route == "/api/review-bin/batch":
            return self.move_to_review_bin_batch(body)
        if route == "/api/review-bin/restore":
            return self.restore_from_review_bin(body)
        if route == "/api/review-bin/restore-batch":
            return self.restore_review_bin_batch(body)
        if route == "/api/review-bin/delete":
            return self.delete_from_review_bin(body)
        if route == "/api/review-bin/empty":
            return self.empty_review_bin()
        if route == "/api/publish/preview":
            return self.preview_publish(body)
        if route == "/api/publish":
            return self.publish_metadata(body)
        if route == "/api/publish/restore":
            return self.restore_published_metadata(body)
        if route == "/api/publish/interrupted":
            return self.settle_interrupted_writes(body)
        if route == "/api/publish/repair":
            return self.repair_image(body)
        if route == "/api/write-queue/retry":
            return self.retry_write(body)
        if route == "/api/library/browse":
            return self.browse_library(body)
        if route == "/api/library/add":
            return self.add_library(body)
        if route == "/api/library/relocate":
            return self.relocate_library(body)
        if route == "/api/library/open":
            return self.open_library(body)
        if route == "/api/library/cancel":
            return self.cancel_library_scan(body)
        if route == "/api/ocr/start":
            return self.start_ocr(body)
        if route == "/api/ocr/cancel":
            return self.cancel_ocr(body)
        if route == "/api/database/backup":
            return self.backup_database(body)
        if route == "/api/database/restore":
            return self.restore_database_backup(body)
        if route == "/api/semantic/start":
            return self.start_semantic_index(body)
        if route == "/api/semantic/cancel":
            return self.cancel_semantic_index(body)
        if route == "/api/semantic/gpu-setup":
            return self.semantic_gpu_setup(body)
        if route == "/api/semantic/install":
            return self.install_semantic_requirements(body)
        if route == "/api/semantic/delete-model":
            return self.delete_semantic_model(body)
        if route == "/api/semantic/download-model":
            return self.download_semantic_model(body)
        if route == "/api/faces/start":
            return self.start_face_scan(body)
        if route == "/api/faces/cancel":
            return self.cancel_face_scan(body)
        if route == "/api/faces/install":
            return self.install_face_requirements(body)
        if route == "/api/scan-all/start":
            return self.start_scan_all(body)
        if route == "/api/scan-all/cancel":
            return self.cancel_scan_all(body)
        if route == "/api/update/check":
            return self.check_update(body)
        if route == "/api/update/install":
            return self.install_update(body)
        if route == "/api/update/restart-source":
            return self.restart_source(body)
        if route == "/api/restart":
            return self.restart_server(body)
        if route == "/api/reveal-file":
            return self.reveal_file(body)
        if route == "/api/reveal-path":
            return self.reveal_path(body)
        if route == "/api/dev/set":
            return self.set_dev_override(body)
        if route == "/api/classify/start":
            return self.start_classify(body)
        if route == "/api/classify/cancel":
            return self.cancel_classify(body)
        if route == "/api/write-tags":
            return self.write_tags_to_photo(body)
        if route == "/api/photo-backups/clear":
            return self.clear_photo_backups(body)
        if route == "/api/write-tags/cancel":
            return self.cancel_write_tags(body)
        if route == "/api/write-tags/check":
            return self.write_tags_check(body)
        if route == "/api/write-tags/batch":
            return self.write_tags_batch(body)
        if route == "/api/garbled-keywords/check":
            return self.garbled_keywords_check(body)
        if route == "/api/garbled-keywords/remove":
            return self.garbled_keywords_remove(body)
        if route == "/api/garbled-keywords/cancel":
            return self.garbled_keywords_cancel(body)
        if route == "/api/settings/save":
            return self.save_settings_api(body)
        if route == "/api/settings/remove-library":
            return self.remove_library(body)
        if route == "/api/collections/save":
            return self.save_collection_api(body)
        if route == "/api/collections/delete":
            return self.delete_collection_api(body)
        if route == "/api/duplicates/keep-best/preview":
            return self.keep_best_preview(body)
        if route == "/api/duplicates/keep-best":
            return self.keep_best_apply(body)
        if route == "/api/ingest/save":
            return self.save_ingest_config(body)
        if route == "/api/ingest/run":
            return self.ingest_run_now(body)
        if route == "/api/ingest/rename-folder":
            return self.ingest_rename_folder(body)
        if route == "/api/ingest/cancel-rename":
            return self.ingest_cancel_rename(body)
        if route == "/api/settings/export":
            return self.export_database(body)
        if route == "/api/settings/import":
            return self.import_database(body)
        return self.send_json({"error": "not found"}, 404)

    def get_active_asset(self, con: sqlite3.Connection, asset_id: int):
        row = con.execute(
            "SELECT * FROM assets WHERE id=? AND in_review_bin=0", (asset_id,)
        ).fetchone()
        if not row:
            raise ValueError("photo is no longer available")
        return row

    def onboarding_page(self):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Set up {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/onboarding.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token})}><main class="shell"><header class="brand"><img src="/logo.png?v={APP_VERSION}" alt=""><div><h1>{APP_NAME}</h1><p>{APP_TAGLINE}</p></div><span class="version">v{APP_VERSION}</span><button type="button" class="theme-toggle" aria-label="Toggle theme"></button></header><section class="card">
<div class="intro"><h2>Let’s find your photo library</h2><p>Choose a folder that contains photos or videos. LensLedger builds a private, searchable inventory of it without moving, renaming, uploading, or changing your files. Names, tags and ratings you add later are saved into your photos; Settings can turn that off.</p><p class="data-location" id="dataLocationNote">Your photos stay exactly where they are. The searchable index is stored in a hidden <code>.LensLedger</code> folder inside your photo library by default, so the index travels with your photos.</p></div>
<div class="steps"><div class="step"><strong>1 · Discover</strong><span>Record file locations, types, dates, and locally available metadata.</span></div><div class="step"><strong>2 · Review</strong><span>See exactly what was found, including cloud files that are not downloaded.</span></div><div class="step"><strong>3 · Enrich</strong><span>Add subjects, people, OCR, and approved metadata at your pace.</span></div></div>
<section class="chooser"><h3>Choose your first library</h3><p>You can add and switch between more libraries later. Start with the folder that best represents one photo collection.</p><div class="suggestions" id="suggestions"></div><div class="path-row"><input id="libraryPath" aria-label="Photo library folder" placeholder="C:\\Users\\you\\Pictures"><button type="button" class="secondary" id="browse">Browse…</button></div><div class="db-location-row"><label for="dbLocation">Store the database in:</label><select id="dbLocation"><option value="library">Inside the photo library folder (default)</option><option value="appdata">Application data folder</option></select><span class="hint">The database is stored in a hidden <code>.LensLedger</code> folder inside your photo library, so the index travels with your photos.</span></div><div class="actions"><span class="privacy">🔒 The index stays on this computer. Cloud placeholders are counted without forcing a download.</span><span class="spacer"></span><button type="button" id="start">Build my library</button></div></section>
<section class="progress-panel" id="progressPanel" aria-live="polite"><div class="progress-head"><div><h3 id="progressTitle">Building your library</h3><p id="progressMessage">Preparing scan…</p></div><span class="spacer"></span><button type="button" class="danger" id="cancel">Pause scan</button></div><div class="bar"><span></span></div><div class="metrics"><div class="metric"><strong id="scanned">0</strong><span>discovered</span></div><div class="metric"><strong id="changed">0</strong><span>indexed</span></div><div class="metric"><strong id="unchanged">0</strong><span>unchanged</span></div><div class="metric"><strong id="placeholders">0</strong><span>cloud-only</span></div><div class="metric"><strong id="errors">0</strong><span>errors</span></div></div><div class="complete-grid" id="completeGrid"></div><div class="next-step" id="nextStep"><p>LensLedger can read visible text in your photos (signs, screenshots, receipts) so it is searchable. With folder watching on, which it is unless you turn it off, this starts by itself in the background; the button starts it now. You can pause it from the "Scan your photos" page.</p><button type="button" class="secondary" id="startOcr">Scan for text now</button></div><div class="completion-actions"><button type="button" id="enterLibrary">Open my library</button></div></section>
</section></main><script src="{asset_url('js/onboarding.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def reconnection_page(self):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Welcome back — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/reconnect.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token})}><main class="shell"><header class="brand"><img src="/logo.png?v={APP_VERSION}" alt=""><div><h1>{APP_NAME}</h1><p>{APP_TAGLINE}</p></div><span class="version">v{APP_VERSION}</span><button type="button" class="theme-toggle" aria-label="Toggle theme"></button></header><section class="card">
<div class="reconnect-intro"><h2>Welcome back</h2><p>Your library couldn't be found at its previous location. This usually means the drive was disconnected or the folder was moved — <strong>your data is safe</strong>.</p><p>Pick a library below to reconnect, or browse to a new location.</p></div>
<div class="library-list" id="libraryList"></div>
<div class="reconnect-actions"><div class="path-row"><input id="libraryPath" aria-label="Photo library folder" placeholder="Browse to a different folder…"><button type="button" class="secondary" id="browse">Browse…</button></div><div class="actions"><button type="button" class="secondary" id="startFresh">Set up a new library instead</button><span class="spacer"></span><button type="button" id="reconnect" disabled>Reconnect</button></div></div>
<section class="progress-panel" id="progressPanel" aria-live="polite"><div class="progress-head"><div><h3 id="progressTitle">Reconnecting</h3><p id="progressMessage">Opening library…</p></div><span class="spacer"></span><button type="button" class="danger" id="cancel">Pause scan</button></div><div class="bar"><span></span></div><div class="metrics"><div class="metric"><strong id="scanned">0</strong><span>discovered</span></div><div class="metric"><strong id="changed">0</strong><span>indexed</span></div><div class="metric"><strong id="unchanged">0</strong><span>unchanged</span></div><div class="metric"><strong id="placeholders">0</strong><span>cloud-only</span></div><div class="metric"><strong id="errors">0</strong><span>errors</span></div></div><div class="completion-actions"><button type="button" id="enterLibrary">Open my library</button></div></section>
</section></main><script src="{asset_url('js/reconnect.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def library_picker_page(self):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Choose a library — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/reconnect.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token, "mode": "picker", "currentRoot": str(self.library_root)})}><main class="shell"><header class="brand"><img src="/logo.png?v={APP_VERSION}" alt=""><div><h1>{APP_NAME}</h1><p>{APP_TAGLINE}</p></div><span class="version">v{APP_VERSION}</span><button type="button" class="theme-toggle" aria-label="Toggle theme"></button></header><section class="card">
<div class="reconnect-intro"><h2>Choose a library</h2><p>Select which photo library to open. You can change this any time from Settings.</p></div>
<div class="library-list" id="libraryList"></div>
<div class="reconnect-actions"><div class="picker-prefs"><label class="toggle-row"><input type="checkbox" id="alwaysAsk" checked> Ask which library to open at startup</label></div><div class="actions"><span class="spacer"></span><button type="button" id="openSelected">Open library</button></div></div>
</section></main><script src="{asset_url('js/reconnect.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def reconnect_options(self):
        known = load_all_known_libraries()
        for lib in known:
            root = Path(lib["path"])
            db = library_db_path(root)
            lib["has_database"] = db.is_file()
        self.send_json({"libraries": known})

    def map_points(self):
        with self.db() as con:
            located = int(con.execute(
                """SELECT COUNT(*) FROM assets WHERE in_review_bin=0
                   AND gps_latitude IS NOT NULL AND gps_longitude IS NOT NULL"""
            ).fetchone()[0])
            pending = int(con.execute(
                "SELECT COUNT(*) FROM assets WHERE in_review_bin=0 AND location_scanned=0"
            ).fetchone()[0])
            rows = con.execute(
                """SELECT MIN(id) AS asset_id, AVG(gps_latitude) AS latitude,
                          AVG(gps_longitude) AS longitude, COUNT(*) AS photo_count,
                          MIN(capture_date) AS first_date, MAX(capture_date) AS last_date,
                          MIN(filename) AS filename,
                          ROUND(gps_latitude, 3) AS cell_latitude,
                          ROUND(gps_longitude, 3) AS cell_longitude
                   FROM assets
                   WHERE in_review_bin=0 AND gps_latitude IS NOT NULL
                         AND gps_longitude IS NOT NULL
                   GROUP BY ROUND(gps_latitude, 3), ROUND(gps_longitude, 3)
                   ORDER BY photo_count DESC, first_date DESC
                   LIMIT 50000"""
            ).fetchall()
        self.send_json({
            "located": located,
            "pending": pending,
            "clusters": [dict(row) for row in rows],
        })

    def map_photos(self, params):
        """Every photo at the places behind one map marker, oldest first."""
        spots = parse_spots(params.get("spot", [""])[0])
        if not spots:
            return self.send_json({"error": "invalid map location"}, 400)
        at_spots, values = spot_clause(spots)
        with self.db() as con:
            rows = con.execute(
                f"""SELECT a.id AS asset_id, a.filename, a.media_type, a.capture_date,
                           a.gps_latitude AS latitude, a.gps_longitude AS longitude
                    FROM assets a
                    WHERE a.in_review_bin=0 AND {at_spots}
                    ORDER BY a.capture_date IS NULL, a.capture_date, a.relative_path""",
                values,
            ).fetchall()
        self.send_json({"photos": [dict(row) for row in rows]})

    def map_page(self):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Photo map — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/leaflet.css')}"><link rel="stylesheet" href="{asset_url('css/map.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token})}><header><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div><h1>Photo map</h1><p>Embedded locations from the current library · read-only and kept local</p></div><span class="spacer"></span><button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="count" id="count">Loading locations…</span><span class="version">v{APP_VERSION}</span></header>
{nav_menu("map", str(self.library_root))}
<main class="map-shell" id="viewport"><div id="markerLayer"></div><div id="streetMap" hidden></div><div class="controls"><button type="button" id="zoomIn" aria-label="Zoom in">+</button><button type="button" id="zoomOut" aria-label="Zoom out">−</button><button type="button" id="reset" aria-label="Reset map">⌂</button></div><div class="legend"><strong>Photo locations</strong>Drag to rotate and scroll to zoom. Nearby coordinates are grouped; select a marker to browse every photo from that place.<small class="map-credit">Coastlines © <a href="https://commons.wikimedia.org/wiki/User:Tubs" target="_blank" rel="noopener">TUBS</a>, Wikimedia Commons (CC BY-SA 3.0)</small></div><aside class="details" id="details"><img id="preview" alt="Representative photo from this location"><div class="details-body"><h2 id="placeTitle"></h2><p id="placeDates"></p><p id="placeCoords"></p><div class="details-actions"><a class="button" id="openPhoto">Open photo</a><a class="button secondary" id="viewAllHere">View all photos here</a><a class="button secondary" id="openStreetMap" target="_blank" rel="noopener">Open in OpenStreetMap ↗</a><button type="button" id="closeDetails">Close</button></div></div></aside><div class="lightbox" id="lightbox"><button type="button" class="lightbox-close" id="lightboxClose" aria-label="Close">×</button><button type="button" class="lightbox-prev" id="lightboxPrev" aria-label="Previous photo">‹</button><button type="button" class="lightbox-next" id="lightboxNext" aria-label="Next photo">›</button><div class="lightbox-body"><img id="lightboxImg" alt="Photo preview"><video id="lightboxVideo" controls hidden></video><div class="lightbox-note" id="lightboxNote" hidden></div><div class="lightbox-info"><h2 id="lightboxTitle"></h2><p id="lightboxDate"></p><p id="lightboxCoords"></p><div class="lightbox-counter" id="lightboxCounter"></div><div class="lightbox-actions" id="lightboxActions"><a class="button secondary" id="lightboxOpen">Open in viewer</a><a class="button secondary" id="lightboxAll">View all photos here</a><a class="button secondary" id="lightboxOsm" target="_blank" rel="noopener">OpenStreetMap ↗</a></div></div></div></div><section class="empty" id="empty"><div><h2>No mapped photos yet</h2><p id="emptyText">Run an incremental library scan to collect embedded GPS coordinates. LensLedger reads them locally and never writes location data back to your files.</p><a class="button" href="/scan-photos">Scan your photos</a></div></section></main>
<script src="{asset_url('js/three-min.js')}"></script>
<script src="{asset_url('js/leaflet.js')}"></script>
<script src="{asset_url('js/map.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def scan_photos_page(self):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Scan your photos — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/scan-photos.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token, "currentLibrary": str(self.library_root), "version": APP_VERSION})}><header><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div><h1>Scan your photos</h1><p>Everything that makes your library searchable, and your backups</p></div><span class="spacer"></span><button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="version">v{APP_VERSION}</span></header>
{nav_menu("scan-photos", str(self.library_root))}
<main>
<section class="card"><h2>Overview</h2><div class="health-summary" id="healthSummary"></div><p class="cloud-scope" id="cloudScope"></p><details class="scan-details"><summary>Database &amp; folder details</summary><div class="health-paths" id="healthPaths"></div><p class="data-location">Scanning leaves your photos exactly as they are. The searchable index is kept in a hidden <code>.LensLedger</code> folder inside the library, unless the application data folder was chosen for it. Backups, safety copies and logs live at <code>{html.escape(str(data_root()))}</code>.</p></details></section>
<section class="card job-card"><div class="section-title"><h2>Run all scans</h2><button type="button" class="info-button" data-help="scanAllHelp" aria-label="About Run all scans">i</button></div><div class="help-popover" id="scanAllHelp">Runs the scans below back to back — photo locations, then OCR, then meaning search and face detection if you've already set them up — so you do not have to start each one by hand.</div><div class="job-status"><span class="spinner" id="scanAllSpinner"></span><p id="scanAllMessage">Checking status…</p><span class="elapsed" id="scanAllElapsed"></span></div><div class="progress-bar" id="scanAllBarWrap" hidden><span id="scanAllBar"></span></div><div class="job-actions"><span class="spacer"></span><button type="button" class="secondary" id="pauseScanAll">Stop after this step</button><button type="button" id="startScanAll">Run all scans</button></div></section>
<section class="card job-card"><div class="section-title"><h2>Photo locations (GPS)</h2><button type="button" class="info-button" data-help="locationHelp" aria-label="About Photo locations">i</button></div><div class="help-popover" id="locationHelp">Finds GPS coordinates embedded in your photos so they appear on the Photo Map. This runs a full incremental scan of your library — it also picks up any new or changed files — and is safe to run any time.</div><div class="job-status"><span class="spinner" id="locationSpinner"></span><p id="locationMessage">Checking status…</p><span class="elapsed" id="locationElapsed"></span></div><div class="progress-bar" id="locationBarWrap" hidden><span id="locationBar"></span></div><div class="health-summary ocr-summary" id="locationMetrics"></div><div class="job-actions"><span class="spacer"></span><button type="button" class="secondary" id="pauseLocation">Pause</button><button type="button" id="startLocation">Scan for photo locations</button></div></section>
<section class="card job-card"><div class="section-title"><h2>Local text recognition (OCR)</h2><button type="button" class="info-button" data-help="ocrHelp" aria-label="About OCR">i</button></div><div class="help-popover" id="ocrHelp">Reads visible text in photos — signs, screenshots, receipts — so it becomes searchable.</div><div class="job-status"><span class="spinner" id="ocrSpinner"></span><p id="ocrMessage">Loading OCR status…</p><span class="elapsed" id="ocrElapsed"></span></div><div class="progress-bar" id="ocrBarWrap" hidden><span id="ocrBar"></span></div><div class="health-summary ocr-summary" id="ocrMetrics"></div><div class="job-actions" id="ocrActions"><label>Skip photos before <input type="date" id="ocrSince" title="Only process photos taken on or after this date — leave empty to scan everything"></label><label class="rescan-toggle"><input type="checkbox" id="ocrRescan"> Read photos again that have already been read</label><span class="spacer"></span><button type="button" class="secondary" id="pauseOcr">Pause</button><button type="button" id="startOcr">Start / resume OCR</button></div></section>
<section class="card job-card"><div class="section-title"><h2>Meaning search (optional)</h2><button type="button" class="info-button" data-help="semanticHelp" aria-label="About Meaning search">i</button></div><div class="help-popover" id="semanticHelp">Search photos by what they show, not just their tags — try "a birthday cake" or "someone holding a dog." Runs entirely on this computer; nothing is ever uploaded. It is optional because the model software is a large download (roughly 1-2 GB) most people do not need.</div><div class="job-status"><span class="spinner" id="semanticSpinner"></span><p id="semanticMessage">Checking status…</p><span class="elapsed" id="semanticElapsed"></span></div><div class="progress-bar" id="semanticBarWrap" hidden><span id="semanticBar"></span></div><div class="health-summary ocr-summary" id="semanticMetrics"></div><div class="job-actions" id="semanticInstallActions"><span class="spacer"></span><a href="/settings#meaning-search" class="setup-link" id="installSemantic">Set up meaning search in Settings</a></div><div class="job-actions" id="semanticBuildActions"><button type="button" class="secondary" id="fillSemantic" title="Index every photo that has no meaning data yet, including ones an earlier run could not read">Fill in missing</button><button type="button" class="secondary" id="rescanSemantic" title="Read every photo again from scratch, including ones already indexed">Re-scan everything</button><span class="spacer"></span><button type="button" class="secondary" id="pauseSemantic">Pause</button><button type="button" class="secondary" id="useGpu" hidden title="Switch meaning search to the NVIDIA build of PyTorch so it runs on your graphics card">Use my graphics card</button><button type="button" id="startSemantic">Build / resume meaning index</button></div></section>
<section class="card job-card"><div class="section-title"><h2>Face detection (optional)</h2><button type="button" class="info-button" data-help="faceHelp" aria-label="About Face detection">i</button></div><div class="help-popover" id="faceHelp">Find faces in photos LensLedger has not looked at yet, so more of your library becomes eligible for People suggestions. Runs entirely on this computer using a local model; nothing is ever uploaded. Scanning tens of thousands of photos can take a while, so it runs in the background and can be paused any time. It is optional and a separate download (roughly 500 MB) because the face-detection model's license does not allow LensLedger to bundle or redistribute it.</div><div class="job-status"><span class="spinner" id="faceScanSpinner"></span><p id="faceScanMessage">Checking status…</p><span class="elapsed" id="faceScanElapsed"></span></div><div class="progress-bar" id="faceScanBarWrap" hidden><span id="faceScanBar"></span></div><div class="health-summary ocr-summary" id="faceScanMetrics"></div><div class="job-actions" id="faceInstallActions"><span class="spacer"></span><a href="/settings#face-detection" class="setup-link" id="installFaceScan">Set up face detection in Settings</a></div><div class="job-actions" id="faceScanActions"><button type="button" class="secondary" id="rescanFaces" title="Scan every photo again, including ones already scanned. Faces already found, and the names given to them, are kept">Re-scan everything</button><span class="spacer"></span><button type="button" class="secondary" id="pauseFaceScan">Pause</button><button type="button" class="secondary" id="useGpuFaces" hidden title="Switch face detection to the graphics-card runtime so it runs on your NVIDIA graphics card">Use my graphics card</button><button type="button" id="startFaceScan">Scan for faces</button></div></section>
<section class="card"><h2>Backups</h2><div class="backup-row"><button type="button" class="secondary" id="backupDatabase">Create verified database backup</button><span id="backupStatus"></span></div><h3 class="backup-subhead">Photo safety copies</h3><p class="backup-note">Before LensLedger writes tags into a photo it takes a complete copy of the original. Automatic writing removes the copy once the photo passes its check, unless <em>Keep safety copies after writing tags</em> is on in Settings; copies that are kept let a write be undone. How long they are kept is set under "Metadata publishing" in <a href="/settings#metadata-publishing">Settings</a>.</p><div class="health-summary ocr-summary" id="photoBackupMetrics"></div><div class="interrupted-writes" id="interruptedWrites" hidden></div><div class="backup-row"><button type="button" class="secondary" id="prunePhotoBackups">Clear copies past the limit</button><button type="button" class="secondary" id="clearPhotoBackups">Clear all safety copies</button><span id="photoBackupStatus"></span></div></section>
</main>
<div class="modal-backdrop" id="scanModalBackdrop"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="scanModalTitle"><div class="modal-head"><h2 id="scanModalTitle"></h2><button type="button" class="modal-close" id="scanModalClose">Close</button></div><div id="scanModalBody"></div></section></div>
<script src="{asset_url('js/scan-photos.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def settings_page(self):
        settings = load_settings()
        startup_cfg = settings.get("startup", {})
        config = load_library_config()
        libraries = []
        for value in config.get("libraries", []):
            root = Path(str(value))
            if root.is_dir():
                libraries.append({"label": root.name or str(root), "path": str(root.resolve())})
        scan = settings.get("scan", {})
        watch = settings.get("watch", {})
        ingest = settings.get("ingest", {})
        publish = settings.get("publish", {})
        write_settings = publish_write_settings()
        sidecar_choices = "".join(
            f'<label class="sidecar-type"><input type="checkbox" data-sidecar-type="{key}"'
            f'{" checked" if write_settings["sidecar_types"][key] else ""}> {label}'
            + ("" if any(ext in PUBLISHABLE_EXTENSIONS for ext in extensions)
               else ' <span class="sidecar-type-note">(cannot embed)</span>')
            + "</label>"
            for key, label, extensions in SIDECAR_FILE_TYPES
        )
        browser_link_row = "" if not browser_link.supported() else (
            '<div class="toggle-row toggle-row-spaced"><label class="toggle-switch"><input type="checkbox" id="browserLink"'
            f'{" checked" if startup_cfg.get("browser_link", True) is not False else ""}>'
            '<span class="slider"></span></label><label for="browserLink">Start LensLedger from a browser bookmark</label></div>\n'
            f'<span class="hint hint-under-toggle">Drag this link to the bookmarks toolbar: <a href="{browser_link.LINK}">{APP_NAME}</a>. '
            'The bookmark starts LensLedger, or opens its page if it is already running. '
            'The browser asks for permission the first time.</span>\n'
        )
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Settings — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/settings.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token, "settings": settings, "libraries": libraries, "currentRoot": str(self.library_root), "models": AVAILABLE_MODELS})}><header><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div><h1>Settings</h1><p>Configure LensLedger's behavior, libraries, and preferences</p></div><span class="spacer"></span><button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="version">v{APP_VERSION}</span></header>
{nav_menu("settings", str(self.library_root))}
<main class="settings-layout"><nav class="settings-toc"><h3>Settings</h3><ul><li><a href="#libraries">Photo libraries</a></li><li><a href="#scan-prefs">Scan preferences</a></li><li><a href="#meaning-search">Meaning search</a></li><li><a href="#face-detection">Face detection</a></li><li><a href="#folder-watching">Folder watching</a></li><li><a href="#metadata-publishing">Metadata publishing</a></li><li><a href="#auto-import">Auto-import photos</a></li><li><a href="#database">Database</a></li></ul></nav><div class="settings-content">
<section class="card" id="libraries"><h2>Photo libraries</h2><p>Manage your photo collections. Switch between libraries or add new ones.</p><div class="library-list" id="libraryList"></div><div class="library-actions"><button type="button" class="secondary" id="addLibrary">Add library…</button></div>
<div class="toggle-row toggle-row-spaced"><label class="toggle-switch"><input type="checkbox" id="showLibraryPicker" {"checked" if startup_cfg.get("show_library_picker") else ""}><span class="slider"></span></label><label for="showLibraryPicker">Ask which library to open at startup</label></div>
<div class="toggle-row toggle-row-spaced"><label class="toggle-switch"><input type="checkbox" id="terminalTab" {"checked" if startup_cfg.get("terminal_tab", True) is not False else ""}><span class="slider"></span></label><label for="terminalTab">Open the launcher in a Windows Terminal tab</label></div>
{browser_link_row}<div class="toggle-row toggle-row-spaced"><label class="toggle-switch"><input type="checkbox" id="updatePackages" {"checked" if startup_cfg.get("update_packages", True) is not False else ""}><span class="slider"></span></label><label for="updatePackages">Keep pip and LensLedger&rsquo;s Python packages up to date (checked about once a week at startup)</label></div></section>
<section class="card" id="scan-prefs"><h2>Scan preferences</h2>
<div class="field"><label for="semanticBatchSize">Meaning search batch</label><input type="number" id="semanticBatchSize" min="1" max="128" value="{int(scan.get('semantic_batch_size', 16))}"><span class="hint">Images per CLIP encoding batch. Default: 16</span></div></section>
<section class="card" id="meaning-search"><h2>Meaning search model</h2><div id="semanticSetupArea"><p id="semanticSetupMsg">Checking meaning search status…</p><div class="progress-bar" id="semanticInstallBarWrap" hidden><span id="semanticInstallBar"></span></div><div class="semantic-install-actions" id="semanticInstallActions"><button type="button" id="installSemantic">Set up meaning search</button></div></div><p class="model-intro" id="modelIntro" hidden>Choose the CLIP model for meaning search. Better models produce higher quality results but are larger and slower. Changing the model will re-index your photos on the next meaning search run. The selected model is downloaded automatically when you first run meaning search. You can delete unused models to reclaim disk space.</p><div class="model-list" id="modelList"></div></section>
<section class="card" id="face-detection"><h2>Face detection model</h2><div id="faceSetupArea"><p id="faceSetupMsg">Checking face detection status…</p><div class="progress-bar" id="faceInstallBarWrap" hidden><span id="faceInstallBar"></span></div><div class="semantic-install-actions" id="faceInstallActions"><button type="button" id="installFaceBtn">Set up face detection</button></div></div><div id="faceModelInfo" hidden><p class="model-intro">Face detection uses the InsightFace buffalo_l model for local face recognition. The model runs entirely on this computer; nothing is ever uploaded.</p><div class="model-list" id="faceModelList"></div></div></section>
<section class="card" id="folder-watching"><h2>Folder watching</h2><p>Automatically detect new and changed photos without manually running a scan.</p>
<div class="toggle-row"><label class="toggle-switch"><input type="checkbox" id="watchEnabled" {"checked" if watch.get("enabled") else ""}><span class="slider"></span></label><label for="watchEnabled">Enable automatic folder watching</label></div>
<div class="field"><label for="watchInterval">Check interval (minutes)</label><input type="number" id="watchInterval" min="5" max="1440" value="{int(watch.get('interval_minutes', 5))}"><span class="hint">How often to check for new files when watching is enabled. Default: 5</span></div></section>
<section class="card" id="metadata-publishing"><h2>Metadata publishing</h2><p>Control how LensLedger writes tags, people, and descriptions back to your photos: into the photo file itself, into a separate .xmp sidecar file next to it, or both, chosen per file type.</p>
<div class="toggle-row"><label class="toggle-switch"><input type="checkbox" id="autoWrite" {"checked" if publish.get("auto_write", True) else ""}><span class="slider"></span></label><label for="autoWrite">Write changes to photos automatically</label></div>
<span class="hint hint-under-toggle">On: naming people, adding or removing tags, subjects and star ratings are written into each photo a few seconds after the change. A photo that cannot be written is listed on the Publish photos page. Off: nothing is written until you click Write outstanding tags, which also covers changes made while this was off.</span>
<div class="toggle-row"><label class="toggle-switch"><input type="checkbox" id="embedTags" {"checked" if write_settings["embed"] else ""}><span class="slider"></span></label><label for="embedTags">Embed tags in photo files</label></div>
<span class="hint hint-under-toggle">Writes into JPEG, HEIC, PNG, WebP and TIFF files themselves, making a safety copy of each photo first.</span>
<div class="field sidecar-types"><span class="field-label">Sidecar (.xmp) files for</span><div class="sidecar-type-list">{sidecar_choices}</div><span class="hint">A sidecar is a separate file next to the photo. Not every app reads one: Lightroom Classic, for example, reads sidecars for raw photos but generally reads only the tags inside a JPEG. On by default only for file types that cannot carry embedded tags. When a type is off, LensLedger&rsquo;s own sidecar for a photo is moved to the safety copies the next time tags are embedded in it; sidecars written by other programs are never touched.</span></div>
<div class="toggle-row"><label class="toggle-switch"><input type="checkbox" id="autoClassify" {"checked" if publish.get("auto_classify") else ""}><span class="slider"></span></label><label for="autoClassify">Auto-classify photos after meaning search</label></div>
<span class="hint hint-under-toggle">Automatically tag photos with categories (landscape, portrait, food, etc.) using meaning search results.</span>
<div class="toggle-row"><label class="toggle-switch"><input type="checkbox" id="keepWriteCopies" {"checked" if publish.get("keep_write_copies") else ""}><span class="slider"></span></label><label for="keepWriteCopies">Keep safety copies after writing tags</label></div>
<span class="hint hint-under-toggle">Off: automatic writing and Write outstanding tags remove each photo&rsquo;s safety copy once the photo passes its check, so copies do not build up. On: the copies are kept, within the limits below, and each write can be undone. Preview &amp; publish keeps its copy either way.</span><div class="field"><label for="backupKeepDays">Keep photo safety copies for (days)</label><input type="number" id="backupKeepDays" min="0" max="3650" value="{int(publish.get('backup_keep_days', 30))}"><span class="hint">A kept safety copy is a full copy of the photo, so the change can be undone. Once a copy is cleared that write can no longer be undone. 0 keeps them forever. Default: 30</span></div><div class="field"><label for="backupMaxGb">Total size limit for safety copies (GB)</label><input type="number" id="backupMaxGb" min="0" max="10000" step="1" value="{int(publish.get('backup_max_gb', 20))}"><span class="hint">When the copies exceed this, the oldest are cleared first, and those writes can no longer be undone. 0 means no limit. See current usage on the <a href="/scan-photos">Scan your photos</a> page. Default: 20</span></div></section>
<section class="card" id="auto-import"><h2>Auto-import photos</h2><p>Automatically import new photos from a source folder and sort them into your library. <a href="/auto-import">Configure source, destination, and sorting rules →</a></p>
<div class="toggle-row"><label class="toggle-switch"><input type="checkbox" id="ingestEnabled" {"checked" if ingest.get("enabled") else ""}><span class="slider"></span></label><label for="ingestEnabled">Enable automatic photo import</label></div>
<div class="field"><label for="ingestInterval">Check interval (minutes)</label><input type="number" id="ingestInterval" min="5" max="1440" value="{int(ingest.get('interval_minutes', 10))}"><span class="hint">How often to check for new photos when import is enabled. Default: 10</span></div></section>
<section class="card" id="database"><h2>Database</h2><p>Export creates a portable copy of your tags, people, and scan results — useful for backups or moving to a new machine. Import restores from a previous export. Your photos are not included; only the LensLedger index is transferred.</p>
<div class="library-actions"><button type="button" class="secondary" id="exportDatabase">Export database</button><button type="button" class="secondary" id="importDatabase">Import database</button><span class="export-status" id="exportStatus"></span></div>
<h3>Backups</h3><p>LensLedger copies the database once a day, before a new version first opens it, and before a scan removes many photos, an import or a restore. <strong>Restore</strong> puts tags, people and scan results back to how they were in that copy. Photo files are not changed.</p><div class="library-list" id="backupList"></div>
<p class="data-location">Database: <code>{html.escape(str(library_db_path(Path(self.library_root))))}</code></p>
<p class="data-location">Application data: <code>{html.escape(str(data_root()))}</code></p>
<p class="data-location">Log file: <code>{html.escape(str(data_root() / "Logs" / "LensLedger.log"))}</code></p></section>
<div class="actions-bar"><span class="hint">Changes are saved as you make them.</span><button type="button" id="saveSettings">Save settings</button></div>
</div></main>
<div class="toast" id="toast"></div>
<script src="{asset_url('js/settings.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def dev_tools_page(self):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dev Tools — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/dev-tools.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token})}><header><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div><h1>Dev Tools</h1><p>Testing and development aids</p></div><span class="spacer"></span><button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="version">v{APP_VERSION}</span></header>
{nav_menu("dev-tools", str(self.library_root))}
<main>
<section class="card" id="devLocked"><h2>Dev Tools</h2><p>Enter the developer password to access testing and development aids.</p>
<div class="pw-row"><input type="password" id="devPwInput" placeholder="Password" autocomplete="off"><button type="button" id="devPwSubmit">Unlock</button></div>
</section>
<div id="devUnlocked" hidden>
<section class="card"><h2>Screen overrides</h2><p>Force the home page to show a specific screen without changing your real library state. The override stays active until you reset it or restart the server.</p>
<div class="override-grid" id="overrideGrid">
<button type="button" class="override-btn" data-mode="onboarding"><span class="override-icon">🆕</span><span class="override-label">First-run setup</span><span class="override-desc">Show the onboarding screen as if no library has been configured yet.</span></button>
<button type="button" class="override-btn" data-mode="reconnection"><span class="override-icon">🔌</span><span class="override-label">Reconnection</span><span class="override-desc">Show the reconnection screen as if the library drive was disconnected.</span></button>
<button type="button" class="override-btn" data-mode="picker"><span class="override-icon">📚</span><span class="override-label">Library picker</span><span class="override-desc">Show the multi-library startup picker screen.</span></button>
</div>
<div class="override-status" id="overrideStatus"></div>
<div class="override-actions"><button type="button" class="secondary" id="resetOverride">Reset to normal</button><a href="/" class="secondary visit-home" id="visitHome">Visit home page →</a></div>
</section>
<section class="card lock-section"><button type="button" class="secondary" id="lockDevTools">Lock dev tools</button></section>
</div></main>
<div class="toast" id="toast"></div>
<script src="{asset_url('js/dev-tools.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def set_dev_override(self, body):
        mode = str(body.get("mode", ""))
        if mode not in ("", "onboarding", "reconnection", "picker"):
            return self.send_json({"error": "unknown mode"}, 400)
        type(self).dev_override = mode
        self.send_json({"override": mode})

    def manual_page(self):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>User Manual — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/manual.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body><header><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div><h1>User Manual</h1><p>Complete guide to using LensLedger</p></div><span class="spacer"></span><button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="version">v{APP_VERSION}</span></header>
{nav_menu("manual", str(self.library_root))}
<main id="top">

<div class="manual-toc">
<h2>Contents</h2>
<ol>
<li><a href="#getting-started">Getting Started</a></li>
<li><a href="#library-management">Library Management</a></li>
<li><a href="#scanning">Scanning Your Photos</a></li>
<li><a href="#searching">Searching and Browsing</a></li>
<li><a href="#viewing">Viewing and Editing Photo Metadata</a></li>
<li><a href="#people">People and Faces</a></li>
<li><a href="#map">Photo Map</a></li>
<li><a href="#auto-import">Auto-import Photos</a></li>
<li><a href="#publishing">Publishing Metadata</a></li>
<li><a href="#review-bin">Review Bin (Trash)</a></li>
<li><a href="#batch">Batch Editing</a></li>
<li><a href="#database">Database and Backups</a></li>
<li><a href="#settings">Settings</a></li>
<li><a href="#stopping">Stopping a Scan</a></li>
<li><a href="#shortcuts">Keyboard and Mouse Shortcuts</a></li>
<li><a href="#formats">Supported File Formats</a></li>
<li><a href="#advanced">Advanced Configuration</a></li>
</ol>
</div>

<section class="manual-section" id="getting-started">
<h2>1. Getting Started</h2>
<p>When you first launch LensLedger, the setup page walks you through creating your first library.</p>
<h3>How libraries work</h3>
<p>A <strong>library = one root folder</strong>. Everything inside that folder (all subfolders, any depth) belongs to the library. LensLedger creates a separate database for each library &mdash; there is no shared master database. Each database stores only the index for its own library&rsquo;s photos.</p>
<ul>
<li>Add more subfolders, reorganize within the root &mdash; the next scan picks up the changes automatically.</li>
<li>Files outside the root folder are not tracked. If you move a photo out, the next scan marks it as removed.</li>
<li>You can have multiple libraries and switch between them from <a href="/settings">Settings</a>.</li>
</ul>
<h3>Choose a photo folder</h3>
<p>Select the folder that contains your photos. LensLedger shows suggested locations (Pictures, Dropbox Photos, Camera Uploads, OneDrive, removable drives) or you can click <strong>Browse</strong> to pick any folder.</p>
<h3>Where the database is stored</h3>
<p>By default, the database is stored in a hidden <code>.LensLedger</code> folder inside your photo library (e.g. <code>Photos\\.LensLedger\\LensLedger-Photos.sqlite3</code>). This means the index travels with your photos &mdash; copy the folder to another drive and everything comes with it.</p>
<p>You can also choose to store the database in the application data folder (<code>%LOCALAPPDATA%\\LensLedger\\Libraries\\</code>) if you prefer to keep the photo folder completely clean.</p>
<h3>Build your library</h3>
<p>Click <strong>Build my library</strong> to start an initial scan. LensLedger discovers all photos and videos, records their locations, types, dates, and any embedded metadata (EXIF, IPTC, XMP). Cloud-only files (e.g. Dropbox Smart Sync placeholders) are counted without forcing a download.</p>
<p>The scan can be paused and resumed at any time.</p>
<h3>Optional text scanning</h3>
<p>After the initial scan completes, LensLedger offers to scan your photos for visible text (signs, screenshots, receipts) using local OCR. This runs in the background and can be started later from the <a href="/scan-photos">Scan your photos</a> page.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="library-management">
<h2>2. Library Management</h2>
<p>LensLedger supports multiple libraries. You can switch between them, add new ones, and relocate existing ones. All library management happens on the <a href="/settings">Settings</a> page.</p>
<h3>Adding a library</h3>
<p>Click <strong>Add library</strong> in Settings. Browse to the folder, then choose where to store the database. By default, the database goes in a hidden <code>.LensLedger</code> folder inside your photo library. The library is registered without starting a scan immediately, so you can add libraries even while another scan is running.</p>
<h3>Switching libraries</h3>
<p>Click <strong>Switch</strong> next to any library in the list. Your current library remains in the list and its index is preserved.</p>
<h3>Relocating a library</h3>
<p>If you moved your photos from one location to another (for example, from a USB drive to your hard drive), click <strong>Relocate</strong> next to the library. Browse to the new folder location. LensLedger updates all file paths in the database so your existing tags, people, OCR results, and scan data carry over. This works for a database kept inside the library folder, which moves with it, as well as one kept in the application data folder. A library folder that was only renamed also finds the database inside it when opened.</p>
<div class="tip"><strong>Important:</strong> Your photos must already be at the new location before you relocate. LensLedger does not move files &mdash; it updates the database to point at the new path.</div>
<h3>Removing a library</h3>
<p>Click <strong>Remove</strong> to take a library out of the list. This does not delete any photos or the database &mdash; it only removes the entry from the library list. You cannot remove the currently active library.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="scanning">
<h2>3. Scanning Your Photos</h2>
<p>The <a href="/scan-photos">Scan your photos</a> page is the dashboard for all scanning operations. Each scan runs in the background and can be paused and resumed.</p>
<h3>Run all scans</h3>
<p>Runs photo locations, OCR, meaning search, photo tagging, and face detection back to back, so you don&rsquo;t have to start each one manually. Photo tagging gives each photo up to five labels for what it shows (deer, bridge, birthday cake and so on), chosen from a built-in list of about 500 subjects, scenes and activities.</p>
<h3>Photo locations (GPS)</h3>
<p>An incremental library scan that discovers new and changed files and extracts embedded GPS coordinates. These coordinates power the <a href="/map">Photo map</a>. Safe to run any time.</p>
<h3>Local text recognition (OCR)</h3>
<p>Reads visible text in your photos &mdash; signs, screenshots, receipts, documents &mdash; and makes it searchable. It uses the built-in Windows OCR engine, so it is only available on Windows; on macOS and Linux the section says so, and <strong>Run all scans</strong> and folder watching skip it.</p>
<table>
<tr><th>Setting</th><th>Range</th><th>Default</th><th>Description</th></tr>
<tr><td>Skip photos before</td><td>Date</td><td>&mdash;</td><td>Only process photos taken on or after this date (leave empty to scan everything)</td></tr>
</table>
<p>Tick <strong>Read photos again that have already been read</strong> to re-read photos already done, rather than only new ones. It asks first, because on a large library it takes a while.</p>
<h3>Meaning search (optional)</h3>
<p>Uses a local AI vision model (CLIP) to search photos by natural language descriptions like &ldquo;a birthday cake&rdquo; or &ldquo;sunset over water.&rdquo; Requires a one-time model download.</p>
<p><strong>Searching for how someone looks.</strong> Choose <strong>Meaning (AI)</strong> under the search box, open <strong>Filters</strong>, select the person under <strong>People (all of them)</strong> and describe what to find, such as &ldquo;beard&rdquo;, &ldquo;bald head&rdquo; or &ldquo;wearing glasses&rdquo;.Photos are then ranked by how well that person&rsquo;s face matches the description as well as by the whole picture, so a small detail still counts in a wide shot. Faces are prepared for this automatically after face detection, and at the end of a meaning search run, once meaning search is set up. The person needs confirmed photos (see People). Plain descriptions such as &ldquo;bald head&rdquo; work best; the model matches the overall look, not exact detail. Without a person selected, the search matches the whole photo only.</p>
<table>
<tr><th>Model</th><th>Size</th><th>Quality</th></tr>
<tr><td>ViT-B-32</td><td>~400 MB</td><td>Good general quality, fast</td></tr>
<tr><td>ViT-B-16</td><td>~600 MB</td><td>Better quality, slower</td></tr>
<tr><td>ViT-L-14</td><td>~1.8 GB</td><td>High quality, significantly slower</td></tr>
</table>
<p>Set up meaning search from <a href="/settings#meaning-search">Settings</a>. Changing the model re-indexes on the next run.</p>
<p>Three buttons start a run and they do different things:</p>
<ul>
<li><strong>Build / resume meaning index</strong> &mdash; the everyday one. Indexes photos never indexed before.</li>
<li><strong>Fill in missing</strong> &mdash; indexes every photo with no meaning data at all, <em>including ones an earlier run could not read</em>. An ordinary run skips those permanently, so use this when the <strong>Missing</strong> count is not zero.</li>
<li><strong>Re-scan everything</strong> &mdash; reads every photo again from scratch. Asks first.</li>
</ul>
<h4>Using your NVIDIA graphics card</h4>
<p>Meaning search runs many times faster on an NVIDIA graphics card than on the processor. LensLedger looks for a card when meaning search is set up and, if it finds one, downloads the version of PyTorch that can use it (about 2.5 GB) in place of the processor-only version. Nothing needs configuring.</p>
<p>The status line under <strong>Meaning search</strong> on the <strong>Scan your photos</strong> page, and the activity log, say which is in use. &ldquo;Using the processor, not your graphics card&rdquo; means a card was found but the installed PyTorch cannot use it. A <strong>Use my graphics card</strong> button then appears beside <strong>Pause</strong>: it restarts LensLedger, downloads the graphics-card version while the terminal window shows progress, and opens again when it is done. Photos already indexed stay indexed.</p>
<p>Face detection works the same way: its status line under <strong>Face detection</strong> says what it is using, and a <strong>Use my graphics card</strong> button appears there when a card was found but face detection is still on the processor. It needs an NVIDIA driver that supports CUDA 13 or newer; if the driver is too old the status line says so.</p>
<h3>Face detection (optional)</h3>
<p>Finds faces in your photos so they can be identified in <a href="/people">People</a>. Separate download (~500 MB). Set up from Scan your photos.</p>
<p>Two buttons start a run on <strong>Scan your photos</strong>:</p>
<ul>
<li><strong>Scan for faces</strong> &mdash; the everyday one. Looks at photos not scanned before, and tries again any that failed last time.</li>
<li><strong>Re-scan everything</strong> &mdash; looks at every photo again, including ones already scanned. Asks first. Faces already found, and the names given to them, are kept; only faces missed before are added.</li>
</ul>
<h3>Backups</h3>
<p>Click <strong>Create verified database backup</strong> to make a verified copy of your database with an integrity check.</p>
<h3>Photo safety copies</h3>
<p>Before LensLedger writes tags into a photo it takes a complete copy of the original. Automatic writing removes it once the photo passes its check, unless <strong>Keep safety copies after writing tags</strong> is on; a copy that is kept lets the write be undone. These are the same size as your photos, so writing tags across a whole library means a second copy of that library on the same disk.</p>
<p>This section shows how many copies exist, the space they use, and the room left. <strong>Clear copies past the limit</strong> applies the age and size limits from Settings now; <strong>Clear all safety copies</strong> removes every one. Your photos are never touched, but writes already made can no longer be undone afterwards.</p>
<p>If LensLedger stopped in the middle of writing to a photo, the photos affected are listed here by name, saying whether the original can still be put back.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="searching">
<h2>4. Searching and Browsing</h2>
<p>The <a href="/">home page</a> is the main photo browser. A search, a filter or a special view fills the whole screen with a grid of the photos that match; more load as you scroll. Choose a photo in the grid to open it in the viewing screen, where the filmstrip along the bottom still lists every match. Choose <strong>Back to results</strong> (or press <strong>Esc</strong>) to return to the grid at the same place.</p>
<h3>Search scopes</h3>
<p>The buttons under the search box choose where a search looks: <strong>Everything</strong> (default), <strong>Photo contents</strong>, <strong>Folder &amp; event</strong> and <strong>Meaning (AI)</strong>. The <strong>Special views</strong> menu next to them opens People, Exact duplicates, Similar photos and Needs tags. <strong>Sort</strong> is at the right of the same row. Choosing a button, a special view or a sort order applies it straight away; type in the search box and choose <strong>Search</strong> (or press Enter) to search for words.</p>
<ul>
<li><strong>Everything</strong> (default) &mdash; searches all sources combined, and the date a photo was taken. A month (&ldquo;June&rdquo;), a year (&ldquo;2025&rdquo;), a month and year (&ldquo;June 2025&rdquo;, &ldquo;2025-06&rdquo;) or a day (&ldquo;4th of July&rdquo;) finds photos taken then, along with any photo whose text holds those words, and can be combined with other words (&ldquo;picnic June 2025&rdquo;). A month that is also someone&rsquo;s name finds that person unless a day or year is given with it. A word of three or more characters that no photo holds whole is matched as the beginning of a word, so &ldquo;pic&rdquo; finds &ldquo;picnic&rdquo;.</li>
<li><strong>Photo contents</strong> &mdash; subjects, tags (including automatic tags), people, and OCR text</li>
<li><strong>Folder &amp; event</strong> &mdash; folder-derived tags</li>
<li><strong>People</strong> &mdash; browse and filter by recognized people (shows a card grid)</li>
<li><strong>Meaning (AI)</strong> &mdash; semantic search with natural language (requires meaning search)</li>
<li><strong>Similar photos</strong> &mdash; photos that look alike without being the same file: a resized, recompressed or lightly edited copy, or a burst of near-identical shots. Sets are shown like exact duplicates, with the largest file first. Matching compares the pattern of light and dark in each picture, so a colour and a black-and-white version of the same shot also match, and so can two plain pictures with the same layout. Look through each set before trashing anything; similar is not identical. Videos and RAW files are not compared. A library indexed by an earlier version is fingerprinted on its next scan, which takes a while the first time.</li>
<li><strong>Needs tags</strong> &mdash; photos that have no tags yet, newest first. Text typed in the search field narrows the list by file or folder name. Folder-derived and hidden tags do not count as tags. The <strong>N need tags</strong> button in the header (for example &ldquo;11 need tags&rdquo;) opens the same list; it is hidden when every photo has tags.</li>
<li><strong>Exact duplicates</strong> &mdash; photos stored more than once, byte for byte. Each set of copies sits together in the filmstrip, likely original first; a bar separates the sets and each photo is labelled with its place in its set, such as "1 of 2", and shows its folder and file size. Ctrl+click the extra copies, which turn gray, and choose <strong>Trash selected</strong> to move them to the review bin, or choose <strong>Keep best copies</strong> at the top of the page: it turns gray every copy it would move and shows how many there are and how much space they use. Look through them, then choose <strong>Move</strong> to go ahead or <strong>Cancel</strong> to leave everything where it is. The photo listed first in each set stays, and the moved copies go to the review bin, where each can be put back. Ratings, tags, subjects, notes and confirmed people on the other copies, and the tags their folders gave them, are copied onto the photo that stays. The sets are remembered between visits and only recalculated when the library changes. Also in the menu as <strong>Duplicate photos</strong>.</li>
</ul>
<h3>Strong matches in Meaning (AI) search</h3>
<p>A <strong>Meaning (AI)</strong> search lists only the photos that match the description strongly. <strong>Show the rest</strong>, at the end of the results, adds every other photo, closest first. When nothing matches strongly, the page says so and offers the same button. A new search starts with the strong matches again.</p>
<p>The model decides what counts as strong. A small or partly hidden subject can be left behind the button, and a wrong photo can appear above it. Broad words such as &ldquo;outdoors&rdquo; or &ldquo;night&rdquo; often have few strong matches.</p>
<h3>Sorting</h3>
<ul>
<li><strong>Best match</strong> &mdash; relevance ranking (with &ldquo;Everything&rdquo; scope)</li>
<li><strong>Newest first</strong> / <strong>Oldest first</strong> &mdash; by capture date</li>
<li><strong>Filename A&ndash;Z</strong> &mdash; alphabetical</li>
</ul>
<h3>Year</h3>
<p>The <strong>Year</strong> menu beside Sort lists every year that has photos, newest first, with the number of photos in each (for example &ldquo;2019 (1,204)&rdquo;). Choosing a year shows only that year&rsquo;s photos in the grid; <strong>All years</strong> shows everything again. It sets the <strong>Taken from</strong> and <strong>Taken until</strong> range to 1 January &ndash; 31 December of that year, replaces a single <strong>Date</strong> that was chosen, and keeps the search, Sort and other filters. The counts cover the whole library, not only the current search. The menu is not shown on the People page.</p>
<h3>Rating filter</h3>
<p>Open <strong>Filters</strong> and use the <strong>Rating</strong> menu to show only photos with at least one to five stars, or <strong>★★★★★ only</strong>. It combines with search, the date filter, People, the other filters and Meaning search.</p>
<h3>Filters</h3>
<p>Choose <strong>Filters</strong> beside the search box to open the panel of filters (Date and Rating are in it too). The button shows how many filters are active, and the panel opens by itself when one of the filters below is in use. Narrow any search further: Every filter combines with the others and with every search scope, including Meaning search, Exact duplicates and Needs tags:</p>
<ul>
<li><strong>Taken from</strong> and <strong>Taken until</strong> &mdash; a range of dates, typed as <code>YYYY-MM-DD</code>, or just a year (<code>2015</code>) or a month (<code>2015-06</code>). <strong>Taken until</strong> includes the whole year or month typed. Either can be left empty. The single date picker still shows one day.</li>
<li><strong>People (all of them)</strong> &mdash; select one or more people; only photos in which every one of them is confirmed are shown. Hold Ctrl to select several.</li>
<li><strong>Type</strong> &mdash; photos, videos or RAW files.</li>
<li><strong>Shape</strong> &mdash; landscape, portrait or square, judged from the picture&rsquo;s size after any rotation the camera recorded.</li>
<li><strong>Location</strong> &mdash; photos that have a GPS location, or that have none.</li>
<li><strong>Camera</strong> &mdash; part of the camera make or model, such as <code>Canon</code> or <code>iPhone 14</code>.</li>
<li><strong>Folder contains</strong> &mdash; part of a folder name.</li>
</ul>
<p>Camera, shape and size come from the photos themselves. A library indexed by an earlier version reads them on its next scan, which takes a little while the first time; videos and RAW files have no camera or shape and are left out when those filters are used. Each active filter, including the date and the rating, appears as a button under the toolbar; choose it to remove that filter.</p>
<h3>Collections</h3>
<p>A collection remembers a search and its filters under a name. Set up a search, then choose <strong>Save as collection&hellip;</strong> under the toolbar (or <strong>Collections</strong> in the toolbar), type a name and choose <strong>Save current search</strong>. Choose <strong>Collections</strong> at any time to open a saved one or delete it. A collection stores the search, not the photos, so photos added later that match it appear in it. Saving under a name that is already used replaces that collection. Each library keeps its own collections, up to 100.</p>
<h3>Date filtering</h3>
<p>Open <strong>Filters</strong>, then click the <strong>Date</strong> button to open a calendar picker. Use the <strong>&#9664;</strong> / <strong>&#9654;</strong> buttons either side of it to navigate between days with photos.</p>
<p>A photo&rsquo;s date is the date it was taken, read from the camera&rsquo;s EXIF data. When a photo has none, LensLedger uses a date in the file or folder name (<code>2024-07-04 Party</code>, <code>IMG_20240704_120000.jpg</code>) and, failing that, the date an editor last saved it. Libraries indexed by an earlier version pick up the EXIF dates on their next scan.</p>
<p>Videos and camera RAW files are dated the same way, from the date recorded inside the file, then a date in the name. MP4, MOV, M4V and 3GP videos use the day they were shot (an iPhone records the local day; other cameras record the UTC day, which can be the next day for a late-evening video, so a date in the file name is preferred over it). RAW files covered are DNG, CR2, CR3, NEF, ARW, ORF, RW2 and RAF; AVI, WMV, MPG and MKV videos are dated from their names only.</p>
<h3>Filmstrip</h3>
<p>Scroll horizontally, drag, or use the arrow buttons at the left and right edges to browse thumbnails. More photos load automatically as you scroll. Click a thumbnail to view the full photo.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="viewing">
<h2>5. Viewing and Editing Photo Metadata</h2>
<p>Click a photo in the results grid or the filmstrip to view it. The sidebar shows editable metadata.</p>
<p>Each heading in the sidebar (<strong>Primary subject</strong>, <strong>Photo tags</strong>, <strong>People in this photo</strong>, <strong>Event / folder tags</strong>, <strong>Description</strong>, <strong>Hidden tags</strong>) collapses and expands its section. A collapsed section shows how many items it holds, and LensLedger remembers which sections you left open. Each section lists what the photo already has and says <em>None yet</em> when it has nothing, with the box for adding more underneath, and a one-line note under the heading says how the section is published. <strong>Trash this photo</strong> is the <strong>Trash</strong> button beside the file name at the top of the sidebar. <strong>Preview &amp; publish</strong> and <strong>Restore last publish</strong> stay in a bar at the bottom of the sidebar, so they are always in view. On a phone, the <strong>Details</strong> button opens the sidebar and the <strong>Close details</strong> bar at its top closes it.</p>
<h3>Star ratings</h3>
<p>Rate the photo from one to five stars with the stars under its file name, or press <strong>1</strong>&ndash;<strong>5</strong>. Press <strong>0</strong>, or the same number again, to clear the rating. With several photos selected, the number keys and the <strong>Rate selected&hellip;</strong> menu in the batch bar rate all of them at once. Rated photos show their stars on the filmstrip.</p>
<p>Ratings are kept in LensLedger and shared with your photo files as an XMP star rating (<code>XMP:Rating</code>), the one Lightroom and most other programs use.</p>
<ul>
<li><strong>Scanning reads them.</strong> A rating already in a JPEG, HEIC, PNG, WebP or TIFF file shows up here for a photo you have not rated. Your first scan after updating reads every photo once. Ratings in RAW and video files, and in separate <code>.xmp</code> sidecar files, are not read.</li>
<li><strong>They are written for you.</strong> Your ratings go into the files, and into the <code>.xmp</code> sidecar if you use one, shortly after you set them, or when you click <strong>Write outstanding tags</strong> if automatic writing is off. A photo you have not rated is never given a rating, and a rating another program put in its file is left alone.</li>
<li><strong>If the two differ, the one that changed since LensLedger last looked at the file wins.</strong> Re-rate a photo in Lightroom and the new rating appears here on the next scan. Rate it here and the next write puts it in the file. If both changed, yours wins.</li>
<li><strong>Clearing is yours.</strong> A rating you clear here is also taken out of the file and stays cleared, and a rating that disappears from a file (a program that strips metadata, say) never clears yours. Lightroom's <em>rejected</em> flag is not read.</li>
</ul>
<h3>Primary subject</h3>
<p>A short phrase describing the main thing in the photo (e.g. &ldquo;Golden Gate Bridge at sunset&rdquo;). Stored as IPTC/XMP Title and Headline when published.</p>
<h3>Photo tags</h3>
<p>Comma-separated searchable tags for other visible things (e.g. &ldquo;bridge, fog, bay, cars&rdquo;). Type them in the box under <strong>Photo tags</strong> and click <strong>Add tags</strong>. Stored as IPTC/XMP Keywords when published.</p>
<h3>People in this photo</h3>
<p>Shows confirmed people and face-recognition suggestions. Accept or reject suggestions, or manually add a person using the picker with autocomplete.</p>
<h3>Event / folder tags</h3>
<p>Reusable tags applied to every photo in the same folder (e.g. &ldquo;Christmas 2025&rdquo;). To add one, type it in the box under <strong>Event / folder tags</strong> and click <strong>Add to folder</strong>. The &times; on a folder tag asks whether to remove it from <strong>Only this photo</strong> or from <strong>Every photo in this folder</strong>. A tag removed from the folder stays removed, even if the folder&rsquo;s name suggests it. To change a tag, remove it and add the new wording.</p>
<h3>Capture details</h3>
<p>Expandable section showing read-only embedded EXIF, IPTC, and XMP metadata. GPS coordinates link to the Photo map and OpenStreetMap.</p>
<h3>Hidden tags</h3>
<p>You can hide incorrect tags for individual photos. Hidden tags can be restored from the sidebar.</p>
<h3>Zooming</h3>
<ul>
<li>Scroll wheel on the main image to zoom (up to 20x)</li>
<li>Triple-click to toggle 3x zoom</li>
<li>Click and drag to pan while zoomed</li>
</ul>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="people">
<h2>6. People and Faces</h2>
<p>Go to <a href="/people">People</a>. You don&rsquo;t need to name every face by hand &mdash; name a few, then let LensLedger find the rest.</p>
<h3>How it works</h3>
<p>A grid of unidentified face crops is shown, diversity-sampled for variety. For each face:</p>
<ul>
<li><strong>Name it</strong> &mdash; type a name (with autocomplete). Similar unidentified faces appear as &ldquo;Also looks like&rdquo; matches for one-click confirmation.</li>
<li><strong>Not a person</strong> &mdash; mark false detections (statues, posters, etc.)</li>
<li><strong>Unknown person</strong> &mdash; mark as a real person you don&rsquo;t want to name yet</li>
</ul>
<p>Use &ldquo;Enlarge&rdquo; or double-click any face crop to see the full photo for context.</p>
<h3>Fixing a mistaken Unknown person or Not a person</h3>
<p>Faces marked <strong>Unknown person</strong> or <strong>Not a person</strong> leave the People page. To find them again, open <strong>Set-aside faces</strong> from the navigation menu, or click <strong>Set-aside faces</strong> at the top of the People page. The <strong>Unknown person</strong> and <strong>Not a person</strong> tabs list the faces marked each way, most recent first. For a face listed there you can:</p>
<ul>
<li><strong>Name it</strong> &mdash; type a name in <strong>Who is this?</strong>. The mark is removed and the face is tagged with that person.</li>
<li><strong>Put back for review</strong> &mdash; remove the mark so the face appears on the People page again.</li>
</ul>
<p><strong>Select</strong> at the top of the page turns on selection, so several faces can be assigned to one person or put back for review together.</p>
<h3>When to stop</h3>
<p>As you confirm faces, the match group header tracks your progress toward a threshold where the system can take over:</p>
<ul>
<li><strong>&ldquo;5/10 confirmed &mdash; keep going&rdquo;</strong> &mdash; the system is still learning. Keep confirming batches.</li>
<li><strong>&ldquo;ready to confirm all&rdquo;</strong> &mdash; you&rsquo;ve confirmed 10+ faces with 100% accuracy. Click <strong>Confirm all remaining</strong> to confirm the other close matches in one step (it asks first), or keep reviewing them.</li>
</ul>
<p>If accuracy drops below 100% (the system made some wrong suggestions), you&rsquo;ll see the accuracy percentage instead. Keep reviewing to refine the model.</p>
<h3>Recognition accuracy</h3>
<p>Each person&rsquo;s card on the People search page shows two key numbers:</p>
<ul>
<li><strong>Confirmed photos</strong> &mdash; how many photos of this person the system has identified in your library.</li>
<li><strong>Accuracy</strong> &mdash; how often the system is correct when it suggests a face belongs to this person. Calculated from your review history: confirmed suggestions divided by total suggestions (confirmed + rejected + corrected).</li>
</ul>
<p><strong>How recognition works:</strong> when you name a face, LensLedger builds a mathematical model of that person&rsquo;s face (a &ldquo;centroid&rdquo; &mdash; the average of all confirmed face vectors). To identify an unknown face, the system compares it to every known person&rsquo;s centroid. No match is confirmed until you have seen it. On <strong>Tag faces</strong>, faces that look like the person you named are offered under <strong>Also looks like</strong>, closest first, with weaker matches outlined, and nothing changes until you choose <strong>Confirm all</strong>. Other likely matches wait on the People review page.</p>
<p><strong>What accuracy means:</strong> a person at 100% accuracy means every suggestion the system made was correct &mdash; you never had to reject or correct a match. A lower accuracy (e.g. 87%) means the system occasionally suggests the wrong face for that person, likely because they resemble someone else in your library. Accuracy improves as you review more suggestions, because each confirmation refines the person&rsquo;s face model.</p>
<p>Accuracy appears once you&rsquo;ve reviewed at least one suggestion for a person. If no suggestions have been reviewed yet, only the confirmed count is shown.</p>
<h3>Confirm all remaining</h3>
<p>When a person has at least 10 confirmed faces and 100% accuracy (every suggestion was correct), a <strong>Confirm all remaining</strong> button appears. This confirms every remaining close match at once instead of reviewing 200 at a time. It asks first, because these faces are confirmed without being shown. The system loops server-side: compute centroid, find matches, confirm, repeat until no new matches are found.</p>
<h3>Managing people</h3>
<p>From the People search scope on the home page:</p>
<ul>
<li><strong>Edit name</strong> &mdash; change a person&rsquo;s primary name (propagates to all JPEG metadata)</li>
<li><strong>Aliases</strong> &mdash; add alternate names (nicknames, maiden names) that also match in search</li>
<li><strong>Restored automatically</strong> &mdash; after every scan, LensLedger links photos to the people whose names are saved in the photo files but whose link in LensLedger is missing, for example after photos were renamed or moved. A person removed from a photo, a rejected match and photos in the Review Bin are left alone.</li>
<li><strong>Merge</strong> &mdash; combine duplicate person records, preserving aliases and updating metadata</li>
<li><strong>Find duplicates</strong> &mdash; lists pairs of people who may be the same person: names that match apart from punctuation or accents, an initial that matches a full name, one name contained in the other, a small misspelling, or learned faces that look alike. Text after a comma, such as a band or a role in &ldquo;Name, Band&rdquo;, is left out of name matching. Choose which name to keep, or mark the pair <strong>Not the same person</strong> so it stops appearing. People confirmed together in one photo are never listed.</li>
</ul>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="map">
<h2>7. Photo Map</h2>
<p>The <a href="/map">Photo map</a> shows an interactive world map with markers at every GPS-tagged photo location.</p>
<ul>
<li><strong>Scroll</strong> to zoom in and out</li>
<li><strong>Drag</strong> to pan</li>
<li><strong>Click a cluster marker</strong> to zoom into that area</li>
<li><strong>Click a single marker</strong> to look through every photo taken at that place, oldest first. The arrow buttons, or the left and right arrow keys, step through them, and each one shows its date and coordinates.</li>
</ul>
<p>From the photo window you can open the photo on screen in the viewer, choose <strong>View all photos here</strong> to list just the photos at that marker, or open the coordinates in OpenStreetMap. The <strong>Place on the map</strong> button under the toolbar removes that limit.</p>
<p>GPS coordinates are extracted during the Photo locations scan and are never written back to your files.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="auto-import">
<h2>8. Auto-import Photos</h2>
<p>The <a href="/auto-import">Auto-import photos</a> page sets up an automatic pipeline for sorting new photos from a camera upload folder into your collection.</p>
<h3>How it works</h3>
<ol>
<li>Set a <strong>source folder</strong> (e.g. <code>C:\\Users\\you\\Dropbox\\Camera Uploads</code>)</li>
<li>Set a <strong>destination folder</strong> (e.g. <code>C:\\Users\\you\\Pictures\\Sorted</code>)</li>
<li>Configure a <strong>date sorting template</strong> using placeholders</li>
</ol>
<table>
<tr><th>Placeholder</th><th>Example</th></tr>
<tr><td><code>{{year}}</code></td><td>2026</td></tr>
<tr><td><code>{{month}}</code></td><td>08</td></tr>
<tr><td><code>{{day}}</code></td><td>28</td></tr>
<tr><td><code>{{hour}}</code></td><td>14</td></tr>
<tr><td><code>{{minute}}</code></td><td>30</td></tr>
</table>
<p>The default template <code>{{year}}/{{year}}_{{month}}_{{day}}</code> creates folders like <code>2026/2026_08_28</code>.</p>
<h3>Override rules</h3>
<p>Route specific files to different destinations based on filename matching. For example, photos with &ldquo;Screenshot&rdquo; in the name could go to a Screenshots folder. Rules are checked in order; the first match wins.</p>
<h3>Naming your folders</h3>
<p>When a folder auto-import has filled is still named only for a date, the main page shows a notice with a few of the photos. <strong>Name folders</strong> opens a naming window over the page. <strong>Not now</strong> hides the notice in that browser until auto-import fills another folder.</p>
<p>The naming window shows up to 12 photos from the folder, its date and a box for the name. Type what the photos are and click <strong>Save name</strong>: <code>2026_08_28</code> becomes <code>2026_08_28 - Beach day</code>. When several folders are waiting, the button reads <strong>Save and next</strong> and <strong>Skip</strong> moves past a folder. Names used on nearby dates appear under the box, which helps with an event that covers several days.</p>
<p>In the photo list, sorted by newest or oldest, each folder&rsquo;s photos sit under a heading with the folder&rsquo;s name and date. Clicking the heading shows only that folder. A folder that auto-import filled also has an <strong>Add a name</strong> or <strong>Rename</strong> button beside its heading.</p>
<p><strong>Name your folders</strong>, near the top of the Auto-import page, shows the folders still waiting for a name (up to 100) as cards with an <strong>Add a name</strong> button, and a <strong>Name all</strong> button when there is more than one. The 20 most recently filled folders that have a name are listed under <strong>Other imported folders</strong>, each with <strong>Rename</strong> and, for folders inside the open library, <strong>View photos</strong>.</p>
<ul>
<li>The folder is renamed on disk. Tags, people, ratings, recognized text and scan results stay with the photos, and the folder&rsquo;s automatic tags follow the new name. Tags added to the folder by hand are kept.</li>
<li>Later imports for the same date go into the renamed folder.</li>
<li>A folder renamed outside LensLedger is still listed when its name begins with the full date.</li>
<li>A name entered while a scan or tag writing is running, including the scan that follows an import, is saved and applied when that work has finished. The page can be closed in the meantime, and a saved name is kept if LensLedger is closed. <strong>Cancel</strong> beside the folder drops it. A name that cannot be applied is shown on the folder with the reason.</li>
</ul>
<h3>Controls</h3>
<ul>
<li><strong>Enable/disable toggle</strong> &mdash; when enabled, the pipeline checks at the configured interval (default: every 10 minutes)</li>
<li><strong>Check interval</strong> &mdash; how often to check for new photos (5 minutes to 24 hours)</li>
<li><strong>Run now</strong> &mdash; trigger an immediate pipeline run</li>
<li><strong>Activity log</strong> &mdash; shows every file processed</li>
</ul>
<p>If a file with the same name already exists at the destination, a numeric suffix is added automatically.</p>
<p>A photo or video that is already in your library, byte for byte, is not moved. It stays in the source folder and the activity log shows it once as a skipped duplicate. The date used for the destination folder is the photo&rsquo;s capture time; for a video or camera RAW file it is the date stored inside the file, and the file&rsquo;s modified time is used only when no date can be found. After a file is first seen, LensLedger waits a few seconds once for the whole batch to confirm that uploads have finished.</p>
<p>Whenever auto-import moves new photos into your library &mdash; on its timer or from <strong>Run now</strong>, and whether or not folder watching is switched on &mdash; LensLedger scans them a few seconds later, in the same order as <strong>Run all scans</strong>: photo locations, then text recognition, meaning search, photo tagging and face detection where they are set up. If another scan is already running at that moment, the new photos are picked up on the next scheduled check, or, with folder watching off, the scan is tried again every five minutes until it can run.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="publishing">
<h2>9. Publishing Metadata</h2>
<p>Publishing writes your subjects, people, tags, and descriptions back into the photo file&rsquo;s embedded metadata (IPTC/XMP). JPEG, HEIC/HEIF, PNG, WebP and TIFF files are publishable.</p>
<h3>How to publish</h3>
<ol>
<li>Open a photo and fill in the metadata you want to save</li>
<li>Click <strong>Preview &amp; publish</strong> in the sidebar</li>
<li>Review the before/after comparison</li>
<li>Click <strong>Publish</strong> to write the metadata</li>
</ol>
<p>The title comes from the photo&rsquo;s subject and the caption from the <strong>Description</strong> box. A photo with no subject keeps a title that a camera or another program put in it. The current description is shown above the <strong>Description</strong> box. <strong>Edit</strong> copies it into the box to change it, and its &times; removes it after a confirmation. A caption from another program that is not shown there stays unless a description is saved in its place.</p>
<p>Text typed in the <strong>Description</strong> box is saved when you click outside the box. With automatic writing on, it is then written into the photo like a tag, replacing the description the photo had. With it off, the description stays in LensLedger until <strong>Preview &amp; publish</strong> or <strong>Write outstanding tags</strong> writes it. A saved description is found by search. An empty box leaves the description as it is. Text that has not been saved, for example after the page was closed while still typing, is kept by the browser, and a note under the box says so.</p>
<h3>Automatic writing</h3>
<p>With <a href="/settings#metadata-publishing">Write changes to photos automatically</a> on, which it is unless you turn it off, a change you make is written into the photo a few seconds after the last change to it: naming a face, adding or confirming a person, People review and its undo, renaming or merging people, adding, hiding or showing a tag, the subject, the description, star ratings, and keeping the best of a set of duplicates. Labels from photo tagging, text found in pictures and folder tags picked up by a scan wait for <strong>Write outstanding tags</strong>, as do changes made while the setting was off or before it existed.</p>
<ul>
<li>Changes are saved at once and photos are written one at a time in the background, so naming many faces does not hold up the page. Anything still waiting is written the next time LensLedger runs.</li>
<li>Writing waits while the photo folder is being scanned and while <strong>Write outstanding tags</strong> is running. It carries on during text recognition, meaning search and face detection.</li>
<li>A photo that another program has open is tried again after 30 seconds, 2 minutes and 10 minutes.</li>
<li>A photo that could not be written is counted in a <strong>not written</strong> badge in the top bar and listed on the <a href="/publish">Publish photos</a> page with the reason. <strong>Try again</strong> beside it, or <strong>Write outstanding tags</strong>, tries it again.</li>
<li>If a write is cut off, LensLedger checks the photo and carries on by itself when the picture is intact. If it cannot confirm that, the photo is listed with <strong>Open photo</strong>, <strong>Keep the photo as it is</strong> and, where a safety copy exists, <strong>Put back the safety copy</strong>.</li>
<li>Each write rewrites the photo file, so a library kept in a cloud folder uploads that photo again. Sidecar files are small and leave the photo untouched.</li>
<li><strong>Undo</strong> in People review writes the corrected names. A name the write took out of the photo is put back.</li>
</ul>
<h3>Write outstanding tags</h3>
<p>The <a href="/publish">Publish photos</a> page has one <strong>Write outstanding tags</strong> button. It writes everything LensLedger holds &mdash; auto-classified tags, typed tags, confirmed people, the subject, the description or any text found in the picture, and star ratings &mdash; into every photo that has changed since it was last written. People who have been named but not yet written are listed under <strong>Names waiting to be written</strong>, and their photos are written first.</p>
<p>The button first checks which photos need writing. The check works from LensLedger&rsquo;s database without opening the photos, and <strong>Stop checking</strong> ends it. LensLedger then shows how many photos need writing and how many are already up to date, and writes nothing until the run is confirmed. If there is not enough room for the safety copies it says how short it is. The run shows progress and <strong>Stop writing</strong> stops it between photos, so nothing is left half-written. A photo changed by another program since the last scan is read again before it is written, so tags added there are kept.</p>
<p>A caption or title that a camera or another program put in a photo is not erased. Text found in a picture is written as the caption only when the photo has no other caption and no description was saved or removed in LensLedger. A description or subject typed in LensLedger replaces the caption or title.</p>
<p>Anything a file cannot carry is listed below the <strong>Activity log</strong> with the reason, with a <strong>Repair</strong> button beside a damaged JPEG that can be repaired. A file that cannot hold embedded tags at all gets a sidecar file beside it instead and is named as having done so. A JPEG with incomplete image data gets a sidecar file the same way. It is listed without a <strong>Repair</strong> button, and later runs leave it alone until its tags or the file change or the sidecar file is removed.</p>
<h3>Garbled keywords</h3>
<p>LensLedger versions before 1.57.1 could add garbled copies of accented names and keywords to photos, such as <code>Zo&Atilde;&laquo; Quill</code> beside <code>Zo&euml; Quill</code>, with further copies on later writes. When the database lists a photo that may hold one, the <a href="/publish">Publish photos</a> page shows a <strong>Garbled keywords</strong> card.</p>
<ol>
<li>Click <strong>Check photos</strong>. LensLedger reads those photos and lists each keyword it can remove beside the one that stays. Nothing is written.</li>
<li>Click <strong>Remove garbled keywords</strong> and confirm. Only the listed keywords are removed. <strong>Stop</strong> ends after the current photo.</li>
</ol>
<ul>
<li>A keyword counts as garbled only when it is an exact garbled copy of another keyword or person name in the same photo. A garbled keyword whose original is not in the photo is left, and so is one that differs in capital letters or spelling, or that an older version cut short.</li>
<li>Only the keyword fields change. Captions, titles, ratings, the list of people in the photo, and tags typed in LensLedger are not touched.</li>
<li>A garbled keyword that is also a tag or person in LensLedger, or one of the photo&rsquo;s listed people, is left and named under <strong>left in place</strong>, because the next write would put it back.</li>
<li>Each photo is copied first and checked afterwards. If the picture or anything other than the listed keywords has changed, the copy is put back and the photo is reported.</li>
<li>These copies are kept within the safety copy limits in Settings, whether or not <strong>Keep safety copies after writing tags</strong> is on. <strong>Restore last publish</strong> on the photo&rsquo;s page puts a photo back until LensLedger next writes to it.</li>
<li>The list comes from the database, so run a scan first if other programs have changed photos. Missing and online-only photos are listed as skipped.</li>
<li>Removing waits while the photo folder is being scanned and while <strong>Write outstanding tags</strong> is running.</li>
</ul>
<h3>Activity log</h3>
<p>Below the buttons, the <a href="/publish">Publish photos</a> page has an <strong>Activity log</strong> window that shows what LensLedger is doing as it happens &mdash; the same lines the terminal window prints. Starting <strong>Classify photos</strong> or <strong>Write outstanding tags</strong> shows each step, each photo it could not handle, and how the run ended. <strong>Copy</strong> copies the lines and <strong>Clear</strong> empties the window; neither affects the log file. The lines include real photo paths, so remove them before sharing a copy or a screenshot.</p>
<h3>Sidecar files</h3>
<p>Under <a href="/settings#metadata-publishing">Settings &gt; Metadata publishing</a>, <strong>Embed tags in photo files</strong> and <strong>Sidecar (.xmp) files for</strong> choose where metadata goes: inside the photos, into <code>.xmp</code> companion files beside them, or both. With embedding off, sidecar files carry the same information and no original is modified, which makes it the safer choice if you would rather your photos were not rewritten.</p>
<p>Not every app reads a sidecar file. Lightroom Classic, for example, reads one for a raw photo but generally reads only the tags inside a JPEG, so tags that are only in a sidecar beside a JPEG may not appear in other apps. This includes a JPEG with incomplete image data, which gets a sidecar file because its tags cannot be embedded.</p>
<p>An <code>.xmp</code> file another program created is never written over, and when several pictures share one name (<code>IMG_0001.jpg</code> and <code>IMG_0001.cr2</code>) only the one that cannot carry tags itself keeps its tags in the shared sidecar. Photos left out are listed under <strong>could not carry everything</strong> with the reason.</p>
<h3>Safety features</h3>
<ul>
<li>A <strong>safety copy</strong> of the whole photo is made before every write, and checked against the original before anything changes. Automatic writing and <strong>Write outstanding tags</strong> remove the copy once the photo passes its check, unless <a href="/settings#metadata-publishing">Keep safety copies after writing tags</a> is on</li>
<li>After writing, LensLedger checks the picture itself is unchanged and puts the original back automatically if it is not</li>
<li>Photos stored online only are refused rather than half-written</li>
<li><strong>Restore last publish</strong> puts a photo back. It is offered only while the safety copy still exists &mdash; once copies are cleared, that write can no longer be undone</li>
<li>If the photo has changed since LensLedger wrote it, <strong>Restore last publish</strong> asks first (<strong>Restore anyway</strong>) and saves the current version with the safety copies before replacing it. <strong>Put back the originals</strong> on <strong>Scan your photos</strong> saves the current version the same way</li>
</ul>
<p>Both kinds of writing follow the choices in <a href="/settings#metadata-publishing">Settings</a>: a file type set to a sidecar file gets an <code>.xmp</code> file and the photo itself is not changed, and one set to neither is not written.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="review-bin">
<h2>10. Review Bin (Trash)</h2>
<p>The review bin is a safe staging area for photos you want to remove. Photos are moved to a separate folder &mdash; not permanently deleted.</p>
<h3>Moving photos to the review bin</h3>
<ul>
<li>Click the trash icon on any photo</li>
<li>Use batch selection and click <strong>Trash selected</strong></li>
<li>An <strong>Undo</strong> toast appears after trashing: 12 seconds for one photo, 30 seconds for a batch. <strong>Undo</strong> on a batch puts every photo back at once; any that cannot be put back (something now sits at its old location, or the file is gone) are named, and stay in <strong>Trash &amp; restore</strong>.</li>
<li><strong>Trash this photo</strong>, <strong>Trash selected</strong> and the trash buttons on the People review pages first ask in a <strong>Move to Trash?</strong> panel with <strong>Cancel</strong> and <strong>Move to Trash</strong>. Pressing Escape or clicking outside the panel cancels. Every other confirmation in LensLedger (switching or removing a library, installing an update, merging people, deleting safety copies and similar) also appears as a panel inside the page rather than a browser dialog, so it still works when the browser has blocked the page&rsquo;s dialogs.</li>
</ul>
<h3>Managing the review bin</h3>
<p>Open from the hamburger menu (<strong>Trash &amp; restore</strong>), available on every page, or by clicking the <strong>Review Bin</strong> count at the top of <strong>Scan your photos</strong>:</p>
<ul>
<li><strong>Restore</strong> &mdash; move a photo back to its original location</li>
<li><strong>Delete</strong> &mdash; permanently remove a single photo</li>
<li><strong>Empty trash</strong> &mdash; permanently delete all items</li>
</ul>
<p>A restored photo returns to its place in the library, even if the library folder has since moved. A new file saved where a trashed photo used to be is listed as a separate photo, and the trashed one can be restored once that place is free. If LensLedger closes while photos are moving, the unfinished moves are undone at the next start or scan.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="batch">
<h2>11. Batch Editing</h2>
<h3>Selecting photos</h3>
<ul>
<li>Click <strong>Select</strong>, beside <strong>Special views</strong> under the search box, then click photos to pick them. The button then reads <strong>Done</strong>, and ends it</li>
<li><strong>Ctrl+click</strong> (or Cmd+click) a thumbnail to toggle its selection</li>
<li><strong>Shift+click</strong> a thumbnail to select a range</li>
</ul>
<p>A batch bar appears at the bottom with the selected count.</p>
<h3>Batch actions</h3>
<ul>
<li><strong>Add tags</strong> &mdash; add the same tags to all selected photos</li>
<li><strong>Add person</strong> &mdash; add one person to all selected photos, after a confirmation</li>
<li><strong>Rate selected&hellip;</strong> &mdash; give all selected photos the same star rating, or clear it</li>
<li><strong>Trash</strong> &mdash; move all selected photos to the review bin</li>
<li><strong>Clear selection</strong> &mdash; deselect all</li>
</ul>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="database">
<h2>12. Database and Backups</h2>
<h3>Database location</h3>
<p>Each library has its own database. By default, it is stored inside the library in a hidden <code>.LensLedger</code> folder (e.g. <code>Photos\\.LensLedger\\LensLedger-Photos.sqlite3</code>). You can also choose to store it in <code>{html.escape(str(data_root()))}\\Libraries\\</code> when adding a library.</p>
<h3>Verified backups</h3>
<p>From <a href="/scan-photos">Scan your photos</a>, click <strong>Create verified database backup</strong>. Backups are stored in <code>{html.escape(str(data_root()))}\\Database Backups\\</code>.</p>
<p>LensLedger also makes copies by itself, in the same folder:</p>
<ul>
<li>once a day while it is running, and the first time a new version opens a library (the last 7 are kept)</li>
<li>before a scan removes 20 or more photos that are no longer in the library, before <strong>Import database</strong>, and before a restore (the last 3 of each are kept)</li>
</ul>
<p>If the database cannot be backed up before such a removal, the photos stay in the index.</p>
<h3>Restoring a backup</h3>
<p><a href="/settings#database">Settings &gt; Database &gt; Backups</a> lists the copies for the library that is open, with the date, the number of photos and why each was made. <strong>Restore</strong> puts tags, people and scan results back to how they were in that copy. The current database is backed up first, photo files are not changed, and changes still waiting to be written into photos are dropped.</p>
<h3>Export and import</h3>
<p>From <a href="/settings">Settings &gt; Database</a>:</p>
<ul>
<li><strong>Export database</strong> &mdash; creates a portable ZIP containing the database, face data, and a manifest. Useful for backups or moving to a new machine.</li>
<li><strong>Import database</strong> &mdash; asks for confirmation, then restores from a previous export ZIP. File paths are automatically remapped to the current library location. The index being replaced is first saved to the Database Backups folder, and the import is refused while a scan or other job is running.</li>
</ul>
<div class="tip"><strong>Note:</strong> Your photos are not included in exports &mdash; only the LensLedger index is transferred.</div>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="settings">
<h2>13. Settings</h2>
<p>Access <a href="/settings">Settings</a> from the navigation menu. Each change on that page is saved as soon as it is made.</p>
<h3>Photo libraries</h3>
<p>Add, switch, relocate, or remove libraries. See <a href="#library-management">Library Management</a>.</p>
<p><strong>Start LensLedger from a browser bookmark</strong> (Windows, on by default): drag the <strong>LensLedger</strong> link below this setting to the bookmarks toolbar, or make a bookmark with the address <code>lensledger:start</code>. The bookmark starts LensLedger, or opens its page if it is already running. The browser asks for permission the first time. After moving LensLedger to another folder, start it once with <strong>Start LensLedger.cmd</strong> so that the bookmark works again. Turning the setting off removes the link from Windows.</p>
<h3>Scan preferences</h3>
<table>
<tr><th>Setting</th><th>Range</th><th>Default</th><th>Description</th></tr>
<tr><td>Meaning search batch</td><td>1&ndash;128</td><td>16</td><td>Images per CLIP encoding batch</td></tr>
</table>
<h3>Meaning search model</h3>
<p>Choose the CLIP model for meaning search. See <a href="#scanning">Scanning</a> for model details.</p>
<h3>Folder watching</h3>
<p>Automatically detect new and changed photos without manually running a scan.</p>
<table>
<tr><th>Setting</th><th>Range</th><th>Default</th></tr>
<tr><td>Enable watching</td><td>On/Off</td><td>On</td></tr>
<tr><td>Check interval</td><td>5&ndash;1440 minutes</td><td>5</td></tr>
</table>
<p>Watching starts only once a library has been chosen; before then nothing is scanned.</p>
<p>After the photo location scan, each automatic check starts text recognition, meaning search or face detection only when photos are waiting for it. Videos do not count, and neither does a photo the scan has already failed on. A photo that text recognition or face detection could not read is tried again the next time that scan runs.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="stopping">
<h2>14. Stopping a Scan</h2>
<p>Every scan and the tag writer have a <strong>Pause</strong> or <strong>Stop</strong> button that stops the work at its next safe point, leaving what is already done in place.</p>
<p>Pressing <strong>Ctrl+C</strong> in the LensLedger window does the same: it stops whatever is running and leaves LensLedger open. Press it again within five seconds to close LensLedger instead. With nothing running, Ctrl+C closes LensLedger straight away. Ctrl+Break always closes it immediately.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="shortcuts">
<h2>15. Keyboard and Mouse Shortcuts</h2>
<table>
<tr><th>Action</th><th>Shortcut</th></tr>
<tr><td>Next / previous photo</td><td>Left / Right arrow keys</td></tr>
<tr><td>Rate the photo (or every selected photo)</td><td>1 &ndash; 5</td></tr>
<tr><td>Clear the rating</td><td>0, or the same number again</td></tr>
<tr><td>Show the keyboard shortcuts</td><td>?</td></tr>
<tr><td>Open photo in file explorer</td><td>Double-click the main image</td></tr>
<tr><td>Toggle 3x zoom</td><td>Triple-click the main image</td></tr>
<tr><td>Zoom in / out</td><td>Scroll wheel on the main image</td></tr>
<tr><td>Pan while zoomed</td><td>Click and drag</td></tr>
<tr><td>Select photo for batch editing</td><td>Ctrl+click (or Cmd+click) a thumbnail</td></tr>
<tr><td>Select a range of photos</td><td>Shift+click a thumbnail</td></tr>
<tr><td>Close any panel or dialog</td><td>Escape</td></tr>
</table>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="formats">
<h2>16. Supported File Formats</h2>
<table>
<tr><th>Format</th><th>Metadata</th><th>Faces</th><th>Viewable</th><th>Publishable</th></tr>
<tr><td>JPEG (.jpg, .jpeg)</td><td>Yes</td><td>Yes</td><td>Yes</td><td>Yes</td></tr>
<tr><td>PNG (.png)</td><td>Yes</td><td>Yes</td><td>Yes</td><td>Yes</td></tr>
<tr><td>WebP (.webp)</td><td>Yes</td><td>Yes</td><td>Yes</td><td>Yes</td></tr>
<tr><td>TIFF (.tif, .tiff)</td><td>Yes</td><td>Yes</td><td>Yes</td><td>Yes</td></tr>
<tr><td>GIF (.gif)</td><td>&mdash;</td><td>&mdash;</td><td>Yes</td><td>&mdash;</td></tr>
<tr><td>BMP (.bmp)</td><td>&mdash;</td><td>Yes</td><td>Yes</td><td>&mdash;</td></tr>
<tr><td>HEIC / HEIF</td><td>&mdash;</td><td>Yes</td><td>Yes *</td><td>Yes</td></tr>
<tr><td>RAW (.dng, .cr2, .cr3, .nef, .arw, .orf, .rw2, .raf)</td><td>&mdash;</td><td>&mdash;</td><td>&mdash;</td><td>&mdash;</td></tr>
<tr><td>Video (.mp4, .mov, .avi, .wmv, .mpg, .mpeg, .mkv)</td><td>&mdash;</td><td>&mdash;</td><td>&mdash;</td><td>&mdash;</td></tr>
</table>
<p>* HEIC/HEIF files are converted to JPEG on the fly for viewing. RAW and video files are indexed and searchable but not viewable or face-scanned.</p>
<p><strong>Publishable</strong> means LensLedger can write people names, tags, and subjects back into the file&rsquo;s embedded metadata.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

<section class="manual-section" id="advanced">
<h2>17. Advanced Configuration</h2>
<h3>Data directory</h3>
<p>All application data is stored at <code>{html.escape(str(data_root()))}</code> by default.</p>
<table>
<tr><th>Folder</th><th>Contents</th></tr>
<tr><td><code>Libraries\\</code></td><td>Per-library SQLite databases</td></tr>
<tr><td><code>Metadata Backups\\</code></td><td>Pre-publish safety backups</td></tr>
<tr><td><code>Database Backups\\</code></td><td>Verified database backups</td></tr>
<tr><td><code>Review Bin\\</code></td><td>Trashed photos</td></tr>
<tr><td><code>Face Data\\</code></td><td>Face detection data</td></tr>
<tr><td><code>Thumbnails\\</code></td><td>Small copies of photos shown in lists and cards. LensLedger makes them as needed, keeps them under 1 GB, and rebuilds any you delete.</td></tr>
<tr><td><code>Exports\\</code></td><td>Database export ZIPs</td></tr>
<tr><td><code>library-state.json</code></td><td>Library list and current library</td></tr>
<tr><td><code>settings.json</code></td><td>Application settings</td></tr>
<tr><td><code>Logs\\</code></td><td>What LensLedger has done, including real photo paths</td></tr>
</table>
<p>Override the data directory by setting the <code>LENSLEDGER_DATA_DIR</code> environment variable, or by passing <code>--data-dir</code> when starting LensLedger.</p>
<p><code>Logs\\</code> holds <code>LensLedger.log</code>, a record of everything LensLedger has done &mdash; what was started, how far it got, and which files it could not handle. It contains real folder names and photo paths from your computer, so edit it before sending it anywhere.</p>
<h3>Command-line options</h3>
<table>
<tr><th>Option</th><th>Description</th></tr>
<tr><td><code>--version</code></td><td>Print version and exit</td></tr>
<tr><td><code>--port N</code></td><td>Set the HTTP port (default: 5309)</td></tr>
<tr><td><code>--root PATH</code></td><td>Override the library root path</td></tr>
<tr><td><code>--db PATH</code></td><td>Override the database path</td></tr>
<tr><td><code>--no-open</code></td><td>Don&rsquo;t auto-open the browser on startup</td></tr>
<tr><td><code>--data-dir PATH</code></td><td>Keep settings, safety copies, logs and the library list in this folder instead of the usual one. Use it to try something out without touching your real library or its settings.</td></tr>
</table>
<h3>Updates</h3>
<p>LensLedger checks for updates from GitHub automatically. When a new version is available, an update badge appears in the navigation menu. A banner appears on all pages when the on-disk code is newer than the running server, with a <strong>Restart</strong> button to load the new version.</p>
<p><strong>Start LensLedger.cmd</strong> runs on the newest Python installed on the computer, and on every launch checks the packages listed in <code>requirements.txt</code> (Pillow, the image library LensLedger uses to read photos, and pillow-heif for HEIC photos). Any that is missing, too old or broken is installed or updated before LensLedger starts, so an update that needs a newer package needs nothing done by hand. If the Python found is older than 3.11, the launcher says so and stops. An installation whose packages are all current starts without contacting the network.</p>
<div class="back-to-top"><a href="#top">Back to top</a></div>
</section>

</main>
<script src="{asset_url('js/manual.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def auto_import_page(self):
        settings = load_settings()
        ingest = settings.get("ingest", {})
        default_template = ingest.get("default_template", "{year}/{year}_{month}_{day}")
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Auto-import — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/auto-import.css')}"><link rel="stylesheet" href="{asset_url('css/folder-namer.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token, "ingest": ingest})}><header><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div><h1>Auto-import photos</h1><p>Automatically sort new photos from a camera upload folder into your collection</p></div><span class="spacer"></span><button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="version">v{APP_VERSION}</span></header>
{nav_menu("auto-import", str(self.library_root))}
<main>
<section class="card"><h2>Status</h2>
<div class="status-grid"><div><strong id="statusEnabled">—</strong><span>Pipeline</span></div><div><strong id="statImported">0</strong><span>Imported</span></div><div><strong id="statErrors">0</strong><span>Errors</span></div></div></section>
<section class="card" id="foldersCard"><div class="card-head"><h2>Name your folders</h2><button type="button" id="nameAll" hidden></button></div>
<p id="folderSummary">Loading…</p>
<p class="folder-busy" id="folderBusy" hidden></p>
<div class="folder-list" id="folderList"></div></section>
<section class="card"><h2>Pipeline</h2><p>When enabled, the pipeline periodically checks the source folder for new photos and moves them into the destination folder, sorted by date.</p>
<div class="toggle-row"><label class="toggle-switch"><input type="checkbox" id="ingestEnabled" {"checked" if ingest.get("enabled") else ""}><span class="slider"></span></label><label for="ingestEnabled">Enable auto-import pipeline</label></div>
<div class="field"><label for="ingestSource">Source folder</label><input type="text" id="ingestSource" value="{html.escape(str(ingest.get('source_folder', '')))}" placeholder="e.g. C:\\Users\\you\\Dropbox\\Camera Uploads"><button type="button" class="secondary field-browse" id="browseIngestSource">Browse…</button></div>
<div class="field"><label for="ingestDest">Destination folder</label><input type="text" id="ingestDest" value="{html.escape(str(ingest.get('destination_folder', '')))}" placeholder="e.g. C:\\Users\\you\\Pictures\\Sorted"><button type="button" class="secondary field-browse" id="browseIngestDest">Browse…</button></div>
<div class="field"><label for="ingestInterval">Check interval (minutes)</label><input type="number" id="ingestInterval" min="5" max="1440" value="{int(ingest.get('interval_minutes', 10))}"><span class="hint">How often to check for new photos when the pipeline is enabled. Default: 10</span></div></section>
<section class="card"><h2>Date sorting template</h2><p>Photos are sorted into subfolders based on their capture date (from EXIF data, or file modification date as a fallback). Customise the folder structure using the placeholders below.</p>
<div class="field"><label for="templateInput">Template</label><input type="text" id="templateInput" value="{html.escape(default_template)}"></div>
<div class="template-preview" id="templatePreview"></div>
<div class="placeholder-list"><strong>Available placeholders:</strong><br><code>{{year}}</code> — four-digit year (e.g. 2026)<br><code>{{month}}</code> — two-digit month (01–12)<br><code>{{day}}</code> — two-digit day (01–31)<br><code>{{hour}}</code> — two-digit hour (00–23)<br><code>{{minute}}</code> — two-digit minute (00–59)</div></section>
<section class="card"><h2>Override rules</h2><p>If a photo's filename contains the match text, it goes to the rule's destination instead of the date template. Rules are checked in order; the first match wins. Leave this empty to sort everything by date.</p>
<div class="rule-list" id="ruleList"></div>
<button type="button" class="secondary" id="addRule">Add rule</button></section>
<section class="card"><h2>Activity log</h2><p>Recent pipeline activity — every file processed is logged here.</p>
<div id="logList"><p class="log-empty">Loading…</p></div>
<div class="actions-bar"><button type="button" class="secondary" id="refreshLog">Refresh log</button></div></section>
<div class="actions-bar"><button type="button" class="secondary" id="runNow">Run now</button><button type="button" id="saveConfig">Save configuration</button></div>
</main>
<div class="toast" id="toast"></div>
<script src="{asset_url('js/folder-namer.js')}" defer></script>
<script src="{asset_url('js/auto-import.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def save_ingest_config(self, body):
        config = body.get("config")
        if not isinstance(config, dict):
            raise ValueError("invalid config format")
        settings = load_settings()
        settings["ingest"] = config
        save_settings(settings)
        config = load_settings()["ingest"]
        pipeline = type(self).ingest_pipeline
        if pipeline:
            pipeline.update_config(
                source_folder=str(config.get("source_folder", "")),
                destination_folder=str(config.get("destination_folder", "")),
                rules=config.get("rules", []),
                default_template=str(config.get("default_template", "")),
                interval_minutes=int(config.get("interval_minutes", 10)),
            )
            if config.get("enabled"):
                pipeline.start()
            else:
                pipeline.stop()
        self.send_json({"ok": True})

    def ingest_run_now(self, body):
        pipeline = type(self).ingest_pipeline
        if not pipeline:
            self.send_json({"error": "Pipeline not initialised"})
            return
        if not pipeline._source or not pipeline._destination:
            self.send_json({"error": "Source and destination folders must be configured first"})
            return
        delta = pipeline.run_once()
        self.send_json({"ok": True, "delta": delta})

    def get_settings(self):
        self.send_json(load_settings())

    def save_settings_api(self, body):
        save_settings(validate_settings(body.get("settings")))
        saved = load_settings()
        watch_cfg = saved["watch"]
        watcher = type(self).folder_watcher
        if watcher:
            if watch_cfg.get("enabled"):
                watcher.update_interval(int(watch_cfg["interval_minutes"]))
                watcher.start()
            else:
                watcher.stop()
        ingest_cfg = saved["ingest"]
        pipeline = type(self).ingest_pipeline
        if pipeline:
            pipeline.update_config(
                source_folder=str(ingest_cfg.get("source_folder", "") or pipeline._source or ""),
                destination_folder=str(ingest_cfg.get("destination_folder", "") or pipeline._destination or ""),
                rules=ingest_cfg.get("rules") if ingest_cfg.get("rules") is not None else pipeline._rules,
                default_template=str(ingest_cfg.get("default_template", "") or pipeline._default_template),
                interval_minutes=int(ingest_cfg["interval_minutes"]),
            )
            if ingest_cfg.get("enabled"):
                pipeline.start()
            else:
                pipeline.stop()
        if type(self).tag_writer:
            type(self).tag_writer.wake()
        type(self).sync_browser_link(saved)
        self.send_json({"ok": True})

    @classmethod
    def sync_browser_link(cls, settings):
        """Register or remove the lensledger: link, as the setting says."""
        if not cls.owns_browser_link:
            return
        try:
            browser_link.sync(settings["startup"].get("browser_link") is not False)
        except OSError as exc:
            console_log(f"The browser bookmark link could not be changed: {exc}")

    def watcher_status(self):
        watcher = type(self).folder_watcher
        self.send_json(watcher.status() if watcher else {"enabled": False, "interval_minutes": 30})

    def ingest_status(self):
        pipeline = type(self).ingest_pipeline
        self.send_json(pipeline.status() if pipeline else {"enabled": False, "stats": {}})

    def ingest_log(self):
        from ingest_pipeline import ingest_log_path
        log_path = ingest_log_path()
        entries: list[dict] = []
        if log_path.is_file():
            try:
                with open(log_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            try:
                                entries.append(json.loads(line))
                            except json.JSONDecodeError:
                                pass
            except OSError:
                pass
        self.send_json({"entries": entries[-100:]})

    @classmethod
    def _folder_rename_blockers(cls) -> str:
        """The running work that holds photo paths, in the words the user knows."""
        names = running_cancellable_jobs(cls)
        if face_crop_lock.locked():
            names.append("indexing faces")
        # An automatic scan is still under way between one step and the next.
        if cls.automatic_scan_active.is_set() and not names:
            names.append("an automatic scan")
        return ", ".join(names)

    def ingest_folders(self):
        """The folders Auto-import has filled, with a few photos from each."""
        from ingest_pipeline import ingest_log_path
        records = imported_folders.list_folders(imported_folders.read_log(ingest_log_path()))
        root = Path(self.library_root).resolve()
        catalogued = Path(self.db_path).is_file()
        folders = []
        waiting = {os.path.normcase(path): entry for path, entry in type(self).waiting_renames.items().items()}
        newest = 0
        with self.db() if catalogued else contextlib.nullcontext() as con:
            if con is not None:
                newest = newest_photo_id(con)
            for record in records:
                entry = waiting.get(os.path.normcase(str(record["folder"])))
                folder = record["folder"].resolve()
                relative = folder.relative_to(root).as_posix() if root in folder.parents else ""
                thumbnails: list[int] = []
                if relative and con is not None:
                    thumbnails = [int(row[0]) for row in con.execute(
                        "SELECT id FROM assets WHERE folder=? AND in_review_bin=0 ORDER BY filename LIMIT 12",
                        (relative,),
                    )]
                folders.append({
                    "path": str(record["folder"]), "display": record["display"],
                    "base": record["base"], "description": record["description"],
                    "items": record["items"], "imported_at": record["imported_at"],
                    "library_folder": relative, "thumbnails": thumbnails,
                    # A name entered while busy, and why it could not be applied.
                    "waiting": None if entry is None else str(entry.get("description", "")),
                    "waiting_error": "" if entry is None else str(entry.get("error", "")),
                    # False once a name is saved and on its way.
                    "needs_name": record["needs_name"] and (entry is None or bool(entry.get("error"))),
                })
        self.send_json({"folders": folders, "busy": self._folder_rename_blockers(), "newest_photo": newest})

    @classmethod
    def _libraries_holding(cls, folder: Path) -> list[tuple[Path, Path]]:
        """(root, database) of every library ``folder`` is inside."""
        candidates = [(Path(cls.library_root), Path(cls.db_path))]
        candidates += [
            (Path(item["path"]), None) for item in load_all_known_libraries() if item["accessible"]
        ]
        found: dict[Path, Path] = {}
        for root, database in candidates:
            root = root.resolve()
            if root == folder or folder in root.parents:
                raise ValueError(
                    "That folder is a photo library, or holds one. Move a library with "
                    "Relocate on the Settings page."
                )
            if root in folder.parents and root not in found:
                database = database or library_db_path(root)
                if database.is_file():
                    found[root] = database
        return list(found.items())

    @classmethod
    def try_folder_rename(cls, path: str, description: str) -> tuple[str, bool]:
        """Rename an imported folder unless LensLedger is busy.

        Returns the new name and whether it has been applied. Every other reason
        to refuse is raised, busy or not.
        """
        from ingest_pipeline import ingest_log_path, log_rename
        wanted = os.path.normcase(path)
        pipeline = cls.ingest_pipeline
        # Holding the library lock keeps a scan from starting mid-rename.
        with cls.library_lock, pipeline.files_lock if pipeline else contextlib.nullcontext():
            # Only a folder Auto-import filled can be named here, never an
            # arbitrary path from the request.
            records = imported_folders.list_folders(
                imported_folders.read_log(ingest_log_path()), limit=imported_folders.LIST_LIMIT * 5,
            )
            record = next(
                (item for item in records if os.path.normcase(str(item["folder"])) == wanted), None,
            )
            if record is None:
                raise imported_folders.FolderGone("That folder is no longer in the list. Reload the page.")
            folder = record["folder"].resolve()
            source = str(load_settings()["ingest"].get("source_folder", "")).strip()
            if source:
                source_path = Path(source).resolve()
                if source_path == folder or folder in source_path.parents:
                    raise ValueError("That folder holds the Auto-import source folder, so it keeps its name.")
            name = imported_folders.folder_name(record["base"], description)
            if name == folder.name:
                return name, True
            imported_folders.check_name_free(folder, name)
            libraries = cls._libraries_holding(folder)
            if cls._folder_rename_blockers() or not cls.photo_file_lock.acquire(blocking=False):
                return name, False
            try:
                imported_folders.rename_folder(folder, name, libraries)
            finally:
                cls.photo_file_lock.release()
            log_rename(record["folder"], record["folder"].with_name(name))
            console_log(f"Auto-import: renamed folder {folder.name} → {name}")
        return name, True

    def ingest_rename_folder(self, body):
        path = str(body.get("path", ""))
        description = imported_folders.clean_description(str(body.get("description", "")))
        waiting = type(self).waiting_renames
        with waiting.lock:
            name, applied = type(self).try_folder_rename(path, description)
            if applied:
                waiting.discard(path)
            else:
                waiting.add(path, description)
        self.send_json({"ok": True, "name": name, "waiting": not applied})

    def ingest_cancel_rename(self, body):
        type(self).waiting_renames.discard(str(body.get("path", "")))
        self.send_json({"ok": True})

    def remove_library(self, body):
        path = str(body.get("path", "")).strip()
        if not path:
            raise ValueError("no path specified")
        resolved = str(Path(path).resolve()).casefold()
        current = str(self.library_root).casefold()
        if resolved == current:
            raise ValueError("cannot remove the active library")
        forget_library(Path(path))
        self.send_json({"ok": True})

    def export_status(self):
        backup_dir = database_backup_root()
        last = None
        if backup_dir.is_dir():
            backups = sorted(backup_dir.glob("*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
            if backups:
                last = dt.datetime.fromtimestamp(backups[0].stat().st_mtime).strftime("%Y-%m-%d %H:%M")
        self.send_json({"last_backup": last})

    def export_database(self, _body):
        import zipfile
        export_dir = data_root() / "Exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_name = f"lensledger-export-{timestamp}.zip"
        zip_path = export_dir / zip_name
        db_path = self.db_path
        face_dir = data_root() / "Face Data"
        manifest = {
            "library_root": str(self.library_root),
            "schema_version": SCHEMA_VERSION,
            "export_date": dt.datetime.now(dt.timezone.utc).isoformat(),
            "app_version": APP_VERSION,
        }
        with self.db() as con:
            manifest["photo_count"] = int(con.execute(
                "SELECT COUNT(*) FROM assets WHERE in_review_bin=0"
            ).fetchone()[0])
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))
            if db_path.is_file():
                backup_path = export_dir / f"_temp_{timestamp}.sqlite3"
                try:
                    import sqlite3 as _sqlite3
                    src_con = _sqlite3.connect(str(db_path))
                    dst_con = _sqlite3.connect(str(backup_path))
                    src_con.backup(dst_con)
                    src_con.close()
                    dst_con.close()
                    zf.write(backup_path, "database.sqlite3")
                finally:
                    backup_path.unlink(missing_ok=True)
            if face_dir.is_dir():
                for fp in face_dir.rglob("*"):
                    if fp.is_file():
                        zf.write(fp, f"FaceData/{fp.relative_to(face_dir)}")
        console_log(f"Export database: written to {zip_path.name} "
                    f"({manifest.get('photo_count', '?')} photos)")
        self.send_json({"ok": True, "path": str(zip_path)})

    def import_database(self, _body):
        import zipfile
        busy = running_cancellable_jobs(type(self))
        if busy:
            raise ValueError(f"wait for {', '.join(busy)} to finish before importing")
        zip_path = choose_file("Choose a LensLedger export file", "ZIP files", "zip")
        if not zip_path:
            raise ValueError("no file selected")
        if not Path(zip_path).is_file():
            raise ValueError("selected file does not exist")
        with SearchHandler.photo_file_lock:
            # Choosing the file can take a while, and a job may have started.
            busy = running_cancellable_jobs(type(self))
            if busy:
                raise ValueError(f"wait for {', '.join(busy)} to finish before importing")
            self._import_database_from(Path(zip_path))

    def _import_database_from(self, zip_path: Path):
        import zipfile
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            if "manifest.json" not in names:
                raise ValueError("not a valid LensLedger export (no manifest.json)")
            manifest = json.loads(zf.read("manifest.json"))
            try:
                schema = int(manifest.get("schema_version", 0))
            except (TypeError, ValueError):
                raise ValueError("not a valid LensLedger export (unreadable schema version)") from None
            if schema > SCHEMA_VERSION:
                raise ValueError(f"this export uses schema version {schema}, but this version of LensLedger only supports up to {SCHEMA_VERSION}")
            # Every face file is checked before anything is replaced, so an
            # export that points outside the Face Data folder changes nothing.
            face_data_root = (data_root() / "Face Data").resolve()
            face_files: list[tuple[str, Path]] = []
            skipped_pickles = 0
            for name in names:
                if name.startswith("FaceData/") and not name.endswith("/"):
                    # A pickle runs code when it is loaded, and one in an export
                    # came from wherever the export did, so it is not imported.
                    if name.lower().endswith((".pkl", ".pickle")):
                        skipped_pickles += 1
                        continue
                    dest = (face_data_root / name[len("FaceData/"):]).resolve()
                    try:
                        dest.relative_to(face_data_root)
                    except ValueError:
                        raise ValueError("this export contains a file outside the Face Data folder and was not imported") from None
                    face_files.append((name, dest))
            saved = ""
            if "database.sqlite3" in names:
                db_dest = self.db_path
                temp_db = db_dest.with_suffix(".import.sqlite3")
                try:
                    with zf.open("database.sqlite3") as src, open(temp_db, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    check_imported_database(temp_db)
                    old_root = manifest.get("library_root", "")
                    new_root = str(self.library_root)
                    if old_root and old_root != new_root:
                        import sqlite3 as _sqlite3
                        con = _sqlite3.connect(str(temp_db))
                        try:
                            con.execute("UPDATE assets SET path=REPLACE(path,?,?)", (old_root, new_root))
                            con.commit()
                        finally:
                            con.close()
                    saved = catalog_backups.keep_current(db_dest, "import")
                    catalog_backups.replace_catalog(db_dest, temp_db)
                    _integrity_answers.clear()
                finally:
                    for leftover in ("", "-wal", "-shm"):
                        temp_db.with_name(temp_db.name + leftover).unlink(missing_ok=True)
            for name, dest in face_files:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(name) as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        console_log(f"Import database: replaced the index from {Path(zip_path).name} "
                    f"({manifest.get('photo_count', '?')} photos)")
        message = f"Imported from {Path(zip_path).name} ({manifest.get('photo_count', '?')} photos)"
        if saved:
            message += f". The database it replaced was backed up as {saved}"
        if skipped_pickles:
            message += f"; {skipped_pickles} pickle file{'' if skipped_pickles == 1 else 's'} were not imported"
        self.send_json({"ok": True, "message": message})

    def database_backups(self):
        self.send_json({"backups": catalog_backups.listing(Path(self.db_path), Path(self.library_root))})

    def restore_database_backup(self, body):
        name = str(body.get("name", ""))
        with SearchHandler.photo_file_lock:
            busy = running_cancellable_jobs(type(self))
            if busy:
                raise ValueError(f"wait for {', '.join(busy)} to finish before restoring")
            database = Path(self.db_path)
            offered = {item["name"] for item in catalog_backups.listing(database, Path(self.library_root))}
            if name not in offered:
                raise ValueError("that backup is no longer available")
            source = database_backup_root() / name
            saved = catalog_backups.keep_current(database, "restore", spare=source)
            catalog_backups.replace_catalog(database, source)
            _integrity_answers.clear()
        console_log(f"Restore a database backup: restored {name}")
        message = f"Restored the backup {name}"
        if saved:
            message += f". The database it replaced was backed up as {saved}"
        self.send_json({"ok": True, "message": message})

    def parse_photo_query(self, params):
        """Parse q/date/scope/person/sort/page params into validated values,
        applying the same defaults the full page and the pagination API
        both need."""
        query = params.get("q", [""])[0].strip()
        selected_date = params.get("date", [""])[0]
        scope = params.get("scope", ["all"])[0]
        requested_person = params.get("person", [""])[0]
        person_id = int(requested_person) if requested_person.isdecimal() else None
        if scope not in {"image", "context", "people", "semantic", "duplicates", "similar", "untagged", "all"}:
            scope = "image"
        default_sort = "relevance" if (query and scope == "all") else ("oldest" if selected_date else "newest")
        sort = params.get("sort", [default_sort])[0]
        if sort not in {"newest", "oldest", "name", "relevance"}:
            sort = default_sort
        try:
            page_number = max(1, int(params.get("page", ["1"])[0]))
        except ValueError:
            page_number = 1
        near = params.get("near", [""])[0]
        try:
            near_lat_str, near_lon_str = near.split(",", 1)
            near_point = (round(float(near_lat_str), 1), round(float(near_lon_str), 1))
        except ValueError:
            near_point = None
        requested_rating = params.get("rating", [""])[0]
        min_rating = int(requested_rating) if requested_rating in {"1", "2", "3", "4", "5"} else 0
        return query, selected_date, scope, person_id, sort, page_number, near_point, min_rating

    def fetch_matching_photos(self, con, query, selected_date, scope, person_id, sort, page_number, near_point=None,
                              min_rating=0, filters=None, meaning=None):
        """Fetch one page of matching photos for the image/context/all/
        semantic scopes, or a specific person's confirmed photos.

        Shared by the full page render and the JSON pagination endpoint the
        filmstrip calls while scrolling, so paging can never silently drift
        out of sync with what the initial page showed. (The people-gallery
        listing -- scope='people' with no person selected -- returns person
        cards rather than photos and is handled separately by the caller.)

        Returns (items, total, corrected_selected_date): an unparsable date
        is dropped rather than rejected outright, same as the full page.

        Meaning search lists only strong matches unless ``meaning["rest"]`` is
        set, and reports in ``meaning`` how many are strong and how many are
        left out.
        """
        clauses = ["a.in_review_bin=0"]
        values: list[object] = []
        rating_clauses, rating_values = rating_place_filters(min_rating, near_point)
        clauses.extend(rating_clauses)
        values.extend(rating_values)
        filter_sql, filter_values = filter_clauses(filters)
        clauses.extend(filter_sql)
        values.extend(filter_values)
        if scope == "people" and person_id:
            clauses.append("""EXISTS (
                SELECT 1 FROM asset_people ap
                WHERE ap.asset_id=a.id AND ap.person_id=? AND ap.state='confirmed'
            )""")
            values.append(person_id)
        if selected_date:
            try:
                dt.date.fromisoformat(selected_date)
                clauses.append("a.capture_date=?")
                values.append(selected_date)
            except ValueError:
                selected_date = ""
        tokens = TOKEN_RE.findall(query)
        # scope=='all' with a query is handled separately by
        # search_everything_scope() below: FTS5 refuses to compute rank (or
        # even just evaluate MATCH) once it sits inside an OR with anything
        # else in the same WHERE, which a naive `search_fts MATCH ? OR
        # EXISTS(person match)` clause here would do. `clauses`/`values`
        # stay as only the base filters (review-bin state, selected date)
        # for that case, and search_everything_scope builds its own
        # MATCH/EXISTS queries independently.
        if scope == "untagged":
            clauses.append(UNTAGGED_CLAUSE)
            for token in tokens:
                pattern = like_pattern(token)
                clauses.append("(a.filename LIKE ? ESCAPE '\\' OR a.folder LIKE ? ESCAPE '\\')")
                values.extend([pattern, pattern])
        elif tokens and scope not in {"all", "people", "semantic", "duplicates", "similar"}:
            sources = ("('subject','asset_rule','embedded_xmp','embedded_people','person','semantic_auto')"
                       if scope == "image" else "('folder_rule')")
            for token in tokens:
                pattern = like_pattern(token)
                tag_clause = f"""EXISTS (
                    SELECT 1 FROM asset_tags at JOIN tags t ON t.id=at.tag_id
                    WHERE at.asset_id=a.id AND at.source IN {sources} AND t.name LIKE ? ESCAPE '\\'
                      AND NOT EXISTS (
                          SELECT 1 FROM asset_tag_exclusions e
                          WHERE e.relative_path=a.relative_path AND e.tag=t.name
                      )
                )"""
                if scope == "image":
                    clauses.append(f"({tag_clause} OR EXISTS (SELECT 1 FROM text_data x WHERE x.asset_id=a.id AND (x.ocr_text LIKE ? ESCAPE '\\' OR x.caption LIKE ? ESCAPE '\\')))")
                    values.extend([pattern, pattern, pattern])
                else:
                    clauses.append(f"({tag_clause} OR a.folder LIKE ? ESCAPE '\\')")
                    values.extend([pattern, pattern])

        base_where = " AND ".join(clauses)
        where = "WHERE " + base_where
        order = {
            "newest": "a.capture_date DESC, a.relative_path DESC",
            "oldest": "a.capture_date ASC, a.relative_path ASC",
            "name": "a.filename COLLATE NOCASE ASC, a.relative_path ASC",
        }.get(sort, "a.capture_date DESC, a.relative_path DESC")

        if scope == "semantic":
            if not query:
                return [], 0, selected_date
            meaning = {} if meaning is None else meaning
            coverage = semantic_status(type(self).db_path)
            chosen_people = filters.people if filters else []
            encoder = semantic_search_encoder(str(coverage["model"])) if chosen_people else None
            # Rank every indexed photo, keep those that pass the date, rating,
            # person and other filters, put the strong matches first, then page.
            everything = semantic_search(type(self).db_path, query, max(int(coverage["indexed"]), 1), 0,
                                         encoder=encoder)
            passing = keep_matching_ids(con, [asset_id for asset_id, _score in everything], base_where, values)
            kept = [(asset_id, score) for asset_id, score in everything if asset_id in passing]
            strong = semantic_strong(type(self).db_path, query, kept, encoder=encoder, person_ids=chosen_people)
            if chosen_people:
                # With people chosen, a photo also scores by how well their
                # faces match (a beard, a bald head), not only the whole frame.
                kept = semantic_blend_person_faces(type(self).db_path, query, kept, chosen_people,
                                                   encoder=encoder)
            best = [asset_id for asset_id, _score in kept if asset_id in strong]
            rest = [asset_id for asset_id, _score in kept if asset_id not in strong]
            narrowed = best + rest if meaning.get("rest") else best
            meaning.update(strong=len(best), hidden=len(best) + len(rest) - len(narrowed))
            total = len(narrowed)
            ranked_ids = narrowed[(page_number - 1) * PAGE_SIZE:page_number * PAGE_SIZE]
            items: list[dict] = []
            if ranked_ids:
                placeholders = ",".join("?" for _ in ranked_ids)
                found = con.execute(
                    f"""SELECT id,filename,folder,capture_date,media_type FROM assets
                        WHERE in_review_bin=0 AND id IN ({placeholders})""",
                    ranked_ids,
                ).fetchall()
                by_id = {int(row["id"]): dict(row) for row in found}
                items = [by_id[asset_id] for asset_id in ranked_ids if asset_id in by_id]
            return attach_ratings(con, items), total, selected_date

        if scope in {"duplicates", "similar"}:
            # Grouped, not sorted: each set of copies sits together in the
            # filmstrip so the extras can be selected and binned.
            finder = find_exact_duplicate_groups if scope == "duplicates" else find_similar_groups
            flat = []
            for number, group in enumerate(cached_groups(con, scope, finder, base_where, values, tokens), 1):
                for position, item in enumerate(group, 1):
                    # The filmstrip draws a divider where "set" changes. The
                    # number runs over the whole list, not the page, so a set
                    # split across a page boundary keeps one number.
                    flat.append({**item, "set": number, "set_pos": position, "set_size": len(group)})
            start = (page_number - 1) * PAGE_SIZE
            return attach_ratings(con, flat[start:start + PAGE_SIZE]), len(flat), selected_date

        if scope == "all" and tokens:
            items, total = search_everything_scope(con, base_where, values, tokens, query, sort, order, page_number)
            return attach_ratings(con, items), total, selected_date

        total = int(con.execute(
            f"SELECT COUNT(*) FROM search_fts JOIN assets a ON a.id=search_fts.asset_id {where}", values
        ).fetchone()[0])
        rows = con.execute(
            f"""SELECT a.id,a.filename,a.folder,a.capture_date,a.media_type
                FROM search_fts JOIN assets a ON a.id=search_fts.asset_id
                {where} ORDER BY {order} LIMIT ? OFFSET ?""",
            values + [PAGE_SIZE, (page_number - 1) * PAGE_SIZE],
        ).fetchall()
        return attach_ratings(con, [dict(row) for row in rows]), total, selected_date

    def collections_api(self):
        with self.db() as con:
            self.send_json({"collections": list_collections(con)})

    def save_collection_api(self, body):
        with self.db() as con:
            collection_id, replaced = save_collection(con, body.get("name", ""), body.get("query", ""))
        self.send_json({"ok": True, "id": collection_id, "replaced": replaced})

    def delete_collection_api(self, body):
        with self.db() as con:
            removed = delete_collection(con, int(body["id"]))
        self.send_json({"ok": removed})

    def library_items_api(self, params):
        """JSON pagination endpoint: the filmstrip calls this while
        scrolling to fetch additional pages after the first, which is
        rendered directly into the full page."""
        query, selected_date, scope, person_id, sort, page_number, near_point, min_rating = self.parse_photo_query(params)
        filters = parse_filters(params)
        if scope == "people" and not person_id:
            return self.send_json({"error": "this scope has no photo pages to fetch"}, 400)
        meaning = {"rest": params.get("rest", [""])[0] == "1"}
        try:
            with self.db() as con:
                if scope == "people" and person_id:
                    exists = con.execute("SELECT 1 FROM people WHERE id=?", (person_id,)).fetchone()
                    if not exists:
                        raise ValueError("That person is no longer available")
                items, total, selected_date = self.fetch_matching_photos(
                    con, query, selected_date, scope, person_id, sort, page_number, near_point, min_rating,
                    filters, meaning,
                )
        except (sqlite3.Error, RuntimeError, ValueError) as exc:
            return self.send_json({"error": str(exc)}, 400)
        has_more = page_number * PAGE_SIZE < total
        self.send_json({"items": items, "total": total, "page": page_number, "has_more": has_more})

    def viewer_page(self, params):
        if params.get("fresh"):
            return self.onboarding_page()
        override = type(self).dev_override
        if override == "onboarding":
            return self.onboarding_page()
        if override == "reconnection":
            return self.reconnection_page()
        if override == "picker":
            return self.library_picker_page()
        if not self.library_is_chosen():
            # Opening the database would create a .LensLedger folder in the
            # guessed default (Pictures, or the home folder) before anyone
            # agreed to index it.
            return self.onboarding_page()
        with self.db() as con:
            asset_count = int(con.execute("SELECT COUNT(*) FROM assets WHERE in_review_bin=0").fetchone()[0])
        if asset_count == 0:
            known = load_all_known_libraries()
            if known:
                return self.reconnection_page()
            return self.onboarding_page()
        has_params = any(params.get(k) for k in (
            "q", "scope", "sort", "person", "date", "rating", "from", "to", "people", "kind", "camera",
            "shape", "gps", "folder"))
        if not has_params and get_setting("startup", "show_library_picker", default=False):
            known = load_all_known_libraries()
            accessible = [lib for lib in known if lib["accessible"]]
            if len(accessible) > 1:
                return self.library_picker_page()
        query, selected_date, scope, person_id, sort, page_number, near_point, min_rating = self.parse_photo_query(params)
        filters = parse_filters(params)
        meaning = {"rest": params.get("rest", [""])[0] == "1", "strong": 0, "hidden": 0}

        error = ""
        rows: list[dict] = []
        people_cards = []
        people_directory = []
        all_groups: list[dict] = []
        selected_person_name = ""
        selected_person_stats: dict[str, int] = {}
        total = 0
        trash_count = 0
        unidentified_faces_count = 0
        untagged_count = 0
        newest_photo = 0
        filter_people: list[dict] = []
        collection_count = 0
        years_in_library: list[tuple[int, int]] = []
        try:
            with self.db() as con:
                newest_photo = newest_photo_id(con)
                untagged_count = count_untagged(con)
                years_in_library = year_counts(con)
                filter_people = [dict(row) for row in con.execute(
                    "SELECT id,name FROM people ORDER BY name COLLATE NOCASE")]
                collection_count = int(con.execute("SELECT COUNT(*) FROM saved_searches").fetchone()[0])
                trash_count = int(con.execute(
                    "SELECT COUNT(*) FROM review_bin WHERE restored_at IS NULL"
                ).fetchone()[0])
                unidentified_faces_count = int(con.execute(
                    """SELECT COUNT(*) FROM face_embeddings f JOIN assets a ON a.id=f.asset_id
                       WHERE f.ignored_at IS NULL AND f.unknown_at IS NULL AND f.skipped_at IS NULL
                         AND f.person_id IS NULL
                         AND a.in_review_bin=0
                         AND f.box_left IS NOT NULL AND f.box_top IS NOT NULL
                         AND f.box_right IS NOT NULL AND f.box_bottom IS NOT NULL"""
                ).fetchone()[0])
                if scope == "people" and not person_id:
                    people_query = like_pattern(query)
                    people_rows = con.execute(
                        """SELECT p.id,p.name,
                               (SELECT COUNT(*) FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                                WHERE ap.person_id=p.id AND ap.state='confirmed' AND a.in_review_bin=0) confirmed_count,
                               (SELECT COUNT(*) FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                                WHERE ap.person_id=p.id AND ap.state='suggested' AND a.in_review_bin=0) suggested_count,
                               COALESCE(
                                 p.card_asset_id,
                                 (SELECT ap.asset_id FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                                  WHERE ap.person_id=p.id AND ap.state='confirmed' AND a.in_review_bin=0 AND a.media_type='image'
                                  ORDER BY a.capture_date DESC,a.id DESC LIMIT 1),
                                 (SELECT ap.asset_id FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                                  WHERE ap.person_id=p.id AND ap.state='suggested' AND a.in_review_bin=0 AND a.media_type='image'
                                  ORDER BY ap.confidence DESC,a.id DESC LIMIT 1)
                               ) representative_id,
                               COALESCE(
                                 (SELECT CASE WHEN COUNT(*)>0 THEN ROUND(SUM(CASE WHEN pra.action='confirmed' THEN 1 ELSE 0 END)*100.0/COUNT(*))
                                  ELSE NULL END FROM people_review_actions pra
                                  WHERE pra.person_id=p.id AND pra.undone_at IS NULL), -1) accuracy_pct
                            FROM people p
                            WHERE ?='' OR p.name LIKE ? ESCAPE '\\' OR EXISTS (
                                SELECT 1 FROM person_aliases pa WHERE pa.person_id=p.id AND pa.alias LIKE ? ESCAPE '\\'
                            ) OR EXISTS (
                                SELECT 1 FROM person_group_members pgm JOIN person_groups pg ON pg.id=pgm.group_id
                                WHERE pgm.person_id=p.id AND pg.name LIKE ? ESCAPE '\\'
                            ) ORDER BY p.name COLLATE NOCASE""",
                        (query, people_query, people_query, people_query),
                    ).fetchall()
                    for person in people_rows:
                        aliases = [row[0] for row in con.execute(
                            "SELECT alias FROM person_aliases WHERE person_id=? ORDER BY alias COLLATE NOCASE",
                            (person["id"],),
                        )]
                        groups = [row[0] for row in con.execute(
                            """SELECT pg.name FROM person_groups pg
                               JOIN person_group_members pgm ON pg.id=pgm.group_id
                               WHERE pgm.person_id=? ORDER BY pg.name COLLATE NOCASE""",
                            (person["id"],),
                        )]
                        people_cards.append(dict(person) | {"aliases": aliases, "groups": groups})
                    directory_rows = con.execute(
                        """SELECT p.id,p.name,
                               (SELECT COUNT(*) FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                                WHERE ap.person_id=p.id AND ap.state='confirmed' AND a.in_review_bin=0) confirmed_count,
                               (SELECT COUNT(*) FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                                WHERE ap.person_id=p.id AND ap.state='suggested' AND a.in_review_bin=0) suggested_count
                            FROM people p ORDER BY p.name COLLATE NOCASE"""
                    ).fetchall()
                    people_directory = [dict(row) for row in directory_rows]
                    all_groups = [dict(row) for row in con.execute(
                        """SELECT pg.id, pg.name, COUNT(pgm.person_id) member_count
                           FROM person_groups pg
                           LEFT JOIN person_group_members pgm ON pg.id=pgm.group_id
                           GROUP BY pg.id ORDER BY pg.name COLLATE NOCASE"""
                    ).fetchall()]
                    total = len(people_cards)
                else:
                    if scope == "people" and person_id:
                        person_row = con.execute(
                            """SELECT p.name,
                                      (SELECT COUNT(*) FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                                       WHERE ap.person_id=p.id AND ap.state='confirmed' AND a.in_review_bin=0) confirmed_count,
                                      (SELECT COUNT(*) FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                                       WHERE ap.person_id=p.id AND ap.state='suggested' AND a.in_review_bin=0) suggested_count,
                                      (SELECT COUNT(*) FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                                       JOIN face_embeddings f ON f.id=ap.face_id
                                       WHERE ap.person_id=p.id AND ap.state='confirmed' AND a.in_review_bin=0
                                         AND f.box_left IS NOT NULL AND f.box_top IS NOT NULL
                                         AND f.box_right IS NOT NULL AND f.box_bottom IS NOT NULL) localized_count
                               FROM people p WHERE p.id=?""",
                            (person_id,),
                        ).fetchone()
                        if not person_row:
                            person_id = None
                            raise ValueError("That person is no longer available")
                        selected_person_name = str(person_row["name"])
                        selected_person_stats = {
                            key: int(person_row[key]) for key in (
                                "confirmed_count", "suggested_count", "localized_count"
                            )
                        }
                    rows, total, selected_date = self.fetch_matching_photos(
                        con, query, selected_date, scope, person_id, sort, page_number, near_point, min_rating,
                        filters, meaning,
                    )
        except (sqlite3.Error, RuntimeError, ValueError) as exc:
            error = str(exc)

        items = rows
        requested_id = params.get("selected", [""])[0]
        selected_id = int(requested_id) if requested_id.isdecimal() and any(int(x["id"]) == int(requested_id) for x in items) else (int(items[0]["id"]) if items else None)
        first = (page_number - 1) * PAGE_SIZE + 1 if total else 0
        last = min(page_number * PAGE_SIZE, total)
        if scope == "people" and not person_id:
            view_label = "People"
        elif scope == "people" and selected_person_name:
            view_label = f"Photos of {selected_person_name}"
        elif scope == "semantic":
            view_label = f'Meaning: “{query}”' if query else "Meaning search"
        elif scope == "duplicates":
            view_label = f'Exact duplicates: “{query}”' if query else "Exact duplicates"
        elif scope == "similar":
            view_label = f'Similar photos: “{query}”' if query else "Similar photos"
        elif scope == "untagged":
            view_label = f'Photos that need tags: “{query}”' if query else "Photos that need tags"
        elif query:
            view_label = f'Search: “{query}”'
        elif selected_date:
            view_label = selected_date
        elif near_point:
            view_label = "Photos near this location"
        elif filters.spot:
            view_label = "Photos at this place"
        else:
            view_label = {
                "newest": "Newest photos",
                "oldest": "Oldest photos",
                "name": "Filename order",
            }.get(sort, "Photos")
        if min_rating and not (scope == "people" and not person_id):
            view_label += f" rated {'★' * min_rating}{'+' if min_rating < 5 else ''}"
        summary = (
            f"{view_label} • {total:,}" if scope == "people" and not person_id
            else f"{view_label} • No strong matches" if not total and meaning["hidden"]
            else f"{view_label} • No matches" if not total
            else f"{view_label} • {first:,}–{last:,} of {total:,}"
                 f"{(' strong match' + ('' if total == 1 else 'es')) if meaning['hidden'] else ''}"
        )
        has_more = last < total

        search_scopes = (
            ("all", "Everything", "Searches every source at once"),
            ("image", "Photo contents", "Subjects, objects, people, and text found in the picture"),
            ("context", "Folder &amp; event", "Tags taken from folder names, such as Birthday or Vacation 2019"),
            ("semantic", "Meaning (AI)", "Describe what a photo looks like, such as sunset over water. Needs the one-time model install on the Scan page"),
        )
        special_views = (
            ("people", "People"), ("duplicates", "Exact duplicates"),
            ("similar", "Similar photos"), ("untagged", "Needs tags"),
        )
        scope_pills = "".join(
            f'<button type="button" class="scope-pill{" active" if scope == value else ""}" role="radio" '
            f'aria-checked="{"true" if scope == value else "false"}" data-scope="{value}" '
            f'title="{html.escape(hint, quote=True)}">{label}</button>'
            for value, label, hint in search_scopes
        )
        special_view_options = '<option value="">Special views…</option>' + "".join(
            f'<option value="{value}"{" selected" if scope == value else ""}>{label}</option>'
            for value, label in special_views
        )
        sort_options = "".join(
            f'<option value="{value}"{" selected" if sort == value else ""}>{label}</option>'
            for value, label in (
                ("relevance", "Best match"), ("oldest", "Oldest first"),
                ("newest", "Newest first"), ("name", "Filename A–Z"),
            )
            if value != "relevance" or (query and scope == "all")
        )
        year_field_html = (
            '<label class="year-field">Year<select id="yearPicker" aria-label="Year">'
            '<option value="">All years</option>'
            + "".join(
                f'<option value="{year}"{" selected" if year == selected_year(filters) else ""}>{year} ({count:,})</option>'
                for year, count in years_in_library
            )
            + "</select></label>"
            if years_in_library and not (scope == "people" and not person_id) else ""
        )
        rating_options = "".join(
            f'<option value="{value}"{" selected" if min_rating == value else ""}>{label}</option>'
            for value, label in (
                (0, "Any rating"), (1, "★ 1+"), (2, "★★ 2+"), (3, "★★★ 3+"),
                (4, "★★★★ 4+"), (5, "★★★★★ only"),
            )
        )
        star_buttons = "".join(
            f'<button type="button" class="star" role="radio" aria-checked="false" data-rating="{n}" '
            f'aria-label="{n} star{"s" if n > 1 else ""}" title="{n} star{"s" if n > 1 else ""} (press {n})">★</button>'
            for n in range(1, 6)
        )
        gallery_mode = scope == "people" and not person_id
        needs_tags_link = (
            f'<a class="needs-tags" href="/?scope=untagged">{untagged_count:,} need{"s" if untagged_count == 1 else ""} tags</a>'
            if untagged_count and scope != "untagged" else ""
        )
        keep_best_button = (
            '<button type="button" class="secondary" id="keepBest" '
            'title="Keep one photo of each set and move the identical copies to the Review Bin">Keep best copies</button>'
            if scope == "duplicates" and items else ""
        )
        stage_empty_text = (
            "Choose a photo from the filmstrip" if items else
            "No photo in this library is stored more than once" if scope == "duplicates" and not query else
            "No photos in this library look alike" if scope == "similar" and not query else
            "Every photo in this library has tags" if scope == "untagged" and not query else
            "No strong matches for this search" if meaning["hidden"] else
            "No photos match this search"
        )
        gallery_cards = []
        for person in people_cards:
            aliases = person["aliases"]
            groups = person.get("groups", [])
            alias_text = ", ".join(aliases) if aliases else "No alternate names yet"
            picture = (
                f'<img src="/thumb?id={int(person["representative_id"])}" alt="Representative photo of {html.escape(person["name"], quote=True)}">'
                if person["representative_id"] else '<div class="person-placeholder">👤</div>'
            )
            person_url = "/?" + urllib.parse.urlencode({"scope": "people", "person": person["id"], "sort": "newest"})
            accuracy = int(person.get("accuracy_pct", -1))
            accuracy_html = f' · {accuracy}% accuracy' if accuracy >= 0 else ''
            group_badges = "".join(
                f'<span class="group-badge">{html.escape(g)}</span>' for g in groups
            )
            group_html = f'<div class="person-groups">{group_badges}</div>' if group_badges else ""
            gallery_cards.append(
                f'<article class="person-card"><a href="{person_url}">{picture}'
                f'<div class="person-card-info"><strong>{html.escape(person["name"])}</strong>'
                f'<small>{int(person["confirmed_count"]):,} confirmed photo{"s" if int(person["confirmed_count"]) != 1 else ""}'
                f'{accuracy_html}'
                f' · {int(person["suggested_count"]):,} to review</small>'
                f'<span>{html.escape(alias_text)}</span>{group_html}</div></a>'
                f'<button type="button" class="edit-aliases" data-person-id="{int(person["id"])}" '
                f'data-person-name="{html.escape(person["name"], quote=True)}" '
                f'data-aliases="{html.escape(json.dumps(aliases), quote=True)}" '
                f'data-groups="{html.escape(json.dumps(groups), quote=True)}">Edit name</button>'
                f'<button type="button" class="change-card-photo" data-person-id="{int(person["id"])}" '
                f'data-person-name="{html.escape(person["name"], quote=True)}">Change photo</button></article>'
            )
        active_letters = {card["name"][0].upper() for card in people_cards if card["name"]} if people_cards else set()
        alpha_letters = "".join(
            f'<a href="#letter-{letter}" data-letter="{letter}" class="alpha-link">{letter}</a>'
            if letter in active_letters
            else f'<span class="alpha-link disabled">{letter}</span>'
            for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        )
        group_filter_options = (
            '<option value="">All groups</option>'
            + "".join(
                f'<option value="{html.escape(g["name"], quote=True)}">'
                f'{html.escape(g["name"])} ({g["member_count"]})</option>'
                for g in all_groups
            )
        )
        group_filter_html = (
            f'<select id="groupFilter" class="group-filter">{group_filter_options}</select>'
            if all_groups else ""
        )
        alpha_bar = (
            f'<nav class="alpha-bar" aria-label="Jump to letter">'
            f'<div class="alpha-letters">{alpha_letters}</div>'
            f'<div class="alpha-actions">'
            f'<span>{len(people_cards):,} {"person" if len(people_cards) == 1 else "people"}</span>'
            f'{group_filter_html}'
            f'<a href="/people/groups" class="button secondary gm-back-link">Manage groups</a>'
            f'<button type="button" class="secondary" id="mergePeopleGallery"'
            f'{" disabled" if len(people_directory) < 2 else ""}>Merge people</button>'
            f'<button type="button" class="secondary" id="findDuplicatesGallery"'
            f'{" disabled" if len(people_directory) < 2 else ""}>Find duplicates</button>'
            f'<button type="button" id="reviewPeopleGallery">Tag faces ({unidentified_faces_count:,})</button>'
            f'</div></nav>'
        )
        lettered_cards = []
        current_letter = ""
        for card_index, card_html in enumerate(gallery_cards):
            name = people_cards[card_index]["name"] if card_index < len(people_cards) else ""
            first = name[0].upper() if name else ""
            if first and first != current_letter:
                current_letter = first
                lettered_cards.append(
                    f'<h3 class="letter-header" id="letter-{current_letter}">'
                    f'<span class="letter-char">{current_letter}</span>'
                    f'<img class="film-strip" src="{asset_url("img/filmstrip.png")}" alt="" aria-hidden="true"></h3>'
                )
            lettered_cards.append(card_html)
        people_gallery_html = (
            '<main class="people-browser">'
            + alpha_bar
            + '<section class="people-grid">'
            + ("".join(lettered_cards) if lettered_cards else '<p class="people-empty">No people match that name.</p>')
            + f'</section><script src="{asset_url("js/alpha-bar.js")}"></script></main>'
        ) if gallery_mode else ""
        people_result_bar = ""
        if scope == "people" and person_id:
            confirmed = selected_person_stats.get("confirmed_count", 0)
            suggested = selected_person_stats.get("suggested_count", 0)
            localized = selected_person_stats.get("localized_count", 0)
            people_result_bar = (
                f'<div class="people-result-bar"><a href="/?scope=people">← People Index</a>'
                f'<strong>{html.escape(selected_person_name)}</strong>'
                f'<span>{confirmed:,} confirmed photo{"s" if confirmed != 1 else ""}</span>'
                + (f'<span>{localized:,} exact face box{"es" if localized != 1 else ""}</span>' if localized else "")
                + (f'<a class="button secondary" href="/people/review?person={person_id}">Review {suggested:,} possible match{"es" if suggested != 1 else ""}</a>' if suggested else "")
                + f'<button type="button" class="secondary" id="setCardPhoto">Set as card photo</button>'
                + '</div>'
            )
        person_hidden = f'<input type="hidden" name="person" value="{person_id}">' if person_id else ""
        spot_hidden = f'<input type="hidden" name="spot" value="{html.escape(filters.spot)}">' if filters.spot else ""
        results_mode = not gallery_mode and not params.get("selected", [""])[0].isdecimal()
        body_class = "people-gallery-mode" if gallery_mode else ("results-mode" if results_mode else "")
        filmstrip_class = "filmstrip exact-duplicates" if scope == "duplicates" else "filmstrip"
        people_names = {int(person["id"]): str(person["name"]) for person in filter_people}
        kept_pairs = [(key, value) for key, values in params.items() for value in values
                      if key not in ("page", "selected")]

        def url_without(*dropped_keys, keep_people=()):
            pairs = [(key, value) for key, value in kept_pairs if key not in dropped_keys]
            pairs += [("people", str(person)) for person in keep_people]
            return "/?" + urllib.parse.urlencode(pairs) if pairs else "/"

        filter_chips = []
        if selected_date:
            filter_chips.append((f"On {selected_date}", url_without("date")))
        if min_rating:
            filter_chips.append((f"Rated {'★' * min_rating}{'+' if min_rating < 5 else ''}", url_without("rating")))
        chosen_year = selected_year(filters)
        if chosen_year:
            filter_chips.append((f"Year {chosen_year}", url_without("from", "to")))
        else:
            if filters.from_date:
                filter_chips.append((f"From {filters.from_date}", url_without("from")))
            if filters.to_date:
                filter_chips.append((f"To {filters.to_date}", url_without("to")))
        for person in filters.people:
            remaining = [other for other in filters.people if other != person]
            filter_chips.append((people_names.get(person, "Unknown person"),
                                 url_without("people", keep_people=remaining)))
        if filters.kind:
            filter_chips.append((KINDS[filters.kind], url_without("kind")))
        if filters.shape:
            filter_chips.append((SHAPES[filters.shape], url_without("shape")))
        if filters.gps:
            filter_chips.append((LOCATIONS[filters.gps], url_without("gps")))
        if filters.camera:
            filter_chips.append((f"Camera: {filters.camera}", url_without("camera")))
        if filters.folder:
            filter_chips.append((f"Folder: {filters.folder}", url_without("folder")))
        if filters.spot:
            filter_chips.append(("Place on the map", url_without("spot")))
        filter_chips_html = (
            '<div class="filter-chips" id="filterChips">'
            + "".join(
                f'<a class="filter-chip" href="{html.escape(link, quote=True)}" '
                f'title="Remove this filter">{html.escape(label)} <span aria-hidden="true">×</span></a>'
                for label, link in filter_chips
            )
            + '<button type="button" class="secondary" id="saveCollection">Save as collection…</button></div>'
            if filter_chips and not gallery_mode else ""
        )
        # Filled in by the page when an imported folder is waiting for a name.
        folder_notice_html = "" if gallery_mode else (
            '<div class="folder-notice" id="folderNotice" role="status" hidden>'
            '<div class="folder-notice-photos" id="folderNoticePhotos"></div>'
            '<span class="folder-notice-text" id="folderNoticeText"></span>'
            '<button type="button" id="folderNoticeName">Name folders</button>'
            '<button type="button" class="secondary" id="folderNoticeLater" '
            'title="Hide this until auto-import fills another folder">Not now</button></div>'
        )

        def choice(name, label, options, current):
            return (
                f'<label>{label}<select name="{name}"><option value="">Any</option>'
                + "".join(
                    f'<option value="{value}"{" selected" if current == value else ""}>{html.escape(text)}</option>'
                    for value, text in options.items()
                )
                + "</select></label>"
            )

        people_options = "".join(
            f'<option value="{int(person["id"])}"{" selected" if int(person["id"]) in filters.people else ""}>'
            f'{html.escape(str(person["name"]))}</option>'
            for person in filter_people
        )
        date_field_html = (
            '<div class="date-field"><span class="field-label">Date</span><div class="date-controls">'
            '<button type="button" class="secondary" id="previousDay" aria-label="Previous day">◀</button>'
            f'<button type="button" class="date-trigger" id="dateTrigger">{html.escape(selected_date, quote=True) if selected_date else "Any date"}</button>'
            f'<input type="hidden" name="date" id="datePicker" value="{html.escape(selected_date, quote=True)}">'
            '<button type="button" class="secondary" id="nextDay" aria-label="Next day">▶</button></div>'
            '<div class="date-popover" id="datePopover"><div class="date-popover-head">'
            '<button type="button" class="cal-nav" id="calPrevMonth" aria-label="Previous month">◀</button>'
            '<select id="calMonth" aria-label="Month"></select><select id="calYear" aria-label="Year"></select>'
            '<button type="button" class="cal-nav" id="calNextMonth" aria-label="Next month">▶</button></div>'
            '<div class="date-weekdays"><span>Su</span><span>Mo</span><span>Tu</span><span>We</span><span>Th</span><span>Fr</span><span>Sa</span></div>'
            '<div class="date-days" id="calDays"></div><div class="date-popover-actions">'
            '<button type="button" class="secondary" id="calToday">Today</button>'
            '<button type="button" class="secondary" id="calClear">Clear</button></div></div></div>'
        )
        filter_panel_html = (
            f'<div class="filter-panel" id="filterPanel"{"" if filters.active and not gallery_mode else " hidden"}>'
            + date_field_html
            + f'<label class="rating-field">Rating<select name="rating" id="ratingFilter">{rating_options}</select></label>'
            f'<label>Taken from<input name="from" value="{html.escape(filters.from_date, quote=True)}" placeholder="YYYY-MM-DD" inputmode="numeric" maxlength="10"></label>'
            f'<label>Taken until<input name="to" value="{html.escape(filters.to_date, quote=True)}" placeholder="YYYY-MM-DD" inputmode="numeric" maxlength="10"></label>'
            + (f'<label>People (all of them)<select name="people" multiple size="4">{people_options}</select></label>'
               if people_options else "")
            + choice("kind", "Type", KINDS, filters.kind)
            + choice("shape", "Shape", SHAPES, filters.shape)
            + choice("gps", "Location", LOCATIONS, filters.gps)
            + f'<label>Camera<input name="camera" value="{html.escape(filters.camera, quote=True)}" placeholder="Make or model"></label>'
            f'<label>Folder contains<input name="folder" value="{html.escape(filters.folder, quote=True)}" placeholder="Part of a folder name"></label>'
            + '<div class="filter-actions"><button type="submit" class="filter-apply">Apply filters</button>'
            + (f'<a class="button secondary" href="{html.escape(url_without("date", "rating", "from", "to", "people", "kind", "shape", "gps", "camera", "folder", "spot"), quote=True)}">Clear filters</a>'
               if filter_chips else "")
            + "</div></div>"
        )
        more_filters_label = f"Filters ({len(filter_chips)})" if filter_chips else "Filters"
        filter_controls_html = (
            f'<button type="button" class="secondary" id="moreFilters" aria-expanded="{"true" if filters.active else "false"}" '
            f'aria-controls="filterPanel">{more_filters_label}</button>'
            f'<button type="button" class="secondary" id="openCollections">'
            f'{"Collections (" + str(collection_count) + ")" if collection_count else "Collections"}</button>'
        )
        if gallery_mode:
            filter_controls_html = ""
        search_placeholder = (
            "Filter people by name, alias, or group" if gallery_mode else
            "Try: sunset over water, dog playing in snow" if scope == "semantic" else
            "Folder or file name (optional)" if scope in {"duplicates", "similar", "untagged"} else
            "Try: birthday, beach, John, cake" if scope == "everything" else
            "Subject, person, object, or visible text"
        )
        viewer_hidden_class = " viewer-hidden" if gallery_mode else ""
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{"People Index — " if gallery_mode else ""}{APP_NAME} v{APP_VERSION}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/person-picker.css')}"><link rel="stylesheet" href="{asset_url('css/viewer.css')}"><link rel="stylesheet" href="{asset_url('css/folder-namer.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body class="{body_class}" {bootstrap_attr({
            "items": items, "personDirectory": people_directory, "csrf": self.csrf_token,
            "currentLibrary": str(self.library_root), "viewedPersonId": person_id,
            "selectedId": selected_id, "appVersion": APP_VERSION, "appTagline": APP_TAGLINE,
            "query": {
                "q": query, "date": selected_date, "scope": scope, "sort": sort, "person": person_id,
                "near": f"{near_point[0]},{near_point[1]}" if near_point else "",
                "rating": min_rating,
                "from": filters.from_date, "to": filters.to_date, "people": filters.people,
                "kind": filters.kind, "camera": filters.camera, "shape": filters.shape,
                "gps": filters.gps, "folder": filters.folder, "spot": filters.spot,
            },
            "page": page_number, "hasMore": has_more,
            "meaning": {"strong": meaning["strong"], "hidden": meaning["hidden"]},
            "newestPhoto": newest_photo,
        })}>
<a href="#stage" class="skip-nav">Skip to photos</a>
<header role="banner"><div class="top"><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div class="identity"><h1>{APP_NAME}</h1><div class="tagline">{APP_TAGLINE}</div></div><span class="summary">{html.escape(summary)} <span class="error-inline">{html.escape(error)}</span></span>{needs_tags_link}{keep_best_button}<button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="version">v{APP_VERSION}</span></div>
<form class="toolbar" id="viewerToolbar" role="search">{person_hidden}{spot_hidden}<input type="hidden" name="scope" id="scopePicker" value="{scope}">
<div class="search-row"><label class="search-field"><span class="visually-hidden">Search</span><input type="search" name="q" value="{html.escape(query, quote=True)}" placeholder="{search_placeholder}" autocomplete="off"></label><button class="search-submit">Search</button>{filter_controls_html}</div>
<div class="scope-row"><div class="scope-pills" role="radiogroup" aria-label="Search in">{scope_pills}</div><label class="view-field"><span class="visually-hidden">Special views</span><select id="viewPicker" aria-label="Special views">{special_view_options}</select></label><button type="button" id="selectMode" class="select-mode" aria-pressed="false">Select</button>{year_field_html}<label class="sort-field">Sort<select name="sort" id="sortPicker">{sort_options}</select></label></div>
{filter_panel_html}</form>{filter_chips_html}{folder_notice_html}</header>
{nav_menu("people-directory" if gallery_mode else "home", str(self.library_root))}
{people_gallery_html}{people_result_bar}<main class="viewer{viewer_hidden_class}"><section class="upper"><div class="stage" id="stage"><button type="button" class="secondary back-to-results" id="backToResults">← Back to results</button><div class="empty">{stage_empty_text}</div><button type="button" class="stage-nav" id="previousPhoto" aria-label="Previous photo"><svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4L6 10L12 16"/></svg></button><button type="button" class="stage-nav" id="nextPhoto" aria-label="Next photo"><svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 4L14 10L8 16"/></svg></button><div class="zoom-controls" id="zoomControls"><span class="zoom-level" id="zoomLevel">100%</span><button type="button" class="zoom-reset" id="zoomReset">Reset zoom</button></div><button type="button" class="sidebar-toggle" id="sidebarToggle" aria-label="Show photo details" aria-expanded="false" aria-controls="sidebar">Details</button></div><aside class="sidebar" id="sidebar">
<button type="button" class="sidebar-close" id="sidebarClose">Close details</button>
<div class="photo-head"><div class="photo-head-text"><div class="file-date" id="assetDate"></div><div class="file-name" id="assetName"></div><div class="folder" id="assetFolder"></div></div><button type="button" class="danger trash-button" id="moveToTrash" title="Move this photo to Trash" aria-label="Trash this photo">🗑 Trash</button></div>
<div class="rating-row"><div class="star-rating" id="starRating" role="radiogroup" aria-label="Rating">{star_buttons}</div><button type="button" class="shortcut-hint" id="shortcutHint" title="Keyboard shortcuts">Keys: 1–5 rate · 0 clears · ?</button></div>
<div class="section"><div class="section-title"><h2>Primary subject</h2></div><p class="section-hint">Published as the Title and Headline.</p><div class="chips show-empty" id="subjectChip"></div><div class="row subject-editor"><input id="subjectInput" aria-label="Primary subject" placeholder="Example: Formula 1 race cars"><button id="saveSubject">Save subject</button></div></div>
<div class="section"><div class="section-title"><h2>Photo tags</h2></div><p class="section-hint">Published as Keywords. Separate several with commas.</p><div class="chips show-empty" id="imageTags"></div><div class="row row-spaced"><input id="newTag" aria-label="Tags to add" placeholder="Formula 1, race car, Honda, McLaren"><button id="addTag">Add tags</button></div></div>
<div class="section"><div class="section-title"><h2>People in this photo</h2></div><p class="section-hint">Confirmed people are searchable and published as People Shown.</p><div class="chips show-empty" id="confirmedPeople"></div><div id="suggestionLabel" class="suggestion-label">Face recognition suggestions — confirm or reject</div><div class="chips" id="suggestedPeople"></div><div class="row row-spaced"><div id="personPickerContainer"></div></div></div>
<div class="section"><div class="section-title"><h2>Event / folder tags</h2></div><p class="section-hint">Shared by every photo in this folder, and published as Keywords. Separate several with commas.</p><div class="chips show-empty" id="contextTags"></div><div class="row row-spaced"><input id="newFolderTag" aria-label="Folder tags to add" placeholder="Beach trip, Birthday"><button id="addFolderTag">Add to folder</button></div></div>
<div class="section description-section"><div class="section-title"><h2>Description</h2></div><p class="section-hint">Saved when you click outside the box. Describe what is actually in the photo.</p><div class="chips show-empty" id="descriptionChip"></div><textarea id="publishDescription" aria-label="Photo description" placeholder="Describe what is actually in this photo"></textarea><p class="publish-note" id="publishNote"></p></div>
<details class="metadata-details" id="embeddedMetadata"><summary>Capture details</summary><p class="metadata-note">Read from the photo. Nothing here changes the file.</p><div class="metadata-readout" id="metadataReadout"></div></details>
<div class="section" id="hiddenSection"><div class="section-title"><h2>Hidden tags</h2></div><p class="section-hint">Hidden for this photo only. Select a tag to bring it back.</p><div class="chips" id="hiddenTags"></div></div>
<div class="publish-bar"><p class="publish-hint">{viewer_write_hint()}</p><div class="publish-actions"><button type="button" id="previewPublish">Preview &amp; publish</button><button type="button" class="secondary" id="restorePublish">Restore last publish</button></div><div class="status" id="status" role="status" aria-live="polite"></div></div>
</aside></section><div class="sidebar-backdrop" id="sidebarBackdrop"></div><div class="filmstrip-wrap"><button type="button" class="film-arrow film-arrow-left" id="filmArrowLeft" aria-label="Scroll the filmstrip left" hidden>&#8249;</button><section class="{filmstrip_class}" id="filmstrip" aria-label="Photos"></section><button type="button" class="film-arrow film-arrow-right" id="filmArrowRight" aria-label="Scroll the filmstrip right" hidden>&#8250;</button></div></main><div class="batch-bar" id="batchBar"><span class="batch-count" id="batchCount">0 selected</span><input id="batchTagInput" aria-label="Tags to add to selected photos" placeholder="Add tags to selected"><button type="button" id="batchAddTags">Add tags</button><input id="batchPersonInput" aria-label="Person to add to selected photos" placeholder="Add person to selected" list="batchPeople" autocomplete="off"><datalist id="batchPeople"></datalist><button type="button" id="batchAddPerson">Add person</button><select id="batchRating" aria-label="Rate selected"><option value="">Rate selected…</option><option value="5">★★★★★</option><option value="4">★★★★</option><option value="3">★★★</option><option value="2">★★</option><option value="1">★</option><option value="0">Clear rating</option></select><button type="button" class="danger" id="batchTrash">Trash selected</button><button type="button" class="secondary" id="batchClear">Clear</button></div><div class="toast" id="toast" role="status" aria-live="polite"></div>
<div class="modal-backdrop" id="modalBackdrop"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="modalTitle"><div class="modal-head"><h2 id="modalTitle"></h2><button type="button" class="modal-close" id="modalClose">Close</button></div><div id="modalBody"></div></section></div>
<script src="{asset_url('js/person-picker.js')}" defer></script>
<script src="{asset_url('js/release-changelog.js')}" defer></script>
<script src="{asset_url('js/folder-namer.js')}" defer></script>
<script src="{asset_url('js/viewer.js')}" defer></script></body></html>"""
        self.send_html(page)

    def people_review_page(self, params):
        requested = params.get("person", [""])[0]
        initial_person_id = int(requested) if requested.isdecimal() else None
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>People — review suggestions — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/person-picker.css')}"><link rel="stylesheet" href="{asset_url('css/people-review.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token, "initialPersonId": initial_person_id, "appVersion": APP_VERSION, "appTagline": APP_TAGLINE})}>
<header><div class="topbar"><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div class="identity"><strong>{APP_NAME}</strong><small>People</small></div><span class="top-spacer"></span><span class="progress" id="globalProgress">Loading suggestions…</span><button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="version">v{APP_VERSION}</span></div></header>
{nav_menu("people", str(self.library_root))}
<main><section id="reviewArea"><div class="empty"><div><h2>Loading people…</h2><p>Preparing the next group of photos.</p></div></div></section></main>
<div class="actionbar" id="actionbar" hidden><div class="actions"><button type="button" class="secondary" id="skipBatch">Skip these for now</button><button type="button" class="secondary" id="nextPerson">Next person</button><button type="button" class="secondary" id="deferPerson">Defer person 7 days</button><button type="button" class="secondary" id="undoBatch" disabled>Undo last batch</button><span class="spacer"></span><span><span class="selection-summary" id="selectionSummary"></span><span class="status" id="status"></span></span><button type="button" class="primary-action" id="confirmBatch">Save &amp; publish this group</button></div></div>
<div class="lightbox" id="lightbox"><div class="lightbox-head"><span id="lightboxInfo" class="lightbox-info"></span><div class="lightbox-actions"><button type="button" class="secondary" id="lightboxToggle">Mark as wrong</button><span id="lightboxCorrectionArea" class="lightbox-correction" hidden><span id="lightboxPicker" class="lightbox-picker"></span><button type="button" class="secondary" id="lightboxNotAPerson">Not a person</button><button type="button" class="secondary" id="lightboxUnknownPerson">Unknown person</button></span></div><button type="button" class="secondary" id="closeLightbox">Close</button></div><div class="lightbox-photo" id="largePhotoBox"><img id="largePhoto" alt="Enlarged photo"><div class="lb-zoom-controls"><span class="lb-zoom-level">100%</span><button type="button" class="lb-zoom-reset">Reset zoom</button></div></div></div>
<div class="saving-overlay" id="savingOverlay"><div class="saving-content"><div class="saving-spinner"></div><h2>Saving decisions…</h2><p>{review_write_hint()}</p></div></div>
<div class="toast" id="toast"></div>
<script src="{asset_url('js/person-picker.js')}" defer></script>
<script src="{asset_url('js/lightbox-zoom.js')}" defer></script>
<script src="{asset_url('js/people-review.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def faces_review_page(self):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>People — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/person-picker.css')}"><link rel="stylesheet" href="{asset_url('css/faces-review.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token, "appVersion": APP_VERSION, "appTagline": APP_TAGLINE})}>
<header><div class="topbar"><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div class="identity"><strong>{APP_NAME}</strong><small>People</small></div><span class="top-spacer"></span><span class="progress" id="globalProgress">Loading faces…</span><a class="button secondary" href="/people/set-aside" id="setAsideLink">Set-aside faces</a><button type="button" class="secondary" id="quickTagBtn">Quick tag</button><button type="button" class="secondary" id="bulkSelectBtn">Select</button><button type="button" class="secondary" id="unskipAll" hidden>Show skipped</button><button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="version">v{APP_VERSION}</span></div></header>
{nav_menu("people", str(self.library_root))}
<main><div class="publish-reminder" id="publishReminder" hidden><span class="publish-reminder-text" id="publishReminderText"></span><a class="button secondary publish-reminder-btn" href="/publish">Publish now</a></div><div class="loading-overlay" id="loadingOverlay"><div class="loading-content"><div class="loading-spinner"></div><h2>Loading faces…</h2></div></div><div class="quick-tag-bar" id="quickTagBar" hidden><div class="quick-tag-inner"><span class="quick-tag-label">Quick tag:</span><div class="quick-tag-picker" id="quickTagPicker"></div><span class="quick-tag-hint" id="quickTagHint">Click faces to tag them</span><span class="quick-tag-count" id="quickTagCount"></span><button type="button" class="secondary" id="quickTagStop">Done</button></div></div><div class="bulk-bar" id="bulkBar" hidden><div class="bulk-inner"><span id="bulkCount">0 selected</span><div class="bulk-picker" id="bulkPicker"></div><button type="button" class="secondary" id="bulkClear">Clear</button></div></div><div class="intro" hidden><p>Faces LensLedger has detected but nobody has named yet, with the people who appear in the most photos first (the &#x201c;+N similar&#x201d; badge counts the other unnamed faces that look like that one). Name a handful of different people (5–10 is plenty), confirming the &#x201c;Also looks like&#x201d; matches as they come up. Once the system has 10 confirmed faces with 100% accuracy, a &#x201c;Confirm all remaining&#x201d; button appears — click it and move on to the next person. Use &#x201c;Enlarge&#x201d; or double-click a portrait to see the full photo for context. If it&#x27;s not a real face, use &#x201c;Not a person&#x201d;; if it&#x27;s a real face you just can&#x27;t identify, use &#x201c;Unknown person&#x201d; so it stops resurfacing.</p><button type="button" class="secondary intro-dismiss" id="introDismiss">Got it, don&#x27;t show again</button></div><div class="match-groups" id="matchGroups" hidden></div><div class="face-grid" id="faceGrid" hidden></div><div class="empty" id="emptyState" hidden><div><h2 id="emptyHeading">No unidentified faces</h2><p id="emptyText">Every detected face already has a confirmed name, or none have been detected yet.</p><a class="button" href="/scan-photos">Scan for faces</a></div></div></main>
<div class="lightbox" id="lightbox"><div class="lightbox-head"><div class="lightbox-actions"><div class="lightbox-picker" id="lightboxPicker"></div><button type="button" class="secondary" id="lightboxNotAPerson">Not a person</button><button type="button" class="secondary" id="lightboxUnknownPerson">Unknown person</button><button type="button" class="danger" id="lightboxTrash">Trash photo</button></div><button type="button" class="secondary" id="closeLightbox">Close</button></div><div class="lightbox-photo" id="largePhotoBox"><img id="largePhoto" alt="Enlarged photo"><div class="lb-zoom-controls"><span class="lb-zoom-level">100%</span><button type="button" class="lb-zoom-reset">Reset zoom</button></div></div><div class="lightbox-path" id="lightboxPath"><span class="lightbox-path-text" id="lightboxPathText"></span><button type="button" class="secondary lightbox-reveal" id="lightboxReveal">Show in folder</button></div></div>
<div class="toast" id="toast"></div>
<script src="{asset_url('js/person-picker.js')}" defer></script>
<script src="{asset_url('js/lightbox-zoom.js')}" defer></script>
<script src="{asset_url('js/faces-review.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def set_aside_page(self):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Set-aside faces — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/person-picker.css')}"><link rel="stylesheet" href="{asset_url('css/faces-review.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token, "appVersion": APP_VERSION, "appTagline": APP_TAGLINE})}>
<header><div class="topbar"><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div class="identity"><strong>{APP_NAME}</strong><small>Set-aside faces</small></div><span class="top-spacer"></span><span class="progress" id="globalProgress">Loading faces…</span><a class="button secondary" href="/people">Tag faces</a><button type="button" class="secondary" id="bulkSelectBtn">Select</button><button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="version">v{APP_VERSION}</span></div></header>
{nav_menu("set-aside", str(self.library_root))}
<main><div class="intro"><p>Faces marked &#x201c;Unknown person&#x201d; or &#x201c;Not a person&#x201d; no longer appear anywhere else. Look through them here: name a face that turned out to be someone, or put it back for review. The most recently marked faces come first.</p></div>
<div class="set-aside-tabs" role="tablist"><button type="button" class="tab active" id="tabUnknown" data-kind="unknown" role="tab">Unknown person <span class="tab-count" id="countUnknown"></span></button><button type="button" class="tab" id="tabNotPerson" data-kind="not_a_person" role="tab">Not a person <span class="tab-count" id="countNotPerson"></span></button></div>
<div class="bulk-bar" id="bulkBar" hidden><div class="bulk-inner"><span id="bulkCount">0 selected</span><div class="bulk-picker" id="bulkPicker"></div><button type="button" class="secondary" id="bulkRestore">Put back for review</button><button type="button" class="secondary" id="bulkAll">Select all shown</button><button type="button" class="secondary" id="bulkClear">Clear</button></div></div>
<div class="face-grid" id="faceGrid"></div>
<div class="set-aside-more"><button type="button" class="secondary" id="loadMore" hidden>Show more</button></div>
<div class="empty" id="emptyState" hidden><div><h2 id="emptyHeading">Nothing here</h2><p id="emptyText"></p></div></div></main>
<div class="lightbox" id="lightbox"><div class="lightbox-head"><div class="lightbox-actions"><div class="lightbox-picker" id="lightboxPicker"></div><button type="button" class="secondary" id="lightboxRestore">Put back for review</button></div><button type="button" class="secondary" id="closeLightbox">Close</button></div><div class="lightbox-photo" id="largePhotoBox"><img id="largePhoto" alt="Enlarged photo"><div class="lb-zoom-controls"><span class="lb-zoom-level">100%</span><button type="button" class="lb-zoom-reset">Reset zoom</button></div></div><div class="lightbox-path" id="lightboxPath"><span class="lightbox-path-text" id="lightboxPathText"></span><button type="button" class="secondary lightbox-reveal" id="lightboxReveal">Show in folder</button></div></div>
<script src="{asset_url('js/person-picker.js')}" defer></script>
<script src="{asset_url('js/lightbox-zoom.js')}" defer></script>
<script src="{asset_url('js/set-aside.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def publish_page(self):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Publish photos — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/publish.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token, "appVersion": APP_VERSION, "appTagline": APP_TAGLINE})}>
<header><div class="topbar"><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div class="identity"><strong>{APP_NAME}</strong><small>Publish photos</small></div><span class="top-spacer"></span><span class="progress" id="globalProgress"></span><button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="version">v{APP_VERSION}</span></div></header>
{nav_menu("publish", str(self.library_root))}
<main>
<p class="intro">{publish_intro()}</p>
<section class="card" id="writeTagsSection">
<h3>Write tags to photos</h3>
<p>Writes names, tags, subjects, descriptions, text found in pictures and star ratings to every photo that has changed since it was last written. Photos with newly named people go first. A caption or title already in a photo is not erased. Choose whether tags go inside the photo files or into sidecar files in <a href="/settings#metadata-publishing">Settings</a>. Anything a file cannot carry is listed below the activity log.</p>
<div class="publish-summary" id="publishSummary"><div class="loading-spinner"></div> Loading&hellip;</div>
<div class="publish-actions">
<button type="button" class="primary-action" id="writeAllTags">Write outstanding tags</button>
<button type="button" class="secondary" id="classifyPhotos">Classify photos</button>
<button type="button" class="secondary" id="retagPhotos">Re-tag all photos</button>
<button type="button" class="secondary" id="stopClassify" hidden>Stop</button>
<button type="button" class="secondary" id="cancelWriteTags" hidden>Stop writing</button>
</div>
<div class="classify-status" id="classifyStatus" hidden></div>
<div class="write-tags-status" id="writeTagsStatus" hidden></div>
<div class="progress-bar-track" id="writeTagsBarWrap" hidden><div class="progress-bar-fill" id="writeTagsBar"></div></div>
<p class="queue-status" id="queueStatus" role="status" hidden></p>
</section>
<section class="card" id="activitySection">
<h3>Activity log</h3>
<p>Everything LensLedger is doing appears here as it happens &mdash; the same lines the terminal window shows. Lines include real photo paths, so remove them before sharing a screenshot or a copy.</p>
<div class="code-window">
<div class="code-window-bar"><span class="code-dots" aria-hidden="true"><i></i><i></i><i></i></span><span class="code-title">LensLedger activity log</span><span class="code-state" id="activityState">Connecting…</span><button type="button" class="secondary" id="copyActivity">Copy</button><button type="button" class="secondary" id="clearActivity">Clear</button></div>
<pre class="code-body" id="activityLog" role="log" tabindex="0" aria-label="Activity log"></pre>
</div>
</section>
<div class="write-tags-report" id="writeTagsReport" hidden></div>
<div class="write-tags-report" id="notWritten" hidden></div>
<section class="card" id="garbledSection" hidden>
<h3>Garbled keywords</h3>
<p>LensLedger versions before 1.57.1 could add garbled copies of accented names and keywords to photos, such as &ldquo;Zo&Atilde;&laquo;&rdquo; beside &ldquo;Zo&euml;&rdquo;. <strong>Check photos</strong> lists them without writing anything. A keyword is listed only when it is an exact garbled copy of another keyword or name in the same photo.</p>
<p class="garbled-summary" id="garbledSummary" hidden></p>
<div class="publish-actions">
<button type="button" class="primary-action" id="checkGarbled">Check photos</button>
<button type="button" id="removeGarbled" hidden>Remove garbled keywords</button>
<button type="button" class="secondary" id="cancelGarbled" hidden>Stop</button>
</div>
<div class="write-tags-status" id="garbledStatus" role="status" hidden></div>
<div class="progress-bar-track" id="garbledBarWrap" hidden><div class="progress-bar-fill" id="garbledBar"></div></div>
<div class="write-tags-report" id="garbledReport" hidden></div>
</section>
<section id="namesWaiting" hidden>
<h3>Names waiting to be written</h3>
<div class="publish-table-wrap" id="publishTableWrap"></div>
</section>
</main>
<div class="toast" id="toast"></div>
<script src="{asset_url('js/publish.js')}" defer></script>
<script src="{asset_url('js/activity-log.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def publish_pending(self):
        with self.db() as con:
            rows = con.execute(
                f"""SELECT p.id AS person_id, p.name, COUNT(*) AS pending
                   FROM asset_people ap
                   JOIN people p ON p.id = ap.person_id
                   JOIN assets a ON a.id = ap.asset_id
                   WHERE ap.state = 'confirmed' AND ap.published_at IS NULL AND a.in_review_bin = 0
                     AND {_PUBLISHABLE_SQL}{_not_queued_sql()}
                   GROUP BY p.id
                   ORDER BY pending DESC"""
            ).fetchall()
            total_photos = con.execute(
                f"""SELECT COUNT(DISTINCT ap.asset_id)
                   FROM asset_people ap
                   JOIN assets a ON a.id = ap.asset_id
                   WHERE ap.state = 'confirmed' AND ap.published_at IS NULL AND a.in_review_bin = 0
                     AND {_PUBLISHABLE_SQL}{_not_queued_sql()}"""
            ).fetchone()[0]
        people = [{"person_id": r["person_id"], "name": r["name"], "pending": r["pending"]} for r in rows]
        self.send_json({"ok": True, "people": people, "total_photos": total_photos})

    def asset_detail(self, params):
        try:
            asset_id = int(params.get("id", [""])[0])
            requested_person = params.get("person_id", [""])[0]
            focused_person_id = int(requested_person) if requested_person.isdecimal() else None
            with self.db() as con:
                asset = self.get_active_asset(con, asset_id)
                source_path = self.library_root / Path(asset["relative_path"])
                try:
                    embedded = extract_embedded_tags(source_path)
                except OSError:
                    # Held by another program, or gone: what is recorded stays.
                    embedded = None
                if embedded is not None:
                    embedded_keywords, embedded_people = embedded
                    stored = {"embedded_xmp": set(), "embedded_people": set()}
                    for row in con.execute(
                        """SELECT t.name,at.source FROM asset_tags at JOIN tags t ON t.id=at.tag_id
                           WHERE at.asset_id=? AND at.source IN ('embedded_xmp','embedded_people')""", (asset_id,)
                    ):
                        stored[row["source"]].add(row["name"].casefold())
                    if (stored["embedded_xmp"] != {value.casefold() for value in embedded_keywords}
                            or stored["embedded_people"] != {value.casefold() for value in embedded_people}):
                        store_embedded_tags(con, asset_id, embedded_keywords, embedded_people)
                        rebuild_search_row(con, asset_id)
                annotation = con.execute(
                    "SELECT subject FROM asset_annotations WHERE relative_path=?", (asset["relative_path"],)
                ).fetchone()
                excluded = {row[0].casefold() for row in con.execute(
                    "SELECT tag FROM asset_tag_exclusions WHERE relative_path=?", (asset["relative_path"],)
                )}
                tag_rows = con.execute(
                    """SELECT t.name,at.source FROM asset_tags at JOIN tags t ON t.id=at.tag_id
                       WHERE at.asset_id=? ORDER BY t.name""", (asset_id,)
                ).fetchall()
                context_keys = {
                    row["name"].casefold() for row in tag_rows
                    if row["source"] == "folder_rule" and row["name"].casefold() not in excluded
                }
                seen: set[tuple[str, bool]] = set()
                image_tags = []
                context_tags = []
                # Still in the file only until the next write takes it out.
                leaving = {key for key, edit in self._name_edits(tag_queue.edits(con, asset_id)).items()
                           if not edit["keyword"]}
                for row in tag_rows:
                    key = row["name"].casefold()
                    if key in excluded or row["source"] in {"subject", "person"}:
                        continue
                    if row["source"] == "embedded_xmp" and key in leaving:
                        continue
                    if row["source"] != "folder_rule" and key in context_keys:
                        continue
                    target = context_tags if row["source"] == "folder_rule" else image_tags
                    if (key, target is context_tags) not in seen:
                        target.append({"name": row["name"], "source": row["source"]})
                        seen.add((key, target is context_tags))
                confirmed_people = [dict(row) for row in con.execute(
                    """SELECT p.name,ap.source FROM asset_people ap JOIN people p ON p.id=ap.person_id
                       WHERE ap.asset_id=? AND ap.state='confirmed' ORDER BY p.name""", (asset_id,)
                )]
                suggested_people = [dict(row) for row in con.execute(
                    """SELECT p.name,ap.confidence FROM asset_people ap JOIN people p ON p.id=ap.person_id
                       WHERE ap.asset_id=? AND ap.state='suggested'
                       ORDER BY ap.confidence DESC,p.name""", (asset_id,)
                )]
                focused_person_face = None
                if focused_person_id:
                    focused = con.execute(
                        """SELECT p.name,ap.face_id,f.box_left,f.box_top,f.box_right,f.box_bottom
                           FROM asset_people ap JOIN people p ON p.id=ap.person_id
                           LEFT JOIN face_embeddings f ON f.id=ap.face_id
                           WHERE ap.asset_id=? AND ap.person_id=? AND ap.state='confirmed'""",
                        (asset_id, focused_person_id),
                    ).fetchone()
                    focused_person_face = dict(focused) if focused else None
                all_faces = [dict(row) for row in con.execute(
                    """SELECT f.id AS face_id, f.box_left, f.box_top, f.box_right, f.box_bottom,
                              p.name AS person_name, ap.state
                       FROM face_embeddings f
                       LEFT JOIN asset_people ap ON ap.face_id=f.id
                       LEFT JOIN people p ON p.id=ap.person_id
                       WHERE f.asset_id=? AND f.ignored_at IS NULL
                       ORDER BY f.box_left""", (asset_id,)
                )]
                confirmed_keys = {person["name"].casefold() for person in confirmed_people}
                image_tags = [tag for tag in image_tags if tag["name"].casefold() not in confirmed_keys]
                auto_tags = [
                    {"name": r["name"], "confidence": r["confidence"]}
                    for r in con.execute(
                        """SELECT t.name, at.confidence FROM asset_tags at JOIN tags t ON t.id=at.tag_id
                           WHERE at.asset_id=? AND at.source='semantic_auto' ORDER BY at.confidence DESC""",
                        (asset_id,),
                    )
                ]
                publish_settings = load_settings().get("publish", {})
                embedded_metadata = read_embedded_metadata(source_path)
                return self.send_json({
                    "id": asset_id, "filename": asset["filename"], "folder": asset["folder"],
                    "capture_date": asset["capture_date"], "media_type": asset["media_type"],
                    "subject": annotation["subject"] if annotation else "",
                    "image_tags": image_tags, "context_tags": context_tags,
                    "auto_tags": auto_tags,
                    "confirmed_people": confirmed_people, "suggested_people": suggested_people,
                    "focused_person_face": focused_person_face,
                    "all_faces": all_faces,
                    "write_mode": publish_settings.get("write_mode", "embedded"),
                    "people_options": [row[0] for row in con.execute(
                        "SELECT name FROM people ORDER BY name COLLATE NOCASE"
                    )],
                    "people_alias_map": {row[0]: row[1] for row in con.execute(
                        "SELECT pa.alias, p.name FROM person_aliases pa JOIN people p ON p.id=pa.person_id"
                    )},
                    "embedded_metadata": embedded_metadata,
                    **self._shown_description(
                        con, asset_id, source_path, embedded_metadata["description"]),
                    "auto_write": auto_write_enabled(),
                    "publishable": asset["media_type"] == "image" and source_path.suffix.lower() in PUBLISHABLE_EXTENSIONS,
                    # A database row is not enough: retention clears old safety
                    # copies, and offering to restore from one that has gone is
                    # a button that can only fail.
                    "can_restore_publish": self._safety_copy_available(
                        con, asset["relative_path"]),
                    "rating": asset_rating(con, asset["relative_path"]),
                    "hidden_tags": [row[0] for row in con.execute(
                        "SELECT tag FROM asset_tag_exclusions WHERE relative_path=? ORDER BY tag", (asset["relative_path"],)
                    )],
                })
        except (ValueError, sqlite3.Error) as exc:
            return self.send_json({"error": str(exc)}, 404)

    @staticmethod
    def _shown_description(con, asset_id: int, path: Path, in_file: str) -> dict:
        """The description the side panel shows: the one saved in LensLedger
        while it waits to be written, or where the photo is not given it;
        otherwise the one the photo holds."""
        row = con.execute(
            "SELECT caption, caption_state FROM text_data WHERE asset_id=?", (asset_id,)
        ).fetchone()
        state = row["caption_state"] if row else 0
        if state == DESCRIPTION_WAITING or (state and not write_plan(path.suffix)[0]):
            return {"description": row["caption"],
                    "description_pending": state == DESCRIPTION_WAITING}
        return {"description": in_file, "description_pending": False}

    def _publication_values(self, con: sqlite3.Connection, asset_id: int, description: str):
        asset = self.get_active_asset(con, asset_id)
        path = (self.library_root / Path(asset["relative_path"])).resolve()
        path.relative_to(self.library_root)
        if path.suffix.lower() not in PUBLISHABLE_EXTENSIONS or not path.is_file():
            raise ValueError(f"Publishing is not supported for this file type: {asset['filename']}")
        annotation = con.execute(
            "SELECT subject FROM asset_annotations WHERE relative_path=?", (asset["relative_path"],)
        ).fetchone()
        excluded = {row[0].casefold() for row in con.execute(
            "SELECT tag FROM asset_tag_exclusions WHERE relative_path=?", (asset["relative_path"],)
        )}
        name_edits = self._name_edits(tag_queue.edits(con, asset_id))
        # As in tag writing: "." from a library-root folder is not a keyword.
        keywords = [name for name in self._keywords_for_file(con, asset_id, excluded, name_edits)
                    if any(character.isalnum() for character in name)]
        subject = annotation["subject"] if annotation else ""
        people = self._people_for_file(con, asset_id, excluded, name_edits)
        before_fields = _exiftool_values(path)
        before_fields.pop("SourceFile", None)
        relative_path = asset["relative_path"]
        # An empty value removes a caption or title only when it is LensLedger's
        # own, or a caption the Description box showed and has been emptied.
        # A field left out of "after" is not written, nor recorded as written.
        write_description = (
            bool(description)
            or bool(read_embedded_metadata(path)["description"])
            or not self._holds_other_text(con, relative_path, before_fields, "description", "")
        )
        write_subject = bool(subject) or not self._holds_other_text(
            con, relative_path, before_fields, "subject", "")
        after_fields = {}
        if write_description:
            after_fields.update(dict.fromkeys(self.EMBEDDED_CATEGORY_FIELDS["description"], description))
        if write_subject:
            after_fields.update(dict.fromkeys(self.EMBEDDED_CATEGORY_FIELDS["subject"], subject))
        after_fields.update(dict.fromkeys(self.EMBEDDED_CATEGORY_FIELDS["keywords"], keywords))
        after_fields.update(dict.fromkeys(self.EMBEDDED_CATEGORY_FIELDS["people"], people))
        return asset, path, {
            "before": before_fields,
            "after": after_fields,
            "summary": {"subject": subject, "description": description, "keywords": keywords, "people": people},
        }

    @staticmethod
    def _name_edits(edits) -> dict:
        return {row["name"].casefold(): row for row in edits if row["kind"] == "name"}

    @staticmethod
    def _keywords_for_file(con: sqlite3.Connection, asset_id: int, excluded: set[str],
                           name_edits: dict) -> list[str]:
        """The photo's tags, without the hidden ones or a name the next write
        has to take out of it."""
        keywords: list[str] = []
        seen: set[str] = set()
        for row in con.execute(
            """SELECT t.name, at.source FROM asset_tags at JOIN tags t ON t.id=at.tag_id
               WHERE at.asset_id=? AND at.source NOT IN ('subject','embedded_people')
               ORDER BY t.name""", (asset_id,)
        ):
            key = row["name"].casefold()
            edit = name_edits.get(key)
            if row["source"] == "embedded_xmp" and edit is not None and not edit["keyword"]:
                continue
            if key not in excluded and key not in seen:
                keywords.append(row["name"]); seen.add(key)
        for key, edit in name_edits.items():
            if edit["keyword"] and key not in excluded and key not in seen:
                keywords.append(edit["name"]); seen.add(key)
        return keywords

    @staticmethod
    def _people_for_file(con: sqlite3.Connection, asset_id: int, excluded: set[str],
                         name_edits: dict) -> list[str]:
        """Confirmed people, then any other names the file already carried.

        A photo can name people LensLedger has not been told about yet --
        written by other software, or not reached in face review -- and a
        write that replaces the people field must carry those names over.
        """
        people: list[str] = []
        seen: set[str] = set()
        for row in con.execute(
            """SELECT p.name FROM asset_people ap JOIN people p ON p.id=ap.person_id
               WHERE ap.asset_id=? AND ap.state='confirmed' ORDER BY p.name""", (asset_id,)
        ):
            if row[0].casefold() not in seen:
                people.append(row[0]); seen.add(row[0].casefold())
        for row in con.execute(
            """SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id
               WHERE at.asset_id=? AND at.source='embedded_people' ORDER BY t.name""", (asset_id,)
        ):
            key = row[0].casefold()
            edit = name_edits.get(key)
            if edit is not None and not edit["person"]:
                continue
            if key not in seen and key not in excluded:
                people.append(row[0]); seen.add(key)
        for key, edit in name_edits.items():
            if edit["person"] and key not in seen and key not in excluded:
                people.append(edit["name"]); seen.add(key)
        return people

    @staticmethod
    def _metadata_values(value) -> list[str]:
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        if value is None:
            return []
        text = str(value).strip()
        return [text] if text else []

    # Which metadata categories the embedded route writes, and the fields each
    # one lands in. Kept as data so a category cannot be dropped silently: the
    # write reports every category it could not place.
    EMBEDDED_CATEGORY_FIELDS = {
        "keywords": ("XMP-dc:Subject", "IPTC:Keywords", "XMP-microsoft:LastKeywordXMP"),
        "people": ("XMP-iptcExt:PersonInImage",),
        "description": ("IFD0:ImageDescription", "XMP-dc:Description", "IPTC:Caption-Abstract"),
        "subject": ("XMP-dc:Title", "IPTC:ObjectName", "XMP-photoshop:Headline"),
        "rating": ("XMP-xmp:Rating",),
    }

    def _write_embedded_metadata(self, con: sqlite3.Connection, asset_id: int, data: dict) -> dict:
        """Write every gathered category into the photo itself, so the file
        matches what LensLedger holds."""
        asset = data["asset"]
        path = data["path"]
        if not path.is_file():
            raise ValueError(f"{asset['filename']} is no longer on disk")
        if is_cloud_placeholder(path.stat(), path):
            raise ValueError(
                f"{asset['filename']} is stored online only and is not on this computer. "
                "Open it once, or make it available offline, and run this again."
            )

        before = _exiftool_values(path)
        before.pop("SourceFile", None)

        keywords = list(data["keywords"])
        people = list(data["people"])
        description = data["description"]
        subject = data["subject"]
        rating = int(data.get("rating") or 0)
        # A caption or title something else put in the photo is not LensLedger's
        # to remove. Text found in the picture never replaces one; a description
        # or subject typed here does replace it, because it was chosen.
        relative_path = asset["relative_path"]
        write_description = data["description_pending"] or not self._holds_other_text(
            con, relative_path, before, "description", description)
        write_subject = bool(subject) or not self._holds_other_text(
            con, relative_path, before, "subject", "")
        after = {
            "XMP-dc:Subject": keywords,
            "IPTC:Keywords": keywords,
            "XMP-microsoft:LastKeywordXMP": keywords,
            "XMP-iptcExt:PersonInImage": people,
        }
        if write_description:
            after.update(dict.fromkeys(self.EMBEDDED_CATEGORY_FIELDS["description"], description))
        if write_subject:
            after.update(dict.fromkeys(self.EMBEDDED_CATEGORY_FIELDS["subject"], subject))
        if rating or data["clear_rating"]:
            after["XMP-xmp:Rating"] = rating or ""

        timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        relative = Path(asset["relative_path"])
        backup = (metadata_backup_root() / relative.parent /
                  metadata_backups.backup_name(relative.stem, "before-write-tags-", timestamp, relative.suffix)).resolve()
        backup.relative_to(metadata_backup_root().resolve())
        backup.parent.mkdir(parents=True, exist_ok=True)
        space = metadata_backups.space_check(metadata_backup_root(), path.stat().st_size)
        if not space["ok"]:
            raise ValueError(
                f"Not enough free space for a safety copy of {asset['filename']} — "
                f"{metadata_backups.human_bytes(space['shortfall_bytes'])} short. "
                "Clear old safety copies on the Scan your photos page, or free up disk space."
            )
        before_pixels = _pixel_hash(path)
        shutil.copy2(path, backup)
        if metadata_backups.file_digest(backup) != metadata_backups.file_digest(path):
            backup.unlink(missing_ok=True)
            raise ValueError(f"The safety backup could not be verified for {asset['filename']}")

        publication_id = int(con.execute(
            """INSERT INTO metadata_publications
               (asset_id,relative_path,backup_path,before_json,after_json,
                operation,review_action_id,published_at,completed_at)
               VALUES (?,?,?,?,?,?,?,?,NULL)""",
            (asset_id, asset["relative_path"], str(backup), json.dumps(before),
             json.dumps(after), "write_tags", None, utc_now()),
        ).lastrowid)
        con.commit()
        before_write = path.stat()

        # One invocation, not a clear pass followed by an add pass: exiftool
        # applies arguments in order onto a single temporary file, so an
        # interrupted run can never leave the photo stripped of the old values
        # and not yet carrying the new ones. Within one invocation "-F=" does
        # not clear what a later "-F+=" appends to -- the old values stay and
        # every kept tag is doubled -- whereas repeated "-F=value" replaces
        # the whole list.
        arguments = [*EXIFTOOL_WRITE_OPTIONS]
        list_fields = [(field, keywords) for field in self.EMBEDDED_CATEGORY_FIELDS["keywords"]]
        list_fields += [(field, people) for field in self.EMBEDDED_CATEGORY_FIELDS["people"]]
        for field, values in list_fields:
            arguments.extend([f"-{field}={value}" for value in values] or [f"-{field}="])
        if write_description:
            for field in self.EMBEDDED_CATEGORY_FIELDS["description"]:
                arguments.append(f"-{field}={description}")
        if write_subject:
            for field in self.EMBEDDED_CATEGORY_FIELDS["subject"]:
                arguments.append(f"-{field}={subject}")
        # An unrated photo passes no rating argument: a rating another program
        # wrote into the file is left as it is, never cleared or set to 0. A
        # rating cleared here is the exception, and is taken out.
        if rating or data["clear_rating"]:
            for field in self.EMBEDDED_CATEGORY_FIELDS["rating"]:
                arguments.append(f"-{field}={rating or ''}")

        try:
            _run_exiftool_write(arguments, path)
            if _pixel_hash(path) != before_pixels:
                raise ValueError(f"Pixel verification failed for {asset['filename']}")
        except Exception:
            _put_back_after_failed_write(path, backup, before_write)
            con.execute("DELETE FROM metadata_publications WHERE id=?", (publication_id,))
            con.commit()
            raise

        written = self._verify_embedded_categories(
            path, keywords, people, description if write_description else "",
            subject if write_subject else "", rating)
        if rating and "rating" in written["written"]:
            record_file_rating(con, asset["relative_path"], rating)
        elif data["clear_rating"]:
            record_file_rating(con, asset["relative_path"], 0)

        stat = path.stat()
        con.execute(
            "UPDATE metadata_publications SET completed_at=?,written_digest=? WHERE id=?",
            (utc_now(), metadata_backups.file_digest(path), publication_id),
        )
        # A file something else changed since the last scan keeps no modification
        # time here, so that the next scan still reads the rest of what changed.
        con.execute(
            "UPDATE assets SET size_bytes=?,mtime_ns=?,content_hash=?,metadata_scanned=1,indexed_at=? WHERE id=?",
            (stat.st_size, 0 if data["file_changed"] else stat.st_mtime_ns, content_hash(path),
             utc_now(), asset_id),
        )
        store_embedded_tags(con, asset_id, keywords, people)
        rebuild_search_row(con, asset_id)
        if all(item["category"] != "description" for item in written["not_written"]):
            self._mark_description_written(con, asset_id, data)
        return {
            "backup": backup,
            "written": written["written"],
            "not_written": written["not_written"],
            "verified": written["read_back"] and not written["not_written"],
        }

    @staticmethod
    def _mark_description_written(con, asset_id: int, data: dict) -> None:
        """The photo or its sidecar now holds this saved description. One saved
        since the write began is still waiting."""
        if data["description_pending"]:
            con.execute(
                """UPDATE text_data SET caption_state=?
                   WHERE asset_id=? AND caption_state=? AND caption=?""",
                (DESCRIPTION_WRITTEN, asset_id, DESCRIPTION_WAITING, data["description"]),
            )

    def _verify_embedded_categories(self, path: Path, keywords, people, description, subject,
                                    rating: int = 0) -> dict:
        """Read the file back and report which categories actually landed.

        A format that will not carry a field is a fact worth surfacing, not a
        reason to quietly write less than the button promises.
        """
        offered = {
            "keywords": list(keywords), "people": list(people),
            "description": description, "subject": subject, "rating": rating,
        }
        try:
            actual = _exiftool_values(path)
        except Exception as exc:
            return {"read_back": False, "written": [], "not_written": [
                {"category": name, "reason": f"could not be read back — {exc}"}
                for name, value in offered.items() if value
            ]}
        actual.pop("SourceFile", None)
        written: list[str] = []
        not_written: list[dict] = []
        for name, value in offered.items():
            if not value:
                continue
            if name == "rating":
                landed = any(
                    str(value) == str(rating)
                    for field in self.EMBEDDED_CATEGORY_FIELDS[name]
                    for value in self._metadata_values(actual.get(field))
                )
            else:
                landed = any(
                    self._metadata_values(actual.get(field))
                    for field in self.EMBEDDED_CATEGORY_FIELDS[name]
                )
            if landed:
                written.append(name)
            else:
                not_written.append({
                    "category": name,
                    "reason": "this file format does not carry that field",
                })
        return {"read_back": True, "written": written, "not_written": not_written}

    # IPTC fields are cut off at a fixed length by some software, so a long
    # value LensLedger wrote can come back shorter than it went in.
    _IPTC_LENGTH_LIMITS = {"IPTC:ObjectName": 64, "IPTC:Caption-Abstract": 2000}

    def _holds_other_text(self, con, relative_path: str, before: dict,
                          category: str, current: str) -> bool:
        """True when the photo's caption or title (`category`) is one LensLedger
        neither holds now nor ever wrote into it."""
        fields = self.EMBEDDED_CATEGORY_FIELDS[category]

        def comparable(text: str) -> str:
            return text.replace("\r\n", "\n").replace("\r", "\n").strip()

        ours = {comparable(current)}
        # A description typed into "Publish metadata" (recorded as "full") was
        # chosen by hand, and is kept like one another program wrote.
        for row in con.execute(
                """SELECT after_json FROM metadata_publications
                   WHERE relative_path=? AND NOT (operation='full' AND ?='description')""",
                (relative_path, category)):
            recorded = json.loads(row["after_json"] or "{}")
            for field in fields:
                ours.update(comparable(value) for value in self._metadata_values(recorded.get(field)))
        ours.discard("")

        for field in fields:
            for value in map(comparable, self._metadata_values(before.get(field))):
                limit = self._IPTC_LENGTH_LIMITS.get(field)
                cut_short = (limit is not None and len(value.encode("utf-8")) >= limit - 3
                             and any(text.startswith(value) for text in ours))
                if value in ours or cut_short:
                    continue
                return True
        return False

    def preview_publish(self, body):
        asset_id = int(body["id"])
        description = str(body.get("description", "")).strip()[:2000]
        with self.db() as con:
            _asset, _path, preview = self._publication_values(con, asset_id, description)
        self.send_json(preview)

    def publish_metadata(self, body):
        asset_id = int(body["id"])
        description = str(body.get("description", "")).strip()[:2000]
        with self.db() as con:
            name_edits = [row["id"] for row in tag_queue.edits(con, asset_id) if row["kind"] == "name"]
            asset, path, preview = self._publication_values(con, asset_id, description)
            if body.get("expected_after") != preview["after"]:
                raise ValueError("The metadata changed after the preview. Please preview it again.")
            timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            relative = Path(asset["relative_path"])
            backup = (metadata_backup_root() / relative.parent / metadata_backups.backup_name(relative.stem, "before-", timestamp, relative.suffix)).resolve()
            backup.relative_to(metadata_backup_root().resolve())
            backup.parent.mkdir(parents=True, exist_ok=True)
            before_pixels = _pixel_hash(path)
            shutil.copy2(path, backup)
            if metadata_backups.file_digest(backup) != metadata_backups.file_digest(path):
                backup.unlink(missing_ok=True)
                raise ValueError("The safety backup could not be verified")
            after = preview["summary"]
            text_fields = (self.EMBEDDED_CATEGORY_FIELDS["description"]
                           + self.EMBEDDED_CATEGORY_FIELDS["subject"])
            # One invocation, with repeated "-F=value" replacing each list: an
            # interrupted publish leaves the old values or the new, never neither.
            arguments = [
                *EXIFTOOL_WRITE_OPTIONS,
                *(f"-{field}={preview['after'][field]}"
                  for field in text_fields if field in preview["after"]),
            ]
            for category in ("keywords", "people"):
                for field in self.EMBEDDED_CATEGORY_FIELDS[category]:
                    arguments.extend([f"-{field}={value}" for value in after[category]] or [f"-{field}="])
            # Recorded before the photo is touched, so a write cut off part way
            # is reported and its safety copy is known.
            publication_id = int(con.execute(
                """INSERT INTO metadata_publications
                   (asset_id,relative_path,backup_path,before_json,after_json,published_at,completed_at)
                   VALUES (?,?,?,?,?,?,NULL)""",
                (asset_id, asset["relative_path"], str(backup), json.dumps(preview["before"]),
                 json.dumps(preview["after"]), utc_now()),
            ).lastrowid)
            con.commit()
            before_write = path.stat()
            try:
                _run_exiftool_write(arguments, path)
                if _pixel_hash(path) != before_pixels:
                    raise ValueError("Pixel verification failed")
            except Exception:
                _put_back_after_failed_write(path, backup, before_write)
                con.execute("DELETE FROM metadata_publications WHERE id=?", (publication_id,))
                con.commit()
                raise
            stat = path.stat()
            con.execute(
                "UPDATE metadata_publications SET completed_at=?,written_digest=? WHERE id=?",
                (utc_now(), metadata_backups.file_digest(path), publication_id),
            )
            con.execute(
                "UPDATE assets SET size_bytes=?,mtime_ns=?,content_hash=?,metadata_scanned=1,indexed_at=? WHERE id=?",
                (stat.st_size, stat.st_mtime_ns, content_hash(path), utc_now(), asset_id),
            )
            store_embedded_tags(con, asset_id, after["keywords"], after["people"])
            rebuild_search_row(con, asset_id)
            # What was published is now the saved description, including a
            # removal. A photo that had none and was given none records nothing.
            removed = any(preview["before"].get(field)
                          for field in self.EMBEDDED_CATEGORY_FIELDS["description"])
            waiting = con.execute(
                "SELECT 1 FROM text_data WHERE asset_id=? AND caption_state=?",
                (asset_id, DESCRIPTION_WAITING)).fetchone()
            if "XMP-dc:Description" in preview["after"] and (description or removed or waiting):
                save_description(con, asset_id, _clean_description(description), DESCRIPTION_WRITTEN)
            # Names were written here, but not the rating, so a photo waiting
            # to be written stays waiting.
            tag_queue.edits_done(con, name_edits)
        self.send_json({"ok": True, "backup": str(backup), "message": "Metadata published and picture pixels verified"})

    @staticmethod
    def _safety_copy_available(con, relative_path: str) -> bool:
        """Whether the last write to this photo can still be undone."""
        record = con.execute(
            """SELECT backup_path FROM metadata_publications
               WHERE relative_path=? AND restored_at IS NULL
               ORDER BY id DESC LIMIT 1""", (relative_path,)
        ).fetchone()
        if not record:
            return False
        try:
            return Path(record["backup_path"]).is_file()
        except OSError:
            return False

    def restore_published_metadata(self, body):
        asset_id = int(body["id"])
        with self.db() as con:
            asset = self.get_active_asset(con, asset_id)
            record = con.execute(
                """SELECT * FROM metadata_publications WHERE relative_path=? AND restored_at IS NULL
                   ORDER BY id DESC LIMIT 1""", (asset["relative_path"],)
            ).fetchone()
            if not record:
                raise ValueError("There is no published version to restore")
            current = (self.library_root / Path(asset["relative_path"])).resolve()
            current.relative_to(self.library_root)
            if not body.get("confirm_changed") and self._would_lose_a_change(current, record):
                reason = ("This photo has changed since LensLedger wrote it."
                          if record["written_digest"] else
                          "LensLedger cannot tell whether this photo has changed since it wrote it.")
                return self.send_json({
                    "ok": False, "changed": True,
                    "message": f"{reason} Restoring replaces it with the copy made before that write. "
                               "The photo as it is now is saved with the safety copies first.",
                })
            kept = self._restore_from_safety_copy(con, asset, record)
        message = "The photo was restored from its safety backup"
        if kept:
            message += f". The version it replaced was saved as {kept}"
        self.send_json({"ok": True, "message": message})

    def _restore_from_safety_copy(self, con, asset, record):
        source = (self.library_root / Path(asset["relative_path"])).resolve()
        source.relative_to(self.library_root)
        backup = Path(record["backup_path"]).resolve()
        backup.relative_to(metadata_backup_root().resolve())
        if not backup.is_file():
            raise ValueError("The safety backup is missing")
        kept = self._keep_before_restoring(source, record, Path(asset["relative_path"]))
        _replace_file(source, backup)
        stat = source.stat()
        con.execute("UPDATE metadata_publications SET restored_at=? WHERE id=?", (utc_now(), record["id"]))
        con.execute(
            "UPDATE assets SET size_bytes=?,mtime_ns=?,content_hash=?,metadata_scanned=1,indexed_at=? WHERE id=?",
            (stat.st_size, stat.st_mtime_ns, content_hash(source), utc_now(), int(asset["id"])),
        )
        try:
            store_embedded_tags(con, int(asset["id"]), *extract_embedded_tags(source))
        except OSError:
            # Restored, but held by something else: left for the next scan or
            # write to read before anything relies on it.
            con.execute("UPDATE assets SET tags_scanned=0 WHERE id=?", (int(asset["id"]),))
        # A description saved here and since written went back with the file.
        wrote = json.loads(record["after_json"] or "{}")
        if ("XMP-dc:Description" in wrote and con.execute(
                "SELECT 1 FROM text_data WHERE asset_id=? AND caption_state=?",
                (int(asset["id"]), DESCRIPTION_WRITTEN)).fetchone()):
            text = _clean_description(read_embedded_metadata(source)["description"])
            held = con.execute("SELECT caption FROM text_data WHERE asset_id=?",
                               (int(asset["id"]),)).fetchone()["caption"]
            if text != held:
                save_description(con, int(asset["id"]), text, DESCRIPTION_WRITTEN if text else 0)
        # The names the photo was carrying went with the file it had before, so
        # they are waiting to be published again.
        con.execute(
            "UPDATE asset_people SET published_at=NULL WHERE asset_id=? AND state='confirmed'",
            (int(asset["id"]),),
        )
        rebuild_search_row(con, int(asset["id"]))
        # Putting the photo back is not followed by writing it again unasked.
        tag_queue.finished(con, int(asset["id"]))
        return kept

    @staticmethod
    def _would_lose_a_change(source: Path, record) -> bool:
        """Whether the photo is anything other than what LensLedger wrote, or
        what restoring this safety copy would put there."""
        if not source.is_file():
            return False
        digest = metadata_backups.file_digest(source)
        if digest == record["written_digest"]:
            return False
        backup = Path(record["backup_path"])
        return not backup.is_file() or digest != metadata_backups.file_digest(backup)

    def _keep_before_restoring(self, source: Path, record, relative: Path) -> Path | None:
        """Copy the photo a restore is about to replace, if it holds anything
        that would otherwise be lost."""
        if not self._would_lose_a_change(source, record):
            return None
        digest = metadata_backups.file_digest(source)
        timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        kept = (metadata_backup_root() / relative.parent /
                metadata_backups.backup_name(relative.stem, "before-restore-", timestamp, relative.suffix)).resolve()
        kept.relative_to(metadata_backup_root().resolve())
        kept.parent.mkdir(parents=True, exist_ok=True)
        if not metadata_backups.space_check(metadata_backup_root(), source.stat().st_size)["ok"]:
            raise ValueError("There is not enough free space to save the photo before restoring over it")
        shutil.copy2(source, kept)
        if metadata_backups.file_digest(kept) != digest:
            kept.unlink(missing_ok=True)
            raise ValueError("The photo could not be saved before restoring over it")
        return kept

    def settle_interrupted_writes(self, body):
        """The two answers to a write that did not finish: keep the photo as it
        is now, or put it back from the safety copy taken just before the write.
        With an "id", for that photo; without, for every such photo."""
        choice = str(body.get("action", ""))
        if choice not in ("keep", "restore"):
            raise ValueError("Choose keep or restore")
        only = int(body["id"]) if body.get("id") is not None else None
        now = utc_now()
        restored, kept, failed = 0, 0, []
        with self.db() as con:
            rows = con.execute(
                """SELECT * FROM metadata_publications
                   WHERE completed_at IS NULL AND restored_at IS NULL
                         AND (?1 IS NULL OR asset_id=?1) ORDER BY id""", (only,)
            ).fetchall()
            for record in rows:
                if choice == "restore":
                    try:
                        asset = self.get_active_asset(con, int(record["asset_id"]))
                        self._restore_from_safety_copy(con, asset, record)
                        restored += 1
                        continue
                    except Exception as exc:
                        failed.append({"path": record["relative_path"], "error": str(exc)})
                        continue
                con.execute("UPDATE metadata_publications SET completed_at=? WHERE id=?", (now, record["id"]))
                kept += 1
                if record["asset_id"] and tag_queue.token_for(con, int(record["asset_id"])):
                    # Even with automatic writing off, so the photo leaves the
                    # "not written" list.
                    tag_queue.add(con, [record["asset_id"]])
        if kept and SearchHandler.tag_writer:
            SearchHandler.tag_writer.wake()
        if choice == "restore":
            message = f"Put back {restored:,} photo{'s' if restored != 1 else ''} from the safety copies."
            if failed:
                message += f" {len(failed):,} could not be put back; they are still listed."
        else:
            message = f"Kept {kept:,} photo{'s' if kept != 1 else ''} as {'it is' if kept == 1 else 'they are'}."
        console_log(f"Interrupted writes: {message}")
        self.send_json({"ok": True, "restored": restored, "kept": kept, "failed": failed, "message": message})

    def repair_image(self, body):
        rel = body.get("path", "")
        if not rel:
            raise ValueError("Missing path")
        path = resolve_inside(self.library_root, rel)
        if not path.is_file():
            raise ValueError("File not found on disk")
        if path.suffix.lower() not in REPAIRABLE_EXTENSIONS:
            raise ValueError("Only JPEG photos can be repaired")
        timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        relative = Path(rel)
        backup = resolve_inside(metadata_backup_root(), relative.parent / metadata_backups.backup_name(relative.stem, "before-repair-", timestamp, relative.suffix))
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)
        if backup.stat().st_size != path.stat().st_size:
            backup.unlink(missing_ok=True)
            raise ValueError("Could not create a safety backup")
        try:
            ImageFile.LOAD_TRUNCATED_IMAGES = True
            with Image.open(path) as img:
                carried = {key: img.info[key] for key in ("exif", "icc_profile", "xmp") if img.info.get(key)}
                img.load()
                if img.mode == "RGB":
                    # Saving the decoded original, not a converted copy, is what lets Pillow
                    # keep its quantisation tables and chroma subsampling ("keep" is refused
                    # for a copy because the copy is no longer a JPEG).
                    img.save(str(path), "JPEG", quality="keep", subsampling="keep", **carried)
                else:
                    img.convert("RGB").save(str(path), "JPEG", quality=95, **carried)
        except Exception as exc:
            shutil.copy2(backup, path)
            raise ValueError(f"Repair failed — original restored: {exc}")
        stat = path.stat()
        with self.db() as con:
            row = con.execute(
                "SELECT id FROM assets WHERE relative_path=? AND in_review_bin=0", (rel,)
            ).fetchone()
            if row:
                con.execute(
                    "UPDATE assets SET size_bytes=?,mtime_ns=?,content_hash=?,metadata_scanned=1,indexed_at=? WHERE id=?",
                    (stat.st_size, stat.st_mtime_ns, content_hash(path), utc_now(), int(row["id"])),
                )
                # A photo that could not be written is tried again once repaired.
                if tag_queue.token_for(con, int(row["id"])):
                    self._queue_writes(con, [row["id"]])
        console_log(f"Repair a photo: repaired {rel} — safety copy kept")
        self.send_json({"ok": True, "message": f"Repaired — backup saved", "backup": str(backup)})

    def start_classify(self, body):
        if not semantic_is_available():
            return self.send_json({"error": "Meaning search is not installed"}, 400)
        if not SearchHandler.classify_lock.acquire(blocking=False):
            return self.send_json({"state": "running", "message": "Classification is already running"})
        SearchHandler.classify_cancel.clear()
        SearchHandler.classify_job = {"state": "running", "message": "Starting classification…"}
        retag = bool(body.get("retag"))
        database = self.db_path

        def run():
            try:
                _run_classify_job(SearchHandler, database, retag, SearchHandler.classify_cancel.is_set)
            finally:
                SearchHandler.classify_lock.release()

        threading.Thread(target=run, daemon=True).start()
        self.send_json({"state": "running", "message": "Classification started"})

    def cancel_classify(self, body):
        SearchHandler.classify_cancel.set()
        self.send_json({"ok": True})

    def _gather_write_tags_data(self, con, asset_id: int, read_file: bool = True) -> dict:
        """Gather all tag data for writing to a photo's metadata.

        read_file False answers from the database alone, for a file already
        known to be the one last written.
        """
        asset = self.get_active_asset(con, asset_id)
        path = self.library_root / Path(asset["relative_path"])
        if read_file:
            path = path.resolve()
            path.relative_to(self.library_root)
        # The embedded write makes the file match what is gathered here, so what
        # the file holds must be read in first when LensLedger has not seen it:
        # otherwise keywords another program added since the last scan, or of a
        # kind only just learned, would be lost.
        file_changed = False
        if (read_file and path.suffix.lower() in EMBEDDED_TAG_EXTENSIONS and path.is_file()
                and not is_cloud_placeholder(path.stat(), path)):
            stat = path.stat()
            file_changed = (stat.st_size, stat.st_mtime_ns) != (asset["size_bytes"], asset["mtime_ns"])
            if (file_changed or asset["tags_scanned"] < EMBEDDED_TAGS_VERSION
                    or not asset["content_hash"]):
                self._read_file_tags(con, asset_id, path)
            else:
                # A rating changed in another program must not be overwritten
                # by the stale one held here, so settle the two first.
                file_rating = extract_embedded_rating(path)
                if file_rating is not None:
                    sync_rating_from_file(con, asset["relative_path"], file_rating)

        # Read before the people they go with: a change made meanwhile is then
        # either seen whole or left for the next write.
        edits = tag_queue.edits(con, asset_id)
        name_edits = self._name_edits(edits)
        excluded = {row[0].casefold() for row in con.execute(
            "SELECT tag FROM asset_tag_exclusions WHERE relative_path=?", (asset["relative_path"],)
        )}

        people = self._people_for_file(con, asset_id, excluded, name_edits)
        # A person's name is written as it is spelled now; the tag list keeps
        # the capitals a name first had.
        spelled = {name.casefold(): name for name in people}
        # A tag with no letters or digits -- "." from a library-root folder,
        # say -- is punctuation, not a keyword worth writing into a photo.
        keywords = [spelled.get(name.casefold(), name)
                    for name in self._keywords_for_file(con, asset_id, excluded, name_edits)
                    if any(character.isalnum() for character in name)]
        seen = {name.casefold() for name in keywords}
        for name in people:
            if name.casefold() not in seen:
                keywords.append(name); seen.add(name.casefold())

        text_row = con.execute(
            "SELECT ocr_text, caption, caption_state FROM text_data WHERE asset_id=?", (asset_id,)
        ).fetchone()
        description = ""
        description_state = text_row["caption_state"] if text_row else 0
        if text_row:
            # Text found in the picture does not stand in for a description that
            # was saved here, even an empty one.
            text = text_row["caption"] if description_state else (
                text_row["caption"] or text_row["ocr_text"])
            description = _clean_description(text or "")

        annotation = con.execute(
            "SELECT subject FROM asset_annotations WHERE relative_path=?", (asset["relative_path"],)
        ).fetchone()
        subject = annotation["subject"] if annotation else ""
        rating = asset_rating(con, asset["relative_path"])

        return {
            "asset": asset, "path": path, "keywords": keywords,
            "people": people, "description": description, "subject": subject,
            "description_pending": description_state == DESCRIPTION_WAITING,
            "rating": rating,
            "clear_rating": not rating and any(row["kind"] == "rating" for row in edits),
            "edit_ids": [row["id"] for row in edits],
            "file_changed": file_changed,
        }

    @staticmethod
    def _read_file_tags(con, asset_id: int, path: Path) -> None:
        # A photo something else is holding reads as having no tags, which
        # would then be written over the ones it has.
        with path.open("rb") as stream:
            stream.read(1)
        refresh_embedded_tags(con, asset_id, path)

    def _reread_if_changed(self, con, asset) -> None:
        """Take in a photo's embedded tags if the file is not the one last read."""
        path = self.library_root / Path(asset["relative_path"])
        try:
            if path.suffix.lower() not in EMBEDDED_TAG_EXTENSIONS or not path.is_file():
                return
            stat = path.stat()
            if is_cloud_placeholder(stat, path):
                return
            if ((stat.st_size, stat.st_mtime_ns) != (asset["size_bytes"], asset["mtime_ns"])
                    or asset["tags_scanned"] < EMBEDDED_TAGS_VERSION
                    or not asset["content_hash"]):
                self._read_file_tags(con, int(asset["id"]), path)
        except OSError:
            return

    @staticmethod
    def _embedded_carries(con, asset_id: int, name: str) -> dict:
        """Whether the photo file holds `name` as a keyword and among its people."""
        found = {row[0] for row in con.execute(
            """SELECT at.source FROM asset_tags at JOIN tags t ON t.id=at.tag_id
               WHERE at.asset_id=? AND t.name=? COLLATE NOCASE
                     AND at.source IN ('embedded_xmp','embedded_people')""", (asset_id, name))}
        return {"keyword": "embedded_xmp" in found, "person": "embedded_people" in found}

    def _file_carries(self, con, asset_id: int, name: str) -> dict:
        """As _embedded_carries, once any write still to come has had its say."""
        edit = tag_queue.name_edit(con, asset_id, name)
        if edit:
            return {"keyword": bool(edit["keyword"]), "person": bool(edit["person"])}
        return self._embedded_carries(con, asset_id, name)

    def write_tags_to_photo(self, body):
        asset_id = int(body["id"])
        write_mode = str(body.get("write_mode", "") or "")
        with self.db() as con:
            token = tag_queue.token_for(con, asset_id)
            data = self._gather_write_tags_data(con, asset_id)
            path = data["path"]
            if path.suffix.lower() not in PUBLISHABLE_EXTENSIONS and write_mode == "embedded":
                raise ValueError(f"Embedded writing is not supported for {data['asset']['filename']}")
            embed, sidecar = write_plan(path.suffix, write_mode)
            if not (embed or sidecar):
                raise ValueError(
                    f"Nothing is set to be written for {path.suffix or 'these'} files. Turn on sidecar "
                    "files for them, or embedding, in Settings → Metadata publishing."
                )

            result = {"ok": True, "wrote_embedded": False, "wrote_sidecar": False,
                      "removed_sidecar": False, "written": [], "not_written": []}

            if sidecar:
                try:
                    sidecar_path = write_photo_sidecar(path, data)
                except SidecarRefused as refused:
                    if not embed:
                        raise ValueError(str(refused)) from refused
                    result["sidecar_refused"] = str(refused)
                    console_log(f"Write tags to one photo: {data['asset']['relative_path']} — {refused}")
                else:
                    result["wrote_sidecar"] = True
                    result["sidecar_path"] = str(sidecar_path)
                    if not embed:
                        self._mark_description_written(con, asset_id, data)
                    console_log(f"Write tags to one photo: sidecar written for {data['asset']['relative_path']}")

            if embed:
                outcome = self._write_embedded_metadata(con, asset_id, data)
                result["wrote_embedded"] = True
                if not sidecar:
                    result["removed_sidecar"] = retire_sidecar(path, data["asset"]["relative_path"])
                result["written"] = outcome["written"]
                result["not_written"] = outcome["not_written"]
                missed = ", ".join(item["category"] for item in outcome["not_written"])
                console_log(
                    f"Write tags to one photo: {data['asset']['relative_path']} — "
                    + (", ".join(outcome["written"]) or "nothing to write")
                    + (f"; not carried: {missed}" if missed else "")
                )

            self._record_written(con, asset_id, token, data["edit_ids"])

        self.send_json(result)

    def log_action_request(self, route: str, body: dict) -> None:
        """Record that the user asked for something, before it runs."""
        label = ACTION_LABELS.get(route)
        if label:
            try:
                label = refine_action_label(route, body, label, type(self).library_root)
            except Exception:
                pass
        self._current_action = label
        if not label:
            return
        try:
            detail = describe_action_scope(route, body)
        except Exception:
            detail = ""
        console_log(f"{label}: requested" + (f" — {detail}" if detail else ""))

    def log_action_failure(self, exc: Exception) -> None:
        label = getattr(self, "_current_action", None)
        reason = str(exc) or type(exc).__name__
        if label:
            console_log(f"{label}: did not go ahead — {reason}")
        else:
            route = urllib.parse.urlparse(self.path).path
            console_log(f"Request to {route} failed — {reason}")

    def photo_backups_status(self):
        usage = metadata_backups.usage(metadata_backup_root())
        keep_days, max_bytes = backup_retention_settings()
        self.send_json({
            **usage,
            "human": metadata_backups.human_bytes(usage["bytes"]),
            "free_bytes": metadata_backups.free_bytes(metadata_backup_root()),
            "free_human": metadata_backups.human_bytes(metadata_backups.free_bytes(metadata_backup_root())),
            "keep_days": keep_days,
            "max_bytes": max_bytes,
            "max_human": metadata_backups.human_bytes(max_bytes) if max_bytes else "no limit",
            "interrupted": interrupted_publications(type(self).db_path),
        })

    def clear_photo_backups(self, body):
        scope = str(body.get("scope", "retention"))
        if scope == "all":
            result = metadata_backups.clear_all(metadata_backup_root())
            note = "Cleared every safety copy."
        else:
            result = prune_metadata_backups()
            note = "Cleared safety copies past the retention limit."
        console_log(
            f"Clear photo safety copies: {note.lower()} removed {result['removed']:,}, freed "
            f"{metadata_backups.human_bytes(result['freed_bytes'])}."
        )
        self.send_json({
            "ok": True,
            "removed": result["removed"],
            "freed_bytes": result["freed_bytes"],
            "freed_human": metadata_backups.human_bytes(result["freed_bytes"]),
            "message": f"{note} Freed {metadata_backups.human_bytes(result['freed_bytes'])}.",
        })

    @staticmethod
    def _write_tags_fingerprint(data: dict, mode: str) -> str:
        fields = [mode, data["subject"], data["description"], data["keywords"], data["people"]]
        # Only a rated photo adds to the fingerprint, so unrated photos already
        # written are not rewritten just because ratings now travel with tags.
        rating = int(data.get("rating") or 0)
        if rating:
            fields.append(rating)
        payload = json.dumps(fields, ensure_ascii=False)
        return hashlib.sha1(payload.encode("utf-8"), usedforsecurity=False).hexdigest()

    @staticmethod
    def _tags_already_written(asset, fingerprint: str, path: Path) -> bool:
        """True when this photo was last written with exactly these tags and the
        file has not changed since -- so a stopped or restarted run carries on
        where it left off instead of rewriting every photo from the start."""
        try:
            record = json.loads(asset["tags_written"] or "{}")
            stat = path.stat()
        except (ValueError, OSError):
            return False
        return (record.get("fingerprint") == fingerprint
                and record.get("size") == stat.st_size
                and record.get("mtime_ns") == stat.st_mtime_ns)

    def write_tags_status(self):
        with SearchHandler.write_tags_lock:
            job = dict(SearchHandler.write_tags_job)
            plan = SearchHandler.write_tags_plan
            if job.get("state") == "ready" and (not plan or plan["key"][0] != str(self.db_path)):
                job = {"state": "idle", "message": ""}
        self.send_json(job)

    def cancel_write_tags(self, _body):
        with SearchHandler.write_tags_lock:
            state = SearchHandler.write_tags_job.get("state")
            if state == "ready":
                SearchHandler.write_tags_plan = None
                SearchHandler.write_tags_job = {"state": "idle", "message": ""}
            elif state == "running":
                SearchHandler.write_tags_cancel.set()
                SearchHandler.write_tags_job["message"] = "Stopping after the current photo…"
            else:
                raise ValueError("Tag writing is not running")
        if state == "ready":
            console_log("Write outstanding tags: not confirmed — nothing was written")
            return self.send_json({"ok": True, "state": "idle"})
        self.send_json({"ok": True, "state": "cancelling"}, 202)

    def write_tags_check(self, body):
        return self._claim_write_tags(self._start_write_tags_check, body,
                                      "checking", "Checking which photos need writing…")

    def write_tags_batch(self, body):
        return self._claim_write_tags(self._start_write_tags_batch, body,
                                      "writing", "Getting ready to write tags…")

    def _claim_write_tags(self, start, body, phase: str, message: str):
        handler = SearchHandler
        # Checking and claiming happen in one step. Choosing the photos and
        # checking disk space take a while, and two requests that both saw
        # "not running" in that time would each start a run.
        with handler.write_tags_lock:
            if handler.write_tags_job.get("state") == "running":
                raise ValueError("Tag writing is already running")
            previous = handler.write_tags_job
            claim = {
                "state": "running", "phase": phase, "message": message,
                "total": 0, "done": 0, "written": 0, "up_to_date": 0,
                "failed": [], "fell_back": [], "incomplete": [], "skipped": [],
                "sidecars_removed": 0, "started_at": utc_now(),
            }
            handler.write_tags_job = claim
        try:
            return start(body)
        except BaseException:
            with handler.write_tags_lock:
                if handler.write_tags_job is claim:
                    handler.write_tags_job = previous
            raise

    def _write_tags_plan_key(self, scope: str, write_mode: str, settings: dict) -> tuple:
        """What a check was made for. A run only uses a check that still matches."""
        return (str(self.db_path), scope, write_mode, json.dumps(settings, sort_keys=True),
                keep_write_copies())

    def _write_tags_candidates(self, scope: str) -> list[int]:
        with self.db() as con:
            if scope == "classified":
                return [r[0] for r in con.execute(
                    """SELECT DISTINCT at.asset_id FROM asset_tags at
                       JOIN assets a ON a.id = at.asset_id
                       WHERE at.source = 'semantic_auto' AND a.in_review_bin = 0"""
                ).fetchall()]
            if scope == "people":
                return [r[0] for r in con.execute(
                    f"""SELECT DISTINCT ap.asset_id FROM asset_people ap
                       JOIN assets a ON a.id = ap.asset_id
                       WHERE ap.state = 'confirmed' AND a.in_review_bin = 0
                             AND {_PUBLISHABLE_SQL}"""
                ).fetchall()]
            return [r[0] for r in con.execute(
                """SELECT a.id FROM assets a
                   WHERE a.in_review_bin = 0 AND a.media_type = 'image'
                   AND (a.tags_written IS NOT NULL
                        OR EXISTS (SELECT 1 FROM tag_write_queue q WHERE q.asset_id = a.id)
                        OR EXISTS (SELECT 1 FROM tag_write_edits e WHERE e.asset_id = a.id)
                        OR EXISTS (SELECT 1 FROM asset_tags at WHERE at.asset_id = a.id AND at.source IN ('semantic_auto','folder_rule','asset_rule','subject','embedded_xmp','embedded_people'))
                        OR EXISTS (SELECT 1 FROM asset_people ap WHERE ap.asset_id = a.id AND ap.state = 'confirmed')
                        OR EXISTS (SELECT 1 FROM text_data td WHERE td.asset_id = a.id
                                   AND (td.ocr_text <> '' OR td.caption_state = 1))
                        OR EXISTS (SELECT 1 FROM asset_ratings r WHERE r.relative_path = a.relative_path AND r.rating > 0))"""
            ).fetchall()]

    @staticmethod
    def _may_be_current(asset, path: Path) -> bool:
        """False when the photo certainly needs writing: never written, changed
        on disk since, or holding tags that have yet to be read from it."""
        if ((asset["tags_scanned"] < EMBEDDED_TAGS_VERSION or not asset["content_hash"])
                and path.suffix.lower() in EMBEDDED_TAG_EXTENSIONS):
            return False
        try:
            record = json.loads(asset["tags_written"] or "{}")
            if not record:
                return False
            stat = path.stat()
        except (ValueError, OSError):
            return False
        return record.get("size") == stat.st_size and record.get("mtime_ns") == stat.st_mtime_ns

    @staticmethod
    def _embedding_refused_for(asset) -> str:
        """The tags the photo could not be given at its last write, because it
        is too damaged to embed them and got a sidecar file instead; else ""."""
        try:
            return json.loads(asset["tags_written"] or "{}").get("refused", "")
        except ValueError:
            return ""

    def _plan_tag_write(self, con, asset_id: int, write_mode: str, settings: dict,
                        read_files: bool = True) -> dict:
        """What writing this photo's tags would do. "action" is "skip" (Settings
        give it nowhere to go), "current" (nothing to change) or "write".

        read_files False is the check before a run: it opens no photo, so a
        library of tens of thousands is answered from the database.
        """
        asset = self.get_active_asset(con, asset_id)
        path = self.library_root / Path(asset["relative_path"])
        embed, sidecar = write_plan(path.suffix, write_mode, settings)
        mode = _plan_mode(embed, sidecar)
        plan = {"asset": asset, "path": path, "embed": embed, "sidecar": sidecar}
        data = None
        if read_files:
            data = self._gather_write_tags_data(con, asset_id)
            path = data["path"]
            plan.update(data=data, path=path)
        if not mode:
            return {**plan, "action": "skip", "reason": (
                f"{path.suffix or 'this file type'} files are set to get neither "
                "embedded tags nor a sidecar file in Settings")}
        # Something still to be taken out of the file or put back means a write
        # whatever the last one recorded.
        edits = bool(tag_queue.edits(con, asset_id))
        waiting = bool(con.execute(
            "SELECT 1 FROM text_data WHERE asset_id=? AND caption_state=?",
            (asset_id, DESCRIPTION_WAITING)).fetchone())
        pending = edits or waiting
        if data is None:
            # A saved description stays waiting for a photo that refused it, so
            # that a repaired photo is still given it.
            if (edits or (waiting and not self._embedding_refused_for(asset))
                    or not self._may_be_current(asset, path)):
                return {**plan, "action": "write", "embedded_current": False}
            data = self._gather_write_tags_data(con, asset_id, read_file=False)
        fingerprint = self._write_tags_fingerprint(data, mode)
        if not pending and self._tags_already_written(data["asset"], fingerprint, path):
            return {**plan, "action": "current"}
        # Trying the same tags on the same damaged file would be refused again.
        if (not edits and self._embedding_refused_for(data["asset"]) == fingerprint
                and self._may_be_current(data["asset"], path)
                and path.with_suffix(".xmp").is_file()):
            return {**plan, "action": "current"}
        # Only the sidecar choice changed since the last write: the tags inside
        # the photo are already these, so the photo is not rewritten or copied
        # -- its sidecar is just written or moved aside.
        embedded_current = not pending and embed and any(
            self._tags_already_written(
                data["asset"], self._write_tags_fingerprint(data, earlier), path)
            for earlier in ("embedded", "both"))
        return {**plan, "action": "write", "fingerprint": fingerprint,
                "embedded_current": embedded_current}

    @staticmethod
    def _mark_names_published(con, asset_ids) -> None:
        """Record that these photos' confirmed names are in their files."""
        now = utc_now()
        con.executemany(
            """UPDATE asset_people SET published_at=?
               WHERE asset_id=? AND state='confirmed' AND published_at IS NULL""",
            [(now, int(asset_id)) for asset_id in asset_ids],
        )

    def _start_write_tags_check(self, body):
        scope = str(body.get("scope", "all"))
        write_mode = str(body.get("write_mode", "") or "")
        settings = publish_write_settings()
        key = self._write_tags_plan_key(scope, write_mode, settings)
        asset_ids = self._write_tags_candidates(scope)
        total = len(asset_ids)
        SearchHandler.write_tags_plan = None
        if not total:
            SearchHandler.write_tags_job = {
                "state": "complete", "message": "Nothing to write — no photos carry tags yet.",
                "total": 0, "done": 0, "written": 0,
                "failed": [], "fell_back": [], "incomplete": [],
            }
            console_log("Write outstanding tags: finished — nothing to write, no photos carry tags yet")
            return self.send_json({"ok": True, "total": 0})

        action = Action("Check which photos need tags written", f"{total:,} tagged photos")
        started_at = utc_now()
        SearchHandler.write_tags_cancel.clear()

        def report(state: str, message: str, done: int, up_to_date: int, skipped: list,
                   **extra) -> None:
            with SearchHandler.write_tags_lock:
                SearchHandler.write_tags_job = {
                    "state": state, "phase": "checking", "message": message,
                    "total": total, "done": done, "written": 0, "up_to_date": up_to_date,
                    "failed": [], "fell_back": [], "incomplete": [], "skipped": list(skipped),
                    "sidecars_removed": 0, "started_at": started_at, **extra,
                }

        report("running", f"Checking which of {total:,} photos need writing…", 0, 0, [])

        def check():
            needed: list[int] = []
            copied: list[str] = []
            skipped: list[dict] = []
            settled: list[int] = []
            done_with: list[int] = []
            up_to_date = 0
            # One connection for the whole check: opening the library once per
            # photo costs far more than the questions asked of it.
            with self.db() as con:
                unwritten_names = {row[0] for row in con.execute(
                    """SELECT DISTINCT asset_id FROM asset_people
                       WHERE state='confirmed' AND published_at IS NULL""")}
                queued = {row[0]: row[1] for row in con.execute(
                    "SELECT asset_id, token FROM tag_write_queue")}
                for index, asset_id in enumerate(asset_ids, 1):
                    if SearchHandler.write_tags_cancel.is_set():
                        action.cancelled(f"{index - 1:,} of {total:,} photos checked, nothing written")
                        report("cancelled", "Stopped checking. Nothing was written.",
                               index - 1, up_to_date, skipped)
                        return
                    try:
                        plan = self._plan_tag_write(con, int(asset_id), write_mode, settings, False)
                    except Exception:
                        # The run meets the same problem and reports it by name.
                        needed.append(asset_id)
                    else:
                        if plan["action"] != "write" and asset_id in queued:
                            done_with.append(asset_id)
                        if plan["action"] == "skip":
                            skipped.append({"path": plan["asset"]["relative_path"],
                                            "error": plan["reason"]})
                        elif plan["action"] == "current":
                            up_to_date += 1
                            if asset_id in unwritten_names:
                                settled.append(asset_id)
                        else:
                            needed.append(asset_id)
                            if plan["embed"] and not plan["embedded_current"]:
                                copied.append(str(plan["path"]))
                    action.progress(f"{index:,} of {total:,} photos checked")
                    if index % 250 == 0 or index == total:
                        report("running", f"Checking which photos need writing… {index:,} of {total:,}",
                               index, up_to_date, skipped)
                self._mark_names_published(con, settled)
                for asset_id in done_with:
                    tag_queue.finished(con, asset_id, queued[asset_id])

            # Newly named people go first, so stopping a long run early still
            # leaves those written.
            needed.sort(key=lambda asset_id: asset_id not in unwritten_names)
            new_names = sum(asset_id in unwritten_names for asset_id in needed)

            current = (f"{up_to_date:,} photo{'s' if up_to_date != 1 else ''} "
                       "already had these tags")
            action.finish(f"{len(needed):,} of {total:,} photos need writing, {current}")
            if not needed:
                report("complete", f"Nothing to write — {current}.", total, up_to_date, skipped,
                       needs_writing=0)
                return
            # Every photo about to be rewritten is copied first, whether or not
            # it has been written before. Unless the copies are kept, only one
            # exists at a time.
            keep = keep_write_copies()
            estimate = (metadata_backups.estimate_required_bytes if keep
                        else metadata_backups.largest_file_bytes)
            required = estimate(copied) if copied else 0
            space = (metadata_backups.space_check(metadata_backup_root(), required) if copied
                     else {"ok": True, "free_bytes": 0, "shortfall_bytes": 0})
            with SearchHandler.write_tags_lock:
                SearchHandler.write_tags_plan = {
                    "key": key, "ids": needed, "up_to_date": up_to_date, "skipped": skipped,
                    "copies": len(copied), "required_bytes": required, "keep": keep,
                }
            message = (f"{len(needed):,} of {total:,} photos need writing. "
                       "Nothing has been written yet.")
            if not space["ok"]:
                message = self._write_tags_space_message(len(needed), required, space, keep)
            report("ready", message, total, up_to_date, skipped,
                   needs_writing=len(needed), space_ok=bool(space["ok"]),
                   keep_copies=keep, new_names=new_names,
                   required_human=metadata_backups.human_bytes(required) if copied else "",
                   free_human=metadata_backups.human_bytes(space["free_bytes"]) if copied else "")

        self._start_write_tags_thread(check, action, "Checking photos stopped part way")
        self.send_json({"ok": True, "state": "running", "total": total}, 202)

    @staticmethod
    def _write_tags_space_message(count: int, required: int, space: dict, keep: bool) -> str:
        purpose = "for safety copies" if keep else "for one safety copy at a time"
        return (
            f"Not enough disk space. Writing tags to {count:,} photos needs about "
            f"{metadata_backups.human_bytes(required)} {purpose}, and there is "
            f"{metadata_backups.human_bytes(space['free_bytes'])} free — "
            f"{metadata_backups.human_bytes(space['shortfall_bytes'])} short. "
            "Clear old safety copies on the Scan your photos page, free up space, "
            "or write sidecar files instead, which does not copy anything: in Settings, "
            "turn off \"Embed tags in photo files\" and turn on sidecar files for your file types."
        )

    def _start_write_tags_thread(self, work, action, stopped: str) -> None:
        def run_to_the_end():
            try:
                work()
            except BaseException as exc:
                reason = str(exc) or type(exc).__name__
                action.failed(reason)
                with SearchHandler.write_tags_lock:
                    SearchHandler.write_tags_job = {
                        **SearchHandler.write_tags_job,
                        "state": "error",
                        "message": f"{stopped}: {reason}",
                    }
                if not isinstance(exc, Exception):
                    raise

        threading.Thread(target=run_to_the_end, name="LensLedger-write-tags", daemon=True).start()

    def _start_write_tags_batch(self, body):
        scope = str(body.get("scope", "all"))
        write_mode = str(body.get("write_mode", "") or "")
        settings = publish_write_settings()
        checked = SearchHandler.write_tags_plan
        if not checked or checked["key"] != self._write_tags_plan_key(scope, write_mode, settings):
            raise ValueError("The list of photos to write is out of date. "
                             "Click \"Write outstanding tags\" to check the photos again.")
        asset_ids = list(checked["ids"])
        total = len(asset_ids)

        # Embedded writes copy each photo before touching it. Checking for room
        # once here beats discovering it photo by photo with a full disk.
        keep = checked["keep"]
        if checked["copies"]:
            required = checked["required_bytes"]
            space = metadata_backups.space_check(metadata_backup_root(), required)
            if not space["ok"]:
                raise ValueError(self._write_tags_space_message(total, required, space, keep))
            console_log(
                f"Write outstanding tags: safety copies will need about "
                f"{metadata_backups.human_bytes(required)}"
                f"{'' if keep else ' at a time'}; "
                f"{metadata_backups.human_bytes(space['free_bytes'])} free."
            )

        action = Action(
            "Write outstanding tags",
            f"{total:,} photos, " + (f"write mode: {write_mode}" if write_mode
                                     else describe_write_settings(settings)),
        )
        started_at = utc_now()
        SearchHandler.write_tags_cancel.clear()
        with SearchHandler.write_tags_lock:
            SearchHandler.write_tags_plan = None
            SearchHandler.write_tags_job = {
                "state": "running", "phase": "writing",
                "message": f"Writing tags to {total:,} photos…",
                "total": total, "done": 0, "written": 0, "up_to_date": 0,
                "failed": [], "fell_back": [], "incomplete": [], "skipped": list(checked["skipped"]),
                "sidecars_removed": 0, "started_at": started_at,
            }

        def run():
            written = 0
            up_to_date = 0
            sidecars_removed = 0
            failed: list[dict] = []
            fell_back: list[dict] = []
            incomplete: list[dict] = []
            skipped: list[dict] = list(checked["skipped"])
            cancelled = False
            index = 0
            for index, asset_id in enumerate(asset_ids, 1):
                if SearchHandler.write_tags_cancel.is_set():
                    cancelled = True
                    break
                outcome = self._new_outcome(f"photo {asset_id}")
                error = ""
                try:
                    self._write_one_photo(int(asset_id), write_mode, settings, keep, outcome)
                except Exception as exc:
                    error = str(exc)
                relative = outcome["path"]
                if outcome["fell_back"]:
                    fell_back.append({"path": relative, "error": outcome["fell_back"]})
                    action.note(f"{relative} — {outcome['fell_back']}")
                incomplete.extend({"path": relative, "error": item} for item in outcome["incomplete"])
                for note in outcome["notes"]:
                    action.note(f"{relative} — {note}")
                sidecars_removed += outcome["sidecars_removed"]
                if error:
                    with self.db() as con:
                        cut_off = tag_queue.cut_off_state(con, int(asset_id))
                    failed.append({"asset_id": asset_id, "path": relative,
                                   "reason": error, "error": error,
                                   **explain_failure(error, relative), **cut_off})
                    action.failure(relative, error)
                elif outcome["status"] == "written":
                    written += 1
                elif outcome["status"] == "current":
                    up_to_date += 1
                elif outcome["status"] == "skipped":
                    skipped.append({"path": relative, "error": outcome["reason"]})
                elif outcome["refused"]:
                    action.failure(relative, outcome["refused"])
                error = error or (outcome["reason"] if outcome["status"] == "blocked" else "")
                if error:
                    self._note_write_failure(int(asset_id), error)
                action.progress(f"{written:,} of {total:,} photos written")
                progress = f"Wrote {written:,} of {total:,} photos…"
                if up_to_date:
                    progress += f" ({up_to_date:,} already up to date)"
                with SearchHandler.write_tags_lock:
                    SearchHandler.write_tags_job = {
                        "state": "running", "phase": "writing",
                        "message": progress,
                        "total": total, "done": index, "written": written, "up_to_date": up_to_date,
                        "failed": list(failed), "fell_back": list(fell_back),
                        "incomplete": list(incomplete), "skipped": list(skipped),
                        "sidecars_removed": sidecars_removed, "started_at": started_at,
                    }

            # Photos the check left out count as left alone too.
            left_alone = checked["up_to_date"] + up_to_date
            summary_parts = [f"{written:,} of {total:,} photos written"]
            if left_alone:
                summary_parts.append(f"{left_alone:,} already up to date")
            if fell_back:
                summary_parts.append(f"{len(fell_back):,} got a sidecar file instead")
            if incomplete:
                summary_parts.append(f"{len(incomplete):,} could not carry everything")
            if skipped:
                summary_parts.append(f"{len(skipped):,} skipped by the sidecar settings")
            if sidecars_removed:
                summary_parts.append(f"{sidecars_removed:,} old sidecar files moved to the safety copies")
            if failed:
                summary_parts.append(f"{len(failed):,} failed")
            summary = ", ".join(summary_parts)
            if cancelled:
                action.cancelled(summary + ". Nothing was left half-written.")
                message = f"Stopped after {written:,} of {total:,} photos. Nothing was left half-written."
            else:
                action.finish(summary)
                message = f"Wrote tags to {written:,} of {total:,} photos."
            if left_alone:
                message += (f" {left_alone:,} already had these tags and were skipped."
                            if not cancelled else
                            f" {left_alone:,} already had these tags.")
            if sidecars_removed:
                message += (f" Moved {sidecars_removed:,} old sidecar file"
                            f"{'s' if sidecars_removed != 1 else ''} to the safety copies.")
            pruned = prune_metadata_backups()
            if pruned["removed"]:
                console_log(
                    f"Photo safety copies: cleared {pruned['removed']:,} past the retention limit, "
                    f"freeing {metadata_backups.human_bytes(pruned['freed_bytes'])}"
                )
            with SearchHandler.write_tags_lock:
                SearchHandler.write_tags_job = {
                    "state": "cancelled" if cancelled else "complete",
                    "message": message,
                    "total": total, "done": index if cancelled else total, "written": written,
                    "up_to_date": left_alone, "failed": failed, "fell_back": fell_back, "incomplete": incomplete,
                    "skipped": skipped, "sidecars_removed": sidecars_removed, "started_at": started_at,
                }

        self._start_write_tags_thread(run, action, "Writing tags stopped part way")
        self.send_json({"ok": True, "state": "running", "total": total}, 202)

    @staticmethod
    def _new_outcome(path: str) -> dict:
        return {"status": "", "path": path, "reason": "", "refused": "", "fell_back": "",
                "incomplete": [], "notes": [], "sidecars_removed": 0}

    def _write_one_photo(self, asset_id: int, write_mode: str, settings: dict, keep: bool,
                         outcome: dict) -> None:
        """Write one photo's tags the way Settings (or write_mode) says, and record it.

        "Write outstanding tags" and the automatic writer both come through
        here. `outcome`, from _new_outcome, is filled in as the write goes, so
        it says what happened even when this raises. Its "status" ends as
        "written", "current" (the photo already had these tags), "skipped"
        (Settings give it nowhere to go) or "blocked" (nothing could be
        recorded, for the reason in "reason").
        """
        with SearchHandler.photo_file_lock:
            with self.db() as con:
                spare_copy = self._write_photo_tags(con, asset_id, write_mode, settings, keep, outcome)
            # Only once the write is recorded: until then the copy is what an
            # interrupted write is put back from.
            if spare_copy:
                metadata_backups.discard(metadata_backup_root(), spare_copy)

    def _write_photo_tags(self, con, asset_id: int, write_mode: str, settings: dict, keep: bool,
                          outcome: dict) -> Path | None:
        """The body of _write_one_photo. Returns a safety copy no longer needed."""
        # Writing over an unfinished write that may have damaged the photo would
        # take the safety copy of the damage.
        cut_off = settle_unfinished_writes_of(con, self.library_root, asset_id)
        con.commit()
        if cut_off:
            raise ValueError(cut_off)
        token = tag_queue.token_for(con, asset_id)
        asset = self.get_active_asset(con, asset_id)
        relative = outcome["path"] = asset["relative_path"]
        plan = self._plan_tag_write(con, asset_id, write_mode, settings)
        data = plan["data"]
        path = data["path"]
        if plan["action"] == "skip":
            tag_queue.finished(con, asset_id, token)
            outcome.update(status="skipped", reason=plan["reason"])
            return None
        if plan["action"] == "current":
            self._record_written(con, asset_id, token, data["edit_ids"])
            outcome["status"] = "current"
            return None
        if not path.is_file():
            raise ValueError(f"{data['asset']['filename']} is no longer on disk")
        fingerprint = plan["fingerprint"]
        embedded_current = plan["embedded_current"]
        embed, sidecar = plan["embed"], plan["sidecar"]
        if write_mode in ("embedded", "both") and path.suffix.lower() not in PUBLISHABLE_EXTENSIONS:
            suffix = path.suffix or "this file type"
            outcome["fell_back"] = (f"{suffix} files cannot carry embedded tags — "
                                    "a sidecar file was written next to it instead")

        spare_copy = None
        sidecar_blocked = False
        refused_for = ""
        if sidecar:
            try:
                write_photo_sidecar(path, data)
            except SidecarRefused as refused:
                outcome["incomplete"].append(f"sidecar file — {refused}")
                outcome["notes"].append(str(refused))
                if not embed:
                    outcome.update(status="blocked", reason=f"sidecar file — {refused}")
                    return None
                # The photo itself is still written, and is recorded as
                # embedded only, so a later run tries the sidecar again.
                sidecar_blocked = True
                fingerprint = self._write_tags_fingerprint(data, "embedded")
            else:
                if not embed:
                    self._mark_description_written(con, asset_id, data)
        if embedded_current:
            if not sidecar and retire_sidecar(path, relative):
                outcome["sidecars_removed"] += 1
        elif embed:
            try:
                result = self._write_embedded_metadata(con, asset_id, data)
                if not keep and result["verified"]:
                    spare_copy = result["backup"]
                if not sidecar and retire_sidecar(path, relative):
                    outcome["sidecars_removed"] += 1
            except EmbeddingRefused as refused:
                if sidecar_blocked:
                    reason = f"{refused}, and no sidecar file was written either"
                    outcome["incomplete"].append(reason)
                    outcome.update(status="blocked", reason=reason,
                                   refused=f"{refused}; no sidecar file was written either")
                    return None
                if not sidecar:
                    try:
                        write_photo_sidecar(path, data)
                    except SidecarRefused as no_sidecar:
                        reason = f"{refused}, and the sidecar file was not written — {no_sidecar}"
                        outcome["incomplete"].append(reason)
                        outcome.update(status="blocked", reason=reason,
                                       refused=f"{refused}; {no_sidecar}")
                        return None
                outcome["fell_back"] = f"{refused} — a sidecar file was written next to it instead"
                refused_for = fingerprint
                fingerprint = self._write_tags_fingerprint(data, "sidecar")
                result = {"not_written": []}
            outcome["incomplete"].extend(
                f"{item['category']} — {item['reason']}" for item in result["not_written"])
        stat = path.stat()
        record = {"fingerprint": fingerprint, "size": stat.st_size,
                  "mtime_ns": stat.st_mtime_ns, "at": utc_now()}
        if refused_for:
            record["refused"] = refused_for
        con.execute("UPDATE assets SET tags_written=? WHERE id=?", (json.dumps(record), asset_id))
        self._record_written(con, asset_id, token, data["edit_ids"])
        outcome["status"] = "current" if embedded_current else "written"
        return spare_copy

    def _record_written(self, con, asset_id: int, token: str, edit_ids) -> None:
        """A write has carried out these edits. Unless the photo has changed
        again since it began, it has nothing left waiting."""
        tag_queue.edits_done(con, edit_ids)
        if tag_queue.unchanged(con, asset_id, token):
            self._mark_names_published(con, [asset_id])
            tag_queue.finished(con, asset_id, token)

    def _note_write_failure(self, asset_id: int, reason: str) -> None:
        try:
            with self.db() as con:
                tag_queue.note_failure(con, asset_id, reason)
        except sqlite3.Error as exc:
            console_log(f"Write outstanding tags: could not record a failure — {exc}")

    # ------------------------------------------------------- automatic writing
    def _queue_writes(self, con, asset_ids) -> dict[int, str]:
        """Have these photos written shortly, unless automatic writing is off.
        Part of the caller's change. Returns tag_queue.add's answer."""
        if not auto_write_enabled():
            return {}
        fresh = tag_queue.add(con, asset_ids)
        if SearchHandler.tag_writer:
            SearchHandler.tag_writer.wake()
        return fresh

    @classmethod
    def _auto_write_pause(cls) -> str:
        """Why the automatic writer is waiting, in the words the user knows, or ""."""
        with cls.write_tags_lock:
            if cls.write_tags_job.get("state") == "running":
                return "Write outstanding tags is running"
        # A folder scan matches moved photos by what their files hold.
        with cls.library_lock:
            if cls.library_job.get("state") in ("scanning", "cancelling"):
                return "the photo folder is being scanned"
        if getattr(cls, "restart_requested", False):
            return "LensLedger is restarting"
        return ""

    @classmethod
    def auto_write_step(cls, now: float | None = None) -> float | None:
        """Write the next queued photo that is due. Returns how many seconds to
        wait before the next call, or None when nothing is waiting."""
        if not auto_write_enabled() or not cls.library_is_chosen():
            return None
        library = cls.current_library
        root, database = library
        if not database.is_file() or not root.is_dir():
            return None
        if cls._auto_write_pause():
            return 1.0
        # A handler with no request behind it, fixed to this library however the
        # open one changes during the write.
        worker = cls.__new__(cls)
        worker.library_root, worker.db_path = library
        now = time.time() if now is None else now
        # The catalog is opened under the lock too, so that nothing replacing
        # it finds this holding it open.
        with cls.photo_file_lock:
            if cls._auto_write_pause() or cls.current_library != library:
                return 1.0
            with connect(database) as con:
                due = tag_queue.next_due(con, now) is not None
                wait = None if due else tag_queue.seconds_until_next(con, now)
            if due:
                worker._auto_write_next(now)
                return 0.05
        if wait is None:
            cls._prune_after_auto_writes()
        return wait

    def _auto_write_next(self, now: float) -> None:
        with self.db() as con:
            due = tag_queue.next_due(con, now)
            if due is None:
                return
            asset_id, token = int(due["asset_id"]), due["token"]
            relative = self.get_active_asset(con, asset_id)["relative_path"]
        outcome = self._new_outcome(relative)
        try:
            self._write_one_photo(asset_id, "", publish_write_settings(), keep_write_copies(), outcome)
            reason = outcome["reason"] if outcome["status"] == "blocked" else ""
        except Exception as exc:
            reason = str(exc) or type(exc).__name__
        if reason:
            with self.db() as con:
                again = tag_queue.failed(con, asset_id, token, reason, now)
            console_log(f"Automatic tag writing: {relative} — not written — {reason}"
                        + (" (will try again)" if again else ""))
            return
        SearchHandler.auto_write_unpruned = True
        for note in [outcome["fell_back"], *outcome["incomplete"]]:
            if note:
                console_log(f"Automatic tag writing: {relative} — {note}")
        if outcome["status"] == "written":
            console_log(f"Automatic tag writing: wrote {relative}")
        elif outcome["status"] == "skipped":
            console_log(f"Automatic tag writing: {relative} — not written — {outcome['reason']}")

    @staticmethod
    def _prune_after_auto_writes() -> None:
        if not SearchHandler.auto_write_unpruned:
            return
        SearchHandler.auto_write_unpruned = False
        pruned = prune_metadata_backups()
        if pruned["removed"]:
            console_log(
                f"Photo safety copies: cleared {pruned['removed']:,} past the retention limit, "
                f"freeing {metadata_backups.human_bytes(pruned['freed_bytes'])}"
            )

    def write_queue_status(self, params):
        """What is waiting to be written automatically, and what could not be."""
        answer = {"auto": auto_write_enabled(), "waiting": 0, "failed": 0, "paused": ""}
        detail = params.get("detail", [""])[0] == "1"
        if detail:
            answer["failures"] = []
        # Opening a catalog that does not exist yet would create one.
        if Path(self.db_path).is_file():
            with self.db() as con:
                answer.update(tag_queue.counts(con))
                if detail:
                    answer["failures"] = tag_queue.failures(con)
        if answer["auto"] and answer["waiting"]:
            answer["paused"] = self._auto_write_pause()
        self.send_json(answer)

    def retry_write(self, body):
        """Try a photo listed as not written again."""
        asset_id = int(body["id"])
        with self.db() as con:
            self.get_active_asset(con, asset_id)
            self._queue_writes(con, [asset_id])
        self.send_json({"ok": True})

    # ------------------------------------------------------- garbled keywords
    def garbled_keywords_status(self, params):
        with SearchHandler.keyword_cleanup_lock:
            job = dict(SearchHandler.keyword_cleanup_job)
        if job.pop("library", str(self.db_path)) != str(self.db_path):
            job = {"state": "idle", "message": ""}
        # Counting goes through the whole tag list, so only some requests ask.
        if params.get("count", [""])[0] == "1":
            job["candidates"] = 0
            if Path(self.db_path).is_file():
                with self.db() as con:
                    job["candidates"] = len(garbled_keywords.candidate_assets(con))
        self.send_json(job)

    def garbled_keywords_cancel(self, _body):
        with SearchHandler.keyword_cleanup_lock:
            if SearchHandler.keyword_cleanup_job.get("state") != "running":
                raise ValueError("The garbled keyword cleanup is not running")
            SearchHandler.keyword_cleanup_cancel.set()
            SearchHandler.keyword_cleanup_job["message"] = "Stopping after the current photo…"
        self.send_json({"ok": True, "state": "cancelling"}, 202)

    def _keyword_cleanup_worker(self):
        """A handler with no request behind it, fixed to this library however
        the open one changes while it works."""
        worker = SearchHandler.__new__(SearchHandler)
        worker.library_root, worker.db_path = self.library_root, self.db_path
        return worker

    @staticmethod
    def _refuse_second_keyword_cleanup() -> None:
        if SearchHandler.keyword_cleanup_job.get("state") == "running":
            raise ValueError("The garbled keyword cleanup is already running")

    def _report_keyword_cleanup(self, state: str, phase: str, message: str, **extra) -> None:
        with SearchHandler.keyword_cleanup_lock:
            SearchHandler.keyword_cleanup_job = {
                "state": state, "phase": phase, "message": message,
                "library": str(self.db_path), **extra,
            }

    def _start_keyword_cleanup_thread(self, work, action, phase: str) -> None:
        def run_to_the_end():
            try:
                work()
            except BaseException as exc:
                reason = str(exc) or type(exc).__name__
                action.failed(reason)
                self._report_keyword_cleanup("error", phase, f"Stopped part way: {reason}")
                if not isinstance(exc, Exception):
                    raise

        threading.Thread(target=run_to_the_end, name="LensLedger-garbled-keywords",
                         daemon=True).start()

    def garbled_keywords_check(self, _body):
        """List what could be removed. Reads photos and writes nothing."""
        worker = self._keyword_cleanup_worker()
        with SearchHandler.keyword_cleanup_lock:
            self._refuse_second_keyword_cleanup()
            with self.db() as con:
                asset_ids = garbled_keywords.candidate_assets(con)
            total = len(asset_ids)
            SearchHandler.keyword_cleanup_cancel.clear()
            SearchHandler.keyword_cleanup_plan = None
            SearchHandler.keyword_cleanup_job = {
                "state": "running", "phase": "checking", "total": total, "done": 0,
                "message": f"Checking {total:,} photos…", "library": str(self.db_path),
            }
        action = Action("Check photos for garbled keywords",
                        f"{total:,} photos listed by the database")

        def check():
            planned: dict[int, set[str]] = {}
            items: list[dict] = []
            left: list[dict] = []
            skipped: list[dict] = []
            required = 0
            for index, asset_id in enumerate(asset_ids, 1):
                if SearchHandler.keyword_cleanup_cancel.is_set():
                    action.cancelled(
                        f"{index - 1:,} of {total:,} photos checked, nothing written")
                    worker._report_keyword_cleanup(
                        "cancelled", "checking", "Stopped checking. Nothing was written.")
                    return
                relative = f"photo {asset_id}"
                try:
                    with SearchHandler.photo_file_lock:
                        with worker.db() as con:
                            relative = worker.get_active_asset(con, asset_id)["relative_path"]
                            look = worker._look_for_garbled(con, asset_id)
                        size = look["path"].stat().st_size
                except Exception as exc:
                    skipped.append({"path": relative, "error": str(exc)})
                    action.failure(relative, str(exc))
                else:
                    if look["remove"]:
                        required += size
                        planned[asset_id] = set(look["remove"])
                        items.append({"path": relative, "remove": [
                            {"keyword": copy, "original": name}
                            for copy, name in look["remove"].items()]})
                    left.extend({
                        "path": relative,
                        "error": f"“{copy}” is also a tag or person that LensLedger "
                                 "would write back",
                    } for copy in look["left"])
                action.progress(f"{index:,} of {total:,} photos checked")
                worker._report_keyword_cleanup(
                    "running", "checking", f"Checking photos… {index:,} of {total:,}",
                    total=total, done=index)

            count = sum(len(copies) for copies in planned.values())
            found = (f"{count:,} garbled keyword{'s' if count != 1 else ''} in "
                     f"{len(planned):,} photo{'s' if len(planned) != 1 else ''}")
            action.finish(f"{found} can be removed, nothing written")
            report = {"total": total, "done": total, "items": items, "left": left,
                      "skipped": skipped, "photos": len(planned), "keywords": count}
            if not planned:
                worker._report_keyword_cleanup(
                    "complete", "checking",
                    "No garbled keywords to remove in the photos checked.", **report)
                return
            # Every copy is kept, so there has to be room for all of them.
            space = metadata_backups.space_check(metadata_backup_root(), required)
            keep_days, max_bytes = backup_retention_settings()
            message = f"Found {found}. Nothing has been written yet."
            if not space["ok"]:
                message = (
                    f"Found {found}. Not enough disk space for the safety copies — "
                    f"{metadata_backups.human_bytes(space['shortfall_bytes'])} short. Nothing "
                    "has been written. Clear old safety copies on the Scan your photos page, "
                    "or free up space, then check again.")
            with SearchHandler.keyword_cleanup_lock:
                SearchHandler.keyword_cleanup_plan = {
                    "library": str(worker.db_path), "photos": planned,
                    "required_bytes": required, "left": left, "skipped": skipped,
                }
            worker._report_keyword_cleanup(
                "ready", "checking", message, **report,
                space_ok=bool(space["ok"]),
                required_human=metadata_backups.human_bytes(required),
                free_human=metadata_backups.human_bytes(space["free_bytes"]),
                keep_days=keep_days,
                limit_human=metadata_backups.human_bytes(max_bytes) if max_bytes else "",
                over_limit=bool(max_bytes and required > max_bytes))

        worker._start_keyword_cleanup_thread(check, action, "checking")
        self.send_json({"ok": True, "state": "running", "total": total}, 202)

    def garbled_keywords_remove(self, _body):
        """Remove what the last check listed, and nothing else."""
        worker = self._keyword_cleanup_worker()
        with SearchHandler.keyword_cleanup_lock:
            self._refuse_second_keyword_cleanup()
            plan = SearchHandler.keyword_cleanup_plan
            if not plan or plan["library"] != str(self.db_path):
                raise ValueError('Click "Check photos" first, so there is a current list '
                                 "to remove.")
            space = metadata_backups.space_check(metadata_backup_root(), plan["required_bytes"])
            if not space["ok"]:
                raise ValueError(
                    "Not enough disk space for the safety copies — "
                    f"{metadata_backups.human_bytes(space['shortfall_bytes'])} short.")
            total = len(plan["photos"])
            SearchHandler.keyword_cleanup_cancel.clear()
            SearchHandler.keyword_cleanup_plan = None
            SearchHandler.keyword_cleanup_job = {
                "state": "running", "phase": "removing", "total": total, "done": 0,
                "message": f"Removing garbled keywords from {total:,} photos…",
                "library": str(self.db_path),
            }
        action = Action("Remove garbled keywords", f"{total:,} photos")

        def remove():
            cancel = SearchHandler.keyword_cleanup_cancel
            changed = 0
            removed = 0
            done = 0
            failed: list[dict] = []

            def report(state: str, message: str) -> None:
                worker._report_keyword_cleanup(
                    state, "removing", message, total=total, done=done, photos=changed,
                    keywords=removed, failed=list(failed), left=plan["left"],
                    skipped=plan["skipped"])

            for asset_id, listed in plan["photos"].items():
                relative = f"photo {asset_id}"
                while not cancel.is_set():
                    with SearchHandler.photo_file_lock:
                        # The same things the automatic writer waits for.
                        pause = SearchHandler._auto_write_pause()
                        if not pause:
                            try:
                                with worker.db() as con:
                                    relative = worker.get_active_asset(
                                        con, asset_id)["relative_path"]
                                    count = worker._remove_garbled_from_photo(
                                        con, asset_id, listed)
                            except Exception as exc:
                                reason = str(exc) or type(exc).__name__
                                failed.append({"path": relative, "error": reason,
                                               **explain_failure(reason, relative)})
                                action.failure(relative, reason)
                            else:
                                if count:
                                    changed += 1
                                    removed += count
                                    action.note(f"{relative} — removed {count:,}")
                            done += 1
                            break
                    report("running", f"On hold while {pause}.")
                    cancel.wait(1.0)
                if cancel.is_set():
                    break
                report("running", f"Removing garbled keywords… {done:,} of {total:,} photos")

            summary = (f"Removed {removed:,} garbled keyword{'s' if removed != 1 else ''} from "
                       f"{changed:,} photo{'s' if changed != 1 else ''}.")
            if failed:
                summary += f" {len(failed):,} could not be changed."
            stopped = done < total
            if stopped:
                summary = f"Stopped after {done:,} of {total:,} photos. {summary}"
                action.cancelled(summary)
            else:
                action.finish(summary)
            pruned = prune_metadata_backups()
            if pruned["removed"]:
                console_log(
                    f"Photo safety copies: cleared {pruned['removed']:,} past the retention "
                    f"limit, freeing {metadata_backups.human_bytes(pruned['freed_bytes'])}"
                )
            report("cancelled" if stopped else "complete", summary)

        worker._start_keyword_cleanup_thread(remove, action, "removing")
        self.send_json({"ok": True, "state": "running", "total": total}, 202)

    @staticmethod
    def _values_as_stored(value) -> list[str]:
        """A field's values exactly as read, untrimmed."""
        if value is None:
            return []
        return [str(item) for item in value] if isinstance(value, list) else [str(value)]

    def _look_for_garbled(self, con, asset_id: int) -> dict:
        """What the photo's keyword fields hold, and which values in them are
        garbled copies. "remove" can be taken out; "left" would come straight
        back with the next write. Raises when the photo cannot be rewritten."""
        asset = self.get_active_asset(con, asset_id)
        path = (self.library_root / Path(asset["relative_path"])).resolve()
        path.relative_to(self.library_root)
        if path.suffix.lower() not in PUBLISHABLE_EXTENSIONS:
            raise ValueError("LensLedger does not write inside this type of file")
        if not path.is_file():
            raise ValueError("The file is no longer on disk")
        if is_cloud_placeholder(path.stat(), path):
            raise ValueError("The file is stored online only and is not on this computer")
        cut_off = settle_unfinished_writes_of(con, self.library_root, asset_id)
        if cut_off:
            raise ValueError(f"{cut_off} The choice is on the Scan your photos page.")
        values = _exiftool_values(path)
        values.pop("SourceFile", None)
        fields = {field: self._values_as_stored(values.get(field))
                  for field in garbled_keywords.KEYWORD_FIELDS}
        people = self._values_as_stored(values.get(garbled_keywords.PEOPLE_FIELD))
        found = garbled_keywords.find_garbled(
            [value for held in fields.values() for value in held], people)
        returning = self._names_a_write_would_add(con, asset, people) if found else set()
        remove: dict[str, str] = {}
        left: dict[str, str] = {}
        for copy, name in found.items():
            (left if copy.strip().casefold() in returning else remove)[copy] = name
        return {"asset": asset, "path": path, "values": values, "fields": fields,
                "remove": remove, "left": left}

    def _names_a_write_would_add(self, con, asset, file_people: list[str]) -> set[str]:
        """Names the next write would put among the photo's keywords from
        somewhere other than its keyword fields, casefolded."""
        asset_id = int(asset["id"])
        excluded = {row[0].casefold() for row in con.execute(
            "SELECT tag FROM asset_tag_exclusions WHERE relative_path=?", (asset["relative_path"],)
        )}
        edits = self._name_edits(tag_queue.edits(con, asset_id))
        names = [row[0] for row in con.execute(
            """SELECT t.name FROM asset_tags at JOIN tags t ON t.id=at.tag_id
               WHERE at.asset_id=?
                     AND at.source NOT IN ('subject','embedded_xmp','embedded_people')
               UNION SELECT p.name FROM asset_people ap JOIN people p ON p.id=ap.person_id
               WHERE ap.asset_id=? AND ap.state='confirmed'""", (asset_id, asset_id))]
        for person in file_people:
            edit = edits.get(person.strip().casefold())
            if edit is None or edit["person"]:
                names.append(person.strip())
        names += [edit["name"] for edit in edits.values() if edit["keyword"] or edit["person"]]
        return {name.casefold() for name in names} - excluded

    def _up_to_date_tags(self, con, asset, path: Path) -> dict | None:
        """The tags the photo was last written with, when nothing is waiting to
        be written into it; otherwise None."""
        asset_id = int(asset["id"])
        if (tag_queue.token_for(con, asset_id) or tag_queue.edits(con, asset_id)
                or not self._may_be_current(asset, path)):
            return None
        data = self._gather_write_tags_data(con, asset_id, read_file=False)
        if data["description_pending"]:
            return None
        # A sidecar-only record says nothing about what is inside the photo.
        written = any(self._tags_already_written(
            asset, self._write_tags_fingerprint(data, mode), path)
            for mode in ("embedded", "both"))
        return data if written else None

    def _remove_garbled_from_photo(self, con, asset_id: int, listed: set[str]) -> int:
        """Take the listed garbled keywords out of one photo. Returns how many
        were still there to remove. The caller holds photo_file_lock."""
        look = self._look_for_garbled(con, asset_id)
        remove = {copy: name for copy, name in look["remove"].items() if copy in listed}
        if not remove:
            return 0
        asset, path = look["asset"], look["path"]
        stat = path.stat()
        changed_outside = ((stat.st_size, stat.st_mtime_ns)
                           != (asset["size_bytes"], asset["mtime_ns"]))
        written = self._up_to_date_tags(con, asset, path)
        taken = {field: [value for value in values if value in remove]
                 for field, values in look["fields"].items()}
        kept = {field: [value for value in values if value not in remove]
                for field, values in look["fields"].items()}

        timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        relative = Path(asset["relative_path"])
        backup = (metadata_backup_root() / relative.parent / metadata_backups.backup_name(
            relative.stem, "before-keyword-cleanup-", timestamp, relative.suffix)).resolve()
        backup.relative_to(metadata_backup_root().resolve())
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not metadata_backups.space_check(metadata_backup_root(), stat.st_size)["ok"]:
            raise ValueError("Not enough free space for a safety copy")
        before_pixels = _pixel_hash(path)
        shutil.copy2(path, backup)
        if metadata_backups.file_digest(backup) != metadata_backups.file_digest(path):
            backup.unlink(missing_ok=True)
            raise ValueError("The safety backup could not be verified")
        publication_id = int(con.execute(
            """INSERT INTO metadata_publications
               (asset_id,relative_path,backup_path,before_json,after_json,
                operation,review_action_id,published_at,completed_at)
               VALUES (?,?,?,?,?,?,?,?,NULL)""",
            (asset_id, asset["relative_path"], str(backup), json.dumps(look["values"]),
             json.dumps(kept), "keyword_cleanup", None, utc_now()),
        ).lastrowid)
        con.commit()

        before_write = path.stat()
        # "-F-=value" takes that one value out of a list and leaves the rest as
        # they are stored, where rewriting the list would re-encode them.
        arguments = [*EXIFTOOL_WRITE_OPTIONS]
        for field, values in taken.items():
            arguments.extend(f"-{field}-={value}" for value in dict.fromkeys(values))
        try:
            _run_exiftool_write(arguments, path)
            if _pixel_hash(path) != before_pixels:
                raise ValueError("Pixel verification failed")
            after = _exiftool_values(path)
            after.pop("SourceFile", None)
            # Keyword fields must have lost exactly the listed values; people,
            # caption, title and rating must be as they were.
            for field in sorted({*look["values"], *after}):
                expected = (kept[field] if field in kept
                            else self._values_as_stored(look["values"].get(field)))
                if self._values_as_stored(after.get(field)) != expected:
                    raise ValueError(f"{field} did not read back as expected")
        except Exception:
            _put_back_after_failed_write(path, backup, before_write)
            con.execute("DELETE FROM metadata_publications WHERE id=?", (publication_id,))
            con.commit()
            raise
        con.execute("UPDATE metadata_publications SET completed_at=?,written_digest=? WHERE id=?",
                    (utc_now(), metadata_backups.file_digest(path), publication_id))
        con.commit()

        self._read_file_tags(con, asset_id, path)
        stat = path.stat()
        # A file something else changed since the last scan keeps no modification
        # time here, so that the next scan still reads the rest of what changed.
        con.execute(
            """UPDATE assets SET size_bytes=?,mtime_ns=?,content_hash=?,metadata_scanned=1,
               indexed_at=? WHERE id=?""",
            (stat.st_size, 0 if changed_outside else stat.st_mtime_ns, content_hash(path),
             utc_now(), asset_id),
        )
        con.executemany(
            """DELETE FROM tags WHERE name=? COLLATE NOCASE
               AND NOT EXISTS (SELECT 1 FROM asset_tags WHERE tag_id=tags.id)""",
            [(copy.strip(),) for copy in remove])
        # A photo stays recorded as written only if every field that lost a copy
        # still holds the original; otherwise the next write fills it in.
        complete = all(remove[value] in kept[field]
                       for field, values in taken.items() for value in values)
        if written is not None and complete:
            gone = ({copy.strip().casefold() for copy in remove}
                    - {value.strip().casefold() for values in kept.values() for value in values})
            written["keywords"] = [name for name in written["keywords"]
                                   if name.casefold() not in gone]
            # Recorded as embedded only, so that a sidecar file still listing
            # the copies is written again by the next run.
            con.execute(
                "UPDATE assets SET tags_written=? WHERE id=?",
                (json.dumps({
                    "fingerprint": self._write_tags_fingerprint(written, "embedded"),
                    "size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "at": utc_now(),
                }), asset_id))
        rebuild_search_row(con, asset_id)
        return len(remove)

    def trash_history(self):
        with self.db() as con:
            rows = con.execute(
                """SELECT id,original_relative_path,moved_at FROM review_bin
                   WHERE restored_at IS NULL ORDER BY moved_at DESC"""
            ).fetchall()
        self.send_json({"items": [
            {
                "id": int(row["id"]),
                "name": Path(row["original_relative_path"]).name,
                "path": row["original_relative_path"],
                "moved_at": row["moved_at"],
            }
            for row in rows
        ]})

    @staticmethod
    def resolve_or_create_person(con: sqlite3.Connection, name: str) -> int:
        row = con.execute(
            """SELECT id FROM people WHERE name=? COLLATE NOCASE
               UNION SELECT person_id FROM person_aliases WHERE alias=? COLLATE NOCASE LIMIT 1""",
            (name, name),
        ).fetchone()
        if row:
            return int(row[0])
        con.execute("INSERT INTO people(name) VALUES (?)", (name,))
        return int(con.execute("SELECT last_insert_rowid()").fetchone()[0])

    def people_review_queue(self, params):
        requested = params.get("person_id", [""])[0]
        requested_id = int(requested) if requested.isdecimal() else None
        advance = params.get("advance", [""])[0] == "1"
        with self.db() as con:
            con.execute("DELETE FROM person_review_deferrals WHERE deferred_until<=?", (utc_now(),))
            deferred_people = int(con.execute(
                "SELECT COUNT(*) FROM person_review_deferrals"
            ).fetchone()[0])
            remaining_total = int(con.execute(
                """SELECT COUNT(*) FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                   WHERE ap.state='suggested' AND a.in_review_bin=0 AND ap.person_id NOT IN (
                       SELECT person_id FROM person_review_deferrals
                   )"""
            ).fetchone()[0])
            people_remaining = int(con.execute(
                """SELECT COUNT(DISTINCT ap.person_id) FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                   WHERE ap.state='suggested' AND a.in_review_bin=0 AND ap.person_id NOT IN (
                       SELECT person_id FROM person_review_deferrals
                   )"""
            ).fetchone()[0])
            person = None
            if requested_id and not advance:
                person = con.execute(
                    """SELECT p.id,p.name FROM people p WHERE p.id=?
                       AND p.id NOT IN (SELECT person_id FROM person_review_deferrals) AND EXISTS (
                           SELECT 1 FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                           WHERE ap.person_id=p.id AND ap.state='suggested' AND a.in_review_bin=0
                       )""", (requested_id,)
                ).fetchone()
            if not person and remaining_total:
                previous_name = ""
                if requested_id:
                    row = con.execute("SELECT name FROM people WHERE id=?", (requested_id,)).fetchone()
                    previous_name = row[0] if row else ""
                person = con.execute(
                    """SELECT p.id,p.name FROM people p WHERE p.name>? COLLATE NOCASE
                       AND p.id NOT IN (SELECT person_id FROM person_review_deferrals) AND EXISTS (
                           SELECT 1 FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                           WHERE ap.person_id=p.id AND ap.state='suggested' AND a.in_review_bin=0
                       ) ORDER BY p.name COLLATE NOCASE LIMIT 1""", (previous_name,)
                ).fetchone()
                if not person:
                    person = con.execute(
                        """SELECT p.id,p.name FROM people p
                           WHERE p.id NOT IN (SELECT person_id FROM person_review_deferrals) AND EXISTS (
                               SELECT 1 FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                               WHERE ap.person_id=p.id AND ap.state='suggested' AND a.in_review_bin=0
                           ) ORDER BY p.name COLLATE NOCASE LIMIT 1"""
                    ).fetchone()
            suggestions = []
            if person:
                suggestions = [
                    {**dict(row), "publishable": row["extension"] in PUBLISHABLE_EXTENSIONS}
                    for row in con.execute(
                    """SELECT a.id,a.filename,a.folder,a.capture_date,ap.confidence,ap.face_id,
                              f.box_left,f.box_top,f.box_right,f.box_bottom,
                              f.localization_similarity, a.extension
                       FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                       LEFT JOIN face_embeddings f ON f.id=ap.face_id
                       WHERE ap.person_id=? AND ap.state='suggested' AND a.in_review_bin=0
                       ORDER BY ap.confidence DESC,a.capture_date,a.relative_path""",
                    (person["id"],),
                )]
            people_options = [row[0] for row in con.execute(
                "SELECT name FROM people ORDER BY name COLLATE NOCASE"
            )]
            people_alias_map = {row[0]: row[1] for row in con.execute(
                "SELECT pa.alias, p.name FROM person_aliases pa JOIN people p ON p.id=pa.person_id"
            )}
            unidentified_faces = int(con.execute(
                """SELECT COUNT(*) FROM face_embeddings f JOIN assets a ON a.id=f.asset_id
                   WHERE f.ignored_at IS NULL AND f.unknown_at IS NULL AND f.person_id IS NULL
                   AND a.in_review_bin=0
                   AND f.box_left IS NOT NULL AND f.box_top IS NOT NULL
                   AND f.box_right IS NOT NULL AND f.box_bottom IS NOT NULL"""
            ).fetchone()[0])
        self.send_json({
            "person": dict(person) if person else None,
            "suggestions": suggestions,
            "remaining_total": remaining_total,
            "people_remaining": people_remaining,
            "deferred_people": deferred_people,
            "people_options": people_options,
            "people_alias_map": people_alias_map,
            "unidentified_faces": unidentified_faces,
        })

    def defer_people_review(self, body):
        person_id = int(body["person_id"])
        days = max(1, min(30, int(body.get("days", 7))))
        now = dt.datetime.now(dt.timezone.utc)
        deferred_until = (now + dt.timedelta(days=days)).isoformat()
        with self.db() as con:
            person = con.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()
            if not person:
                raise ValueError("person is no longer available")
            if not con.execute(
                "SELECT 1 FROM asset_people WHERE person_id=? AND state='suggested'", (person_id,)
            ).fetchone():
                raise ValueError("this person has no suggestions to defer")
            con.execute(
                """INSERT INTO person_review_deferrals(person_id,deferred_at,deferred_until)
                   VALUES (?,?,?) ON CONFLICT(person_id) DO UPDATE SET
                   deferred_at=excluded.deferred_at,deferred_until=excluded.deferred_until""",
                (person_id, now.isoformat(), deferred_until),
            )
        self.send_json({
            "ok": True, "person": person["name"], "days": days,
            "deferred_until": deferred_until,
        })

    def learn_people(self, body):
        console_log("[People] Learning from confirmed faces…")
        result = learn_faces(self.db_path, apply=True)
        sug_count = result["suggestions"]
        console_log(f"[People] Built {result['profiles']} profile(s), "
                    f"{sug_count} suggestion(s) to review")
        self.send_json({
            "ok": True,
            "profiles": result["profiles"],
            "eligible_profiles": result["eligible_profiles"],
            "suggestions": sug_count,
        })

    FACE_DISPOSITION_COLUMNS = {"not_a_person": "ignored_at", "unknown_person": "unknown_at"}

    def _apply_people_review_decision(self, con, asset_id, person_id, action, corrected_name=""):
        asset_id = int(asset_id); person_id = int(person_id); action = str(action)
        if action not in {"confirmed", "rejected", "corrected", *self.FACE_DISPOSITION_COLUMNS}:
            raise ValueError("invalid review decision")
        corrected_name = clean_tag(str(corrected_name))
        if action == "corrected" and not corrected_name:
            raise ValueError("enter the correct person's name")
        asset = self.get_active_asset(con, asset_id)
        original = con.execute(
            "SELECT state,confidence,face_id,source,updated_at FROM asset_people WHERE asset_id=? AND person_id=?",
            (asset_id, person_id),
        ).fetchone()
        if not original or original["state"] != "suggested":
            raise ValueError("that suggestion has already been reviewed")
        previous = dict(original)
        # Where the photo file has the name now, so that undoing can leave it so.
        self._reread_if_changed(con, asset)
        person_name = con.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()[0]
        previous["file"] = self._file_carries(con, asset_id, person_name)
        prior_edit = tag_queue.name_edit(con, asset_id, person_name)
        previous["prior_edit"] = dict(prior_edit) if prior_edit else None
        corrected_person_id = None
        corrected_previous = None
        face_disposition = None
        if action in self.FACE_DISPOSITION_COLUMNS:
            face_disposition = action
            final_action = "rejected"
            if original["face_id"] is not None:
                column = self.FACE_DISPOSITION_COLUMNS[action]
                con.execute(
                    f"""UPDATE face_embeddings SET {column}=?
                        WHERE id=? AND ignored_at IS NULL AND unknown_at IS NULL""",
                    (utc_now(), original["face_id"]),
                )
        else:
            final_action = action
        if action == "corrected":
            corrected_person_id = self.resolve_or_create_person(con, corrected_name)
            if corrected_person_id == person_id:
                final_action = "confirmed"
                corrected_person_id = None
            else:
                prior = con.execute(
                    "SELECT state,confidence,face_id,source,updated_at FROM asset_people WHERE asset_id=? AND person_id=?",
                    (asset_id, corrected_person_id),
                ).fetchone()
                corrected_previous = dict(prior) if prior else None
                previous["corrected_file"] = self._file_carries(con, asset_id, corrected_name)
        new_state = "confirmed" if final_action == "confirmed" else "rejected"
        con.execute(
            "UPDATE asset_people SET state=?,updated_at=? WHERE asset_id=? AND person_id=?",
            (new_state, utc_now(), asset_id, person_id),
        )
        if original["face_id"] is not None:
            if final_action == "confirmed":
                con.execute("UPDATE face_embeddings SET person_id=? WHERE id=?", (person_id, original["face_id"]))
            elif final_action == "rejected" and not face_disposition:
                con.execute("UPDATE face_embeddings SET person_id=NULL WHERE id=?", (original["face_id"],))
        if corrected_person_id:
            con.execute(
                """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
                   VALUES (?,?,'confirmed',NULL,?,'manual-correction',?)
                   ON CONFLICT(asset_id,person_id) DO UPDATE SET
                       state='confirmed',face_id=excluded.face_id,
                       source='manual-correction',updated_at=excluded.updated_at""",
                (asset_id, corrected_person_id, original["face_id"], utc_now()),
            )
            if original["face_id"] is not None:
                con.execute("UPDATE face_embeddings SET person_id=? WHERE id=?", (corrected_person_id, original["face_id"]))
        if new_state == "rejected":
            previous["edit"] = tag_queue.remove_name(con, asset_id, person_name)
        sync_person_tags(con, asset_id); rebuild_search_row(con, asset_id)
        previous["queued"] = self._queue_writes(con, [asset_id]).get(asset_id, "")
        cursor = con.execute(
            """INSERT INTO people_review_actions(
                   asset_id,person_id,action,previous_json,corrected_person_id,
                   corrected_previous_json,face_disposition,created_at
               ) VALUES (?,?,?,?,?,?,?,?)""",
            (asset_id, person_id, "corrected" if corrected_person_id else final_action,
             json.dumps(previous), corrected_person_id,
             json.dumps(corrected_previous) if corrected_person_id else None,
             face_disposition, utc_now()),
        )
        return int(cursor.lastrowid)

    def people_review_decision(self, body):
        with self.db() as con:
            person = con.execute("SELECT name FROM people WHERE id=?", (int(body["person_id"]),)).fetchone()
            if not person:
                raise ValueError("person is no longer available")
            action = body.get("action", "")
            action_id = self._apply_people_review_decision(
                con, body["asset_id"], body["person_id"], action,
                body.get("corrected_name", ""),
            )
            asset_row = con.execute("SELECT filename FROM assets WHERE id=?", (int(body["asset_id"]),)).fetchone()
            log_fname = asset_row["filename"] if asset_row else f"asset #{body['asset_id']}"
        person_name = str(person["name"])
        corrected = body.get("corrected_name", "").strip()
        if action == "confirmed":
            console_log(f'[People] Confirmed "{person_name}" in {log_fname}')
        elif action == "corrected" and corrected:
            console_log(f'[People] Corrected "{person_name}" → "{corrected}" in {log_fname}')
        elif action == "rejected":
            console_log(f'[People] Rejected "{person_name}" in {log_fname}')
        elif action in self.FACE_DISPOSITION_COLUMNS:
            label = "not a person" if action == "not_a_person" else "unknown person"
            console_log(f'[People] Marked {label} in {log_fname}')
        self.send_json({"ok": True, "action_id": action_id})

    def people_review_batch_decision(self, body):
        person_id = int(body["person_id"])
        decisions = body.get("decisions")
        if not isinstance(decisions, list) or not 1 <= len(decisions) <= 200:
            raise ValueError("choose between one and 200 photos")
        asset_ids = [int(item["asset_id"]) for item in decisions]
        if len(asset_ids) != len(set(asset_ids)):
            raise ValueError("the same photo cannot appear twice")
        with self.db() as con:
            person = con.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()
            if not person:
                raise ValueError("person is no longer available")
            action_ids = [
                self._apply_people_review_decision(
                    con, item["asset_id"], person_id, item.get("action", ""),
                    item.get("corrected_name", ""),
                )
                for item in decisions
            ]
            filenames = {int(row["id"]): row["filename"] for row in con.execute(
                f"SELECT id, filename FROM assets WHERE id IN ({','.join('?' * len(asset_ids))})",
                asset_ids
            )}
        person_name = str(person["name"])
        for item in decisions:
            aid = int(item["asset_id"])
            fname = filenames.get(aid, f"asset #{aid}")
            action = item.get("action", "")
            corrected = item.get("corrected_name", "").strip()
            if action == "confirmed":
                console_log(f'[People] Confirmed "{person_name}" in {fname}')
            elif action == "corrected" and corrected:
                console_log(f'[People] Corrected "{person_name}" → "{corrected}" in {fname}')
            elif action == "rejected":
                console_log(f'[People] Rejected "{person_name}" in {fname}')
            elif action in self.FACE_DISPOSITION_COLUMNS:
                label = "not a person" if action == "not_a_person" else "unknown person"
                console_log(f'[People] Marked {label} in {fname}')
        self.send_json({"ok": True, "action_ids": action_ids})

    def _undo_people_review_action(self, con, action_id):
        action = con.execute(
            "SELECT * FROM people_review_actions WHERE id=? AND undone_at IS NULL", (int(action_id),)
        ).fetchone()
        if not action:
            raise ValueError("that review action can no longer be undone")
        previous = json.loads(action["previous_json"])
        con.execute(
                """UPDATE asset_people SET state=?,confidence=?,face_id=?,source=?,updated_at=?
                   WHERE asset_id=? AND person_id=?""",
                (previous["state"], previous["confidence"], previous["face_id"], previous["source"],
                 previous["updated_at"], action["asset_id"], action["person_id"]),
        )
        if previous.get("face_id") is not None:
            restore_pid = int(action["person_id"]) if previous["state"] in ("confirmed", "suggested") else None
            con.execute("UPDATE face_embeddings SET person_id=? WHERE id=?", (restore_pid, previous["face_id"]))
        disposition_column = self.FACE_DISPOSITION_COLUMNS.get(action["face_disposition"])
        if disposition_column and previous["face_id"] is not None:
            if disposition_column not in {"ignored_at", "unknown_at"}:
                raise ValueError("invalid disposition column")
            con.execute(
                f"UPDATE face_embeddings SET {disposition_column}=NULL WHERE id=?",
                (previous["face_id"],),
            )
        corrected_id = action["corrected_person_id"]
        if corrected_id:
            corrected_previous = json.loads(action["corrected_previous_json"])
            if corrected_previous:
                con.execute(
                        """UPDATE asset_people SET state=?,confidence=?,face_id=?,source=?,updated_at=?
                           WHERE asset_id=? AND person_id=?""",
                        (corrected_previous["state"], corrected_previous["confidence"],
                         corrected_previous["face_id"], corrected_previous["source"], corrected_previous["updated_at"],
                         action["asset_id"], corrected_id),
                )
            else:
                con.execute(
                    "DELETE FROM asset_people WHERE asset_id=? AND person_id=?",
                    (action["asset_id"], corrected_id),
                )
        con.execute("UPDATE people_review_actions SET undone_at=? WHERE id=?", (utc_now(), int(action_id)))
        asset_id = int(action["asset_id"])
        asset = con.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
        if asset and not asset["in_review_bin"]:
            self._reread_if_changed(con, asset)
        self._undo_name_in_file(con, asset_id, action["person_id"], previous.get("file"),
                                previous.get("edit"), previous.get("prior_edit"))
        if corrected_id:
            self._undo_name_in_file(con, asset_id, corrected_id, previous.get("corrected_file"))
        sync_person_tags(con, asset_id); rebuild_search_row(con, asset_id)
        queued = previous.get("queued")
        if queued and tag_queue.token_for(con, asset_id) == queued:
            # Nothing was written and nothing else has changed, so the photo is
            # left alone.
            tag_queue.finished(con, asset_id)
        else:
            self._queue_writes(con, [asset_id])

    def _undo_name_in_file(self, con, asset_id: int, person_id, before, edit_id=None,
                           prior_edit=None) -> None:
        """Leave the photo file naming a person as it did before a decision."""
        person = con.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()
        if not person:
            return
        name = person[0]
        current = tag_queue.name_edit(con, asset_id, name)
        if edit_id and current and current["id"] == edit_id:
            # Nothing has been written since the decision.
            tag_queue.drop_name_edit(con, asset_id, name)
            if prior_edit:
                tag_queue.set_name_edit(con, asset_id, name,
                                        prior_edit["keyword"], prior_edit["person"])
        elif before is not None:
            tag_queue.drop_name_edit(con, asset_id, name)
            if self._embedded_carries(con, asset_id, name) != before:
                tag_queue.set_name_edit(con, asset_id, name, before["keyword"], before["person"])

    def undo_people_review(self, body):
        with self.db() as con:
            self._undo_people_review_action(con, body["action_id"])
        self.send_json({"ok": True})

    def undo_people_review_batch(self, body):
        action_ids = body.get("action_ids")
        if not isinstance(action_ids, list) or not 1 <= len(action_ids) <= 200:
            raise ValueError("choose between one and 200 review decisions")
        if len(action_ids) != len({int(value) for value in action_ids}):
            raise ValueError("the same review decision cannot appear twice")
        with self.db() as con:
            for action_id in reversed(action_ids):
                self._undo_people_review_action(con, action_id)
        console_log(f"Undo a bulk people review decision: {len(action_ids):,} decisions undone")
        self.send_json({"ok": True})

    def add_person(self, body):
        asset_id = int(body["id"]); name = clean_tag(str(body.get("name", "")))
        if not name:
            raise ValueError("enter a person's name")
        with self.db() as con:
            self.get_active_asset(con, asset_id)
            person_id = self.resolve_or_create_person(con, name)
            face_row = con.execute(
                """SELECT f.id FROM face_embeddings f
                   WHERE f.asset_id=? AND f.ignored_at IS NULL AND f.person_id IS NULL
                   ORDER BY (f.box_right-f.box_left)*(f.box_bottom-f.box_top) DESC
                   LIMIT 1""",
                (asset_id,),
            ).fetchone()
            face_id = face_row["id"] if face_row else None
            con.execute(
                """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
                   VALUES (?,?,'confirmed',NULL,?,'manual',?)
                   ON CONFLICT(asset_id,person_id) DO UPDATE SET
                       state='confirmed',
                       face_id=COALESCE(excluded.face_id, asset_people.face_id),
                       source='manual',updated_at=excluded.updated_at""",
                (asset_id, person_id, face_id, utc_now()),
            )
            if face_id is not None:
                con.execute("UPDATE face_embeddings SET person_id=? WHERE id=?", (person_id, face_id))
            sync_person_tags(con, asset_id); rebuild_search_row(con, asset_id)
            self._queue_writes(con, [asset_id])
        self.send_json({"ok": True})

    def unidentified_faces(self, params):
        """Detected faces with no confirmed name yet, one per visual group,
        biggest group first.

        Showing faces newest-first floods the page with the same person over
        and over, and showing them in random order spreads naming effort
        evenly over a very uneven library: a stranger photographed once is
        offered as readily as someone in hundreds of photos.  So a random
        pool is split into groups of look-alikes (the same similarity
        the "Also looks like X" match groups use), and each group's
        representative is offered largest group first, with `similar_count`
        saying how many other unnamed faces in the whole library resemble it.
        One name then clears the most photos.  Without NumPy the grouping is
        too slow, so it falls back to random diversity sampling.

        Still capped to one face per photo per batch to avoid group-shot
        flooding, and still requires a recovered bounding box for cropping."""
        try:
            limit = max(1, min(100, int(params.get("limit", ["30"])[0])))
        except ValueError:
            limit = 30
        where = """f.ignored_at IS NULL AND f.unknown_at IS NULL AND f.skipped_at IS NULL
                    AND f.person_id IS NULL AND a.in_review_bin=0
                    AND f.box_left IS NOT NULL AND f.box_top IS NOT NULL
                    AND f.box_right IS NOT NULL AND f.box_bottom IS NOT NULL"""
        with self.db() as con:
            total = int(con.execute(
                f"SELECT COUNT(*) FROM face_embeddings f JOIN assets a ON a.id=f.asset_id WHERE {where}"
            ).fetchone()[0])
            skipped_count = int(con.execute(
                "SELECT COUNT(*) FROM face_embeddings f JOIN assets a ON a.id=f.asset_id WHERE f.skipped_at IS NOT NULL AND f.person_id IS NULL AND f.ignored_at IS NULL AND f.unknown_at IS NULL AND a.in_review_bin=0"
            ).fetchone()[0])
            grouping = numpy_available()
            pool_limit = min(total, 3000 if grouping else 2000)
            rows = con.execute(
                f"""WITH ranked AS (
                        SELECT f.id AS face_id, f.asset_id, a.filename, a.folder, a.relative_path, a.capture_date,
                               f.box_left, f.box_top, f.box_right, f.box_bottom, f.embedding_f32, a.extension,
                               ROW_NUMBER() OVER (PARTITION BY f.asset_id ORDER BY f.id) AS rn
                        FROM face_embeddings f JOIN assets a ON a.id=f.asset_id
                        WHERE {where}
                    )
                    SELECT face_id, asset_id, filename, folder, relative_path, capture_date,
                           box_left, box_top, box_right, box_bottom, embedding_f32, extension
                    FROM ranked WHERE rn=1 ORDER BY RANDOM() LIMIT ?""",
                (pool_limit,),
            ).fetchall()
            everyone_blobs = [row[0] for row in con.execute(
                f"""SELECT f.embedding_f32 FROM face_embeddings f JOIN assets a ON a.id=f.asset_id
                    WHERE {where} ORDER BY f.id DESC LIMIT 50000"""
            )] if grouping else []
            people_names = [row[0] for row in con.execute(
                "SELECT name FROM people ORDER BY name COLLATE NOCASE"
            )]
            people_alias_map = {row[0]: row[1] for row in con.execute(
                "SELECT pa.alias, p.name FROM person_aliases pa JOIN people p ON p.id=pa.person_id"
            )}
            unpublished_people = int(con.execute(
                f"""SELECT COUNT(DISTINCT ap.person_id)
                   FROM asset_people ap
                   JOIN assets a ON a.id = ap.asset_id
                   WHERE ap.state = 'confirmed' AND ap.published_at IS NULL AND a.in_review_bin = 0
                     AND {_PUBLISHABLE_SQL}{_not_queued_sql()}"""
            ).fetchone()[0])
            unpublished_photos = int(con.execute(
                f"""SELECT COUNT(DISTINCT ap.asset_id)
                   FROM asset_people ap
                   JOIN assets a ON a.id = ap.asset_id
                   WHERE ap.state = 'confirmed' AND ap.published_at IS NULL AND a.in_review_bin = 0
                     AND {_PUBLISHABLE_SQL}{_not_queued_sql()}"""
            ).fetchone()[0])

        selected = []
        similar_counts: dict[int, int] = {}
        if grouping:
            SIMILAR_FACE_THRESHOLD = REVIEW_SIMILARITY
            pool_blobs = [row["embedding_f32"] for row in rows]
            pool = EmbeddingSet(pool_blobs, modal_dimension(pool_blobs))
            usable = set(pool.indexes)
            # A face with no usable embedding can never join a group; keep a
            # few slots for them so they stay reachable and the count can fall.
            unusable = [row for index, row in enumerate(rows) if index not in usable]
            everyone = EmbeddingSet(everyone_blobs, pool.dimensions)
            for heart, similar in ranked_groups(
                pool, everyone, SIMILAR_FACE_THRESHOLD, limit - min(len(unusable), 3)
            ):
                row = rows[pool.indexes[heart]]
                selected.append(row)
                similar_counts[int(row["face_id"])] = similar
            selected.extend(unusable[: limit - len(selected)])
        else:
            DIVERSITY_THRESHOLD = 0.78
            selected_vectors = []
            for row in rows:
                if len(selected) >= limit:
                    break
                vector = decode_vector(row["embedding_f32"]) if row["embedding_f32"] else ()
                if not vector:
                    selected.append(row)
                    continue
                if not any(dot(vector, sv) >= DIVERSITY_THRESHOLD for sv in selected_vectors):
                    selected.append(row)
                    selected_vectors.append(vector)

        self.send_json({
            "total": total,
            "skipped": skipped_count,
            "unpublished_people": unpublished_people,
            "unpublished_photos": unpublished_photos,
            "people_options": people_names,
            "people_alias_map": people_alias_map,
            "faces": [
                {
                    "face_id": int(row["face_id"]), "asset_id": int(row["asset_id"]),
                    "filename": row["filename"], "folder": row["folder"],
                    "relative_path": row["relative_path"],
                    "capture_date": row["capture_date"],
                    "box_left": row["box_left"], "box_top": row["box_top"],
                    "box_right": row["box_right"], "box_bottom": row["box_bottom"],
                    "publishable": row["extension"] in PUBLISHABLE_EXTENSIONS,
                    **({"similar_count": similar_counts[int(row["face_id"])]}
                       if int(row["face_id"]) in similar_counts else {}),
                }
                for row in selected
            ],
        })

    def serve_face_media(self, params):
        """Serve a padded crop of one detected face as a JPEG thumbnail.

        `size` (64 to 360, default 360) is the longest side wanted. A group of
        match thumbnails asks for a small one, because each thumbnail opens the
        whole photo and a 12-megapixel decode dominates the cost."""
        try:
            face_id = int(params.get("face_id", [""])[0])
        except ValueError:
            return self.send_error(400)
        try:
            size = max(64, min(360, int(params.get("size", ["360"])[0])))
        except ValueError:
            size = 360
        with self.db() as con:
            row = con.execute(
                """SELECT a.path,f.box_left,f.box_top,f.box_right,f.box_bottom
                   FROM face_embeddings f JOIN assets a ON a.id=f.asset_id
                   WHERE f.id=? AND a.in_review_bin=0""",
                (face_id,),
            ).fetchone()
        if not row or row["box_left"] is None:
            return self.send_error(404)
        path = Path(row["path"]).resolve()
        try:
            path.relative_to(self.library_root)
        except ValueError:
            return self.send_error(403)
        if not path.is_file():
            return self.send_error(404)
        left, top, right, bottom = row["box_left"], row["box_top"], row["box_right"], row["box_bottom"]
        etag = picture_etag(path, f"face{size}:{left},{top},{right},{bottom}")
        if self.send_if_held(etag):
            return
        try:
            with Image.open(path) as image:
                if image.format == "JPEG":
                    # A JPEG can be decoded at 1/2, 1/4 or 1/8 scale. Ask for no less than the
                    # padded face needs to fill `size`, so the thumbnail is never upscaled.
                    # The photo may still be rotated by its EXIF orientation, so swap the sides.
                    need_w = int(size / (max(0.01, right - left) * 1.7)) + 1
                    need_h = int(size / (max(0.01, bottom - top) * 1.7)) + 1
                    if image.getexif().get(0x0112, 1) in (5, 6, 7, 8):
                        need_w, need_h = need_h, need_w
                    image.draft("RGB", (need_w, need_h))
                image = ImageOps.exif_transpose(image).convert("RGB")
                width, height = image.size
                pad_x = (right - left) * width * 0.35
                pad_y = (bottom - top) * height * 0.35
                crop_left = max(0, int(left * width - pad_x))
                crop_top = max(0, int(top * height - pad_y))
                crop_right = min(width, int(right * width + pad_x))
                crop_bottom = min(height, int(bottom * height + pad_y))
                if crop_right <= crop_left or crop_bottom <= crop_top:
                    return self.send_error(404)
                cropped = image.crop((crop_left, crop_top, crop_right, crop_bottom))
                cropped.thumbnail((size, size))
                buffer = io.BytesIO()
                cropped.save(buffer, format="JPEG", quality=85)
        except Exception:
            return self.send_error(404)
        self.send_bytes(buffer.getvalue(), "image/jpeg", cache=PICTURE_CACHE_CONTROL, media=True, etag=etag)

    def name_face(self, body):
        """Attach a name directly to one detected face -- the missing link
        between face detection (which only fills face_embeddings) and the
        name-first confirmation flow the rest of the People page is built on.
        Because face_id is set, face_learning.build_profile can use this
        confirmation even when the photo has other, unnamed faces in it."""
        face_id = int(body["face_id"]); name = clean_tag(str(body.get("name", "")))
        if not name:
            raise ValueError("enter a person's name")
        with self.db() as con:
            face = con.execute(
                "SELECT asset_id,embedding_f32 FROM face_embeddings WHERE id=?", (face_id,)
            ).fetchone()
            if not face or face["asset_id"] is None:
                raise ValueError("this face is no longer available")
            asset_id = int(face["asset_id"])
            self.get_active_asset(con, asset_id)
            person_id = self.resolve_or_create_person(con, name)
            now = utc_now()
            con.execute(
                """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
                   VALUES (?,?,'confirmed',NULL,?,'manual_face',?)
                   ON CONFLICT(asset_id,person_id) DO UPDATE SET
                       state='confirmed',face_id=excluded.face_id,source='manual_face',
                       updated_at=excluded.updated_at""",
                (asset_id, person_id, face_id, now),
            )
            con.execute(
                "UPDATE face_embeddings SET person_id=?,ignored_at=NULL,unknown_at=NULL,skipped_at=NULL WHERE id=?",
                (person_id, face_id),
            )
            con.execute(
                """INSERT INTO people_review_actions(
                       asset_id,person_id,action,previous_json,created_at
                   ) VALUES (?,?,'confirmed','{}',?)""",
                (asset_id, person_id, now),
            )
            sync_person_tags(con, asset_id); rebuild_search_row(con, asset_id)
            self._queue_writes(con, [asset_id])
            fname = con.execute("SELECT filename, relative_path FROM assets WHERE id=?", (asset_id,)).fetchone()
            matches = self._find_similar_unidentified_faces(con, face_id, face["embedding_f32"])
        console_log(f'[People] Named "{name}" in {fname["relative_path"] if fname else f"asset #{asset_id}"}')
        self.send_json({"ok": True, "person_id": person_id, "matches": matches})

    def name_face_batch(self, body):
        """Confirm multiple faces as the same person in one request. Only
        database records are written here, so the confirm+find-more loop stays
        fast; the photos are queued to be written afterwards."""
        person_id = int(body["person_id"])
        face_ids = body.get("face_ids", [])
        if not isinstance(face_ids, list) or not face_ids:
            raise ValueError("face_ids must be a non-empty list")
        face_ids = [int(fid) for fid in face_ids]
        confirmed = 0
        changed: list[int] = []
        with self.db() as con:
            person = con.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()
            if not person:
                raise ValueError("person not found")
            name = person["name"]
            now = utc_now()
            for face_id in face_ids:
                face = con.execute(
                    "SELECT asset_id FROM face_embeddings WHERE id=?", (face_id,)
                ).fetchone()
                if not face or face["asset_id"] is None:
                    continue
                asset_id = int(face["asset_id"])
                try:
                    self.get_active_asset(con, asset_id)
                except Exception:
                    continue
                con.execute(
                    """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
                       VALUES (?,?,'confirmed',NULL,?,'manual_face',?)
                       ON CONFLICT(asset_id,person_id) DO UPDATE SET
                           state='confirmed',face_id=excluded.face_id,source='manual_face',
                           updated_at=excluded.updated_at""",
                    (asset_id, person_id, face_id, now),
                )
                con.execute("UPDATE face_embeddings SET person_id=? WHERE id=?", (person_id, face_id))
                con.execute(
                    """INSERT INTO people_review_actions(
                           asset_id,person_id,action,previous_json,created_at
                       ) VALUES (?,?,'confirmed','{}',?)""",
                    (asset_id, person_id, now),
                )
                sync_person_tags(con, asset_id)
                rebuild_search_row(con, asset_id)
                changed.append(asset_id)
                confirmed += 1
            self._queue_writes(con, changed)
        console_log(f'[People] Batch confirmed {confirmed} as "{name}"')
        self.send_json({"ok": True, "confirmed": confirmed})

    def _find_similar_unidentified_faces(self, con, face_id, embedding_blob, limit=200):
        """Other still-unidentified faces that likely show the same person as
        the one just named -- lets the People page group repeats of one
        person behind a single "confirm all" instead of one dropdown pick
        each. Direct face-to-face similarity (not a person profile centroid)
        so it works from the very first photo named, before enough confirmed
        faces exist to build a profile in face_learning.build_profile."""
        vector = decode_vector(embedding_blob) if embedding_blob else ()
        if not vector:
            return []
        rows = con.execute(
            """SELECT f.id AS face_id, f.asset_id, f.embedding_f32,
                      f.box_left, f.box_top, f.box_right, f.box_bottom,
                      a.filename, a.folder, a.capture_date
               FROM face_embeddings f JOIN assets a ON a.id=f.asset_id
               WHERE f.id!=? AND f.ignored_at IS NULL AND f.unknown_at IS NULL
                     AND f.skipped_at IS NULL AND f.person_id IS NULL AND a.in_review_bin=0
                     AND f.box_left IS NOT NULL AND f.box_top IS NOT NULL
                     AND f.box_right IS NOT NULL AND f.box_bottom IS NOT NULL
               ORDER BY f.id DESC LIMIT 50000""",
            (face_id,),
        ).fetchall()
        SIMILAR_FACE_THRESHOLD = REVIEW_SIMILARITY
        candidates = EmbeddingSet([row["embedding_f32"] for row in rows], len(vector))
        scored = [
            (score, rows[index])
            for index, score in zip(candidates.indexes, candidates.scores(vector))
            if score >= SIMILAR_FACE_THRESHOLD
        ]
        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            {"face_id": int(row["face_id"]), "asset_id": int(row["asset_id"]),
             "score": round(score, 4), "lower": score < BULK_CONFIRM_SIMILARITY,
             "box_left": row["box_left"], "box_top": row["box_top"],
             "box_right": row["box_right"], "box_bottom": row["box_bottom"],
             "filename": row["filename"], "folder": row["folder"], "capture_date": row["capture_date"]}
            for score, row in scored[:limit]
        ]

    def find_more_faces(self, body):
        """After confirming a batch of 'Also looks like' matches, search for
        more unidentified faces similar to this person.  Every match from 0.60
        up is returned to be looked at, closest first; none is confirmed here.
        total_remaining counts only those "Confirm all remaining" would confirm
        (>=0.72), so the button's count matches what it does."""
        person_id = int(body["person_id"])
        exclude_face_ids = set(int(fid) for fid in body.get("exclude_face_ids", []))
        SIMILAR_FACE_THRESHOLD = REVIEW_SIMILARITY
        with self.db() as con:
            person = con.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()
            if not person:
                raise ValueError("person not found")
            refs = con.execute(
                """SELECT f.embedding_f32 FROM face_embeddings f
                   WHERE f.person_id=? AND f.embedding_f32 IS NOT NULL""",
                (person_id,),
            ).fetchall()
            ref_blobs = [row["embedding_f32"] for row in refs]
            references = EmbeddingSet(ref_blobs, modal_dimension(ref_blobs))
            center = references.mean_direction()
            if not center:
                self.send_json({"ok": True, "matches": [], "name": person["name"]})
                return
            rows = con.execute(
                """SELECT f.id AS face_id, f.asset_id, f.embedding_f32,
                          f.box_left, f.box_top, f.box_right, f.box_bottom,
                          a.filename, a.folder, a.capture_date
                   FROM face_embeddings f JOIN assets a ON a.id=f.asset_id
                   WHERE f.ignored_at IS NULL AND f.unknown_at IS NULL AND f.skipped_at IS NULL
                         AND f.person_id IS NULL AND a.in_review_bin=0
                         AND f.box_left IS NOT NULL AND f.box_top IS NOT NULL
                         AND f.box_right IS NOT NULL AND f.box_bottom IS NOT NULL
                   ORDER BY f.id DESC LIMIT 50000""",
            ).fetchall()
            found = []
            candidates = EmbeddingSet([row["embedding_f32"] for row in rows], len(center))
            for index, score in zip(candidates.indexes, candidates.scores(center)):
                row = rows[index]
                if int(row["face_id"]) in exclude_face_ids:
                    continue
                if score >= SIMILAR_FACE_THRESHOLD:
                    found.append((score, row))
            found.sort(key=lambda item: item[0], reverse=True)
            matches = [
                {"face_id": int(row["face_id"]), "asset_id": int(row["asset_id"]),
                 "score": round(score, 4), "lower": score < BULK_CONFIRM_SIMILARITY,
                 "box_left": row["box_left"], "box_top": row["box_top"],
                 "box_right": row["box_right"], "box_bottom": row["box_bottom"],
                 "filename": row["filename"], "folder": row["folder"],
                 "capture_date": row["capture_date"]}
                for score, row in found[:200]
            ]
        n = len(references)
        total_bulk = sum(1 for score, _row in found if score >= BULK_CONFIRM_SIMILARITY)
        with self.db() as con2:
            review_stats = con2.execute(
                """SELECT COUNT(*) as total,
                          SUM(CASE WHEN action='confirmed' THEN 1 ELSE 0 END) as correct
                   FROM people_review_actions WHERE person_id=? AND undone_at IS NULL""",
                (person_id,),
            ).fetchone()
        reviewed = int(review_stats["total"]) if review_stats["total"] else 0
        correct = int(review_stats["correct"]) if review_stats["correct"] else 0
        accuracy_pct = round(correct * 100 / reviewed) if reviewed else -1
        console_log(f'[People] {len(matches)} to look at for "{person["name"]}" (centroid from {n} confirmed, {reviewed} reviewed, {accuracy_pct}% accuracy)')
        self.send_json({
            "ok": True, "matches": matches,
            "name": person["name"], "confirmed_count": n,
            "accuracy_pct": accuracy_pct, "reviewed_count": reviewed,
            "total_remaining": total_bulk,
        })

    def confirm_remaining_faces(self, body):
        """Confirm all remaining matches for a person above the similarity
        threshold.  Runs up to two rounds: the first confirms everything
        ≥0.72, the second catches any faces that crossed the threshold due
        to centroid drift.  If a round finds very few matches relative to
        the first (centroid is stable), iteration stops early and the
        remaining borderline faces are left for human review."""
        person_id = int(body["person_id"])
        SIMILAR_FACE_THRESHOLD = BULK_CONFIRM_SIMILARITY
        total_confirmed = 0
        rounds = 0
        first_round_count = 0

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_media_headers()
        self.end_headers()

        def send_event(data):
            payload = json.dumps(data)
            self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
            self.wfile.flush()

        with self.db() as con:
            person = con.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()
            if not person:
                send_event({"error": "person not found"})
                return
            name = person["name"]
            while True:
                refs = con.execute(
                    """SELECT f.embedding_f32 FROM face_embeddings f
                       WHERE f.person_id=? AND f.embedding_f32 IS NOT NULL""",
                    (person_id,),
                ).fetchall()
                ref_blobs = [row["embedding_f32"] for row in refs]
                center = EmbeddingSet(ref_blobs, modal_dimension(ref_blobs)).mean_direction()
                if not center:
                    break
                rows = con.execute(
                    """SELECT f.id AS face_id, f.asset_id, f.embedding_f32
                       FROM face_embeddings f JOIN assets a ON a.id=f.asset_id
                       WHERE f.ignored_at IS NULL AND f.unknown_at IS NULL AND f.skipped_at IS NULL
                             AND f.person_id IS NULL AND a.in_review_bin=0
                             AND f.box_left IS NOT NULL AND f.box_top IS NOT NULL
                             AND f.box_right IS NOT NULL AND f.box_bottom IS NOT NULL
                       ORDER BY f.id DESC LIMIT 50000""",
                ).fetchall()
                candidates = EmbeddingSet([row["embedding_f32"] for row in rows], len(center))
                matched = [
                    rows[index]
                    for index, score in zip(candidates.indexes, candidates.scores(center))
                    if score >= SIMILAR_FACE_THRESHOLD
                ]
                if not matched:
                    break
                now = utc_now()
                round_confirmed = 0
                for row in matched:
                    face_id = int(row["face_id"])
                    asset_id = int(row["asset_id"])
                    try:
                        self.get_active_asset(con, asset_id)
                    except Exception:
                        continue
                    con.execute(
                        """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
                           VALUES (?,?,'confirmed',NULL,?,'manual_face',?)
                           ON CONFLICT(asset_id,person_id) DO UPDATE SET
                               state='confirmed',face_id=excluded.face_id,source='manual_face',
                               updated_at=excluded.updated_at""",
                        (asset_id, person_id, face_id, now),
                    )
                    con.execute("UPDATE face_embeddings SET person_id=? WHERE id=?", (person_id, face_id))
                    sync_person_tags(con, asset_id)
                    rebuild_search_row(con, asset_id)
                    self._queue_writes(con, [asset_id])
                    round_confirmed += 1
                rounds += 1
                total_confirmed += round_confirmed
                console_log(f'[People] Confirm-all round {rounds}: {round_confirmed} confirmed for "{name}" ({total_confirmed} total)')
                send_event({"round": rounds, "round_confirmed": round_confirmed, "total_confirmed": total_confirmed})
                if round_confirmed == 0:
                    break
                if rounds == 1:
                    first_round_count = round_confirmed
                elif round_confirmed < max(first_round_count // 10, 10):
                    console_log('[People] Confirm-all stopping here; the remaining faces need to be looked at')
                    break
        console_log(f'[People] Confirm-all complete: {total_confirmed} confirmed for "{name}" in {rounds} round(s)')
        send_event({"done": True, "confirmed": total_confirmed, "rounds": rounds, "needs_review": rounds > 1})

    def ignore_face(self, body):
        face_id = int(body["face_id"])
        with self.db() as con:
            updated = con.execute(
                "UPDATE face_embeddings SET ignored_at=? WHERE id=? AND ignored_at IS NULL AND unknown_at IS NULL",
                (utc_now(), face_id),
            ).rowcount
        if not updated:
            raise ValueError("this face was already handled")
        self.send_json({"ok": True})

    def mark_face_unknown(self, body):
        """A real face, just not one the reviewer can name -- distinct from
        ignore_face's "the detector was wrong, this isn't a face at all".
        Mirrors the same unknown_at flag the People page's "Unknown person"
        disposition already sets on face_embeddings (see
        FACE_DISPOSITION_COLUMNS), so both routes into that state stay
        equivalent: excluded from face_learning.learn()'s suggestion source
        and from ever being proposed again, for anyone."""
        face_id = int(body["face_id"])
        with self.db() as con:
            updated = con.execute(
                "UPDATE face_embeddings SET unknown_at=? WHERE id=? AND ignored_at IS NULL AND unknown_at IS NULL",
                (utc_now(), face_id),
            ).rowcount
        if not updated:
            raise ValueError("this face was already handled")
        self.send_json({"ok": True})

    SET_ASIDE_KINDS = {"unknown": "unknown_at", "not_a_person": "ignored_at"}

    def set_aside_faces(self, params):
        """Faces marked "Unknown person" or "Not a person", newest mark first,
        so a mistaken click can be found again, named, or put back for review."""
        kind = params.get("kind", ["unknown"])[0]
        column = self.SET_ASIDE_KINDS.get(kind)
        if not column:
            return self.send_error(400)
        try:
            limit = max(1, min(200, int(params.get("limit", ["60"])[0])))
            offset = max(0, int(params.get("offset", ["0"])[0]))
        except ValueError:
            return self.send_error(400)
        where = f"""f.{column} IS NOT NULL AND a.in_review_bin=0
                    AND f.box_left IS NOT NULL AND f.box_top IS NOT NULL
                    AND f.box_right IS NOT NULL AND f.box_bottom IS NOT NULL"""
        with self.db() as con:
            counts = {
                name: int(con.execute(
                    f"""SELECT COUNT(*) FROM face_embeddings f JOIN assets a ON a.id=f.asset_id
                        WHERE f.{col} IS NOT NULL AND a.in_review_bin=0
                          AND f.box_left IS NOT NULL AND f.box_top IS NOT NULL
                          AND f.box_right IS NOT NULL AND f.box_bottom IS NOT NULL"""
                ).fetchone()[0])
                for name, col in self.SET_ASIDE_KINDS.items()
            }
            rows = con.execute(
                f"""SELECT f.id AS face_id, f.asset_id, a.filename, a.folder, a.relative_path, a.capture_date,
                           f.box_left, f.box_top, f.box_right, f.box_bottom, a.extension
                    FROM face_embeddings f JOIN assets a ON a.id=f.asset_id
                    WHERE {where}
                    ORDER BY f.{column} DESC, f.id DESC LIMIT ? OFFSET ?""",
                (limit, offset),
            ).fetchall()
            people_names = [row[0] for row in con.execute(
                "SELECT name FROM people ORDER BY name COLLATE NOCASE"
            )]
            people_alias_map = {row[0]: row[1] for row in con.execute(
                "SELECT pa.alias, p.name FROM person_aliases pa JOIN people p ON p.id=pa.person_id"
            )}
        self.send_json({
            "kind": kind,
            "total": counts[kind],
            "counts": counts,
            "people_options": people_names,
            "people_alias_map": people_alias_map,
            "faces": [
                {
                    "face_id": int(row["face_id"]), "asset_id": int(row["asset_id"]),
                    "filename": row["filename"], "folder": row["folder"],
                    "relative_path": row["relative_path"], "capture_date": row["capture_date"],
                    "box_left": row["box_left"], "box_top": row["box_top"],
                    "box_right": row["box_right"], "box_bottom": row["box_bottom"],
                    "publishable": row["extension"] in PUBLISHABLE_EXTENSIONS,
                }
                for row in rows
            ],
        })

    def restore_set_aside_faces(self, body):
        face_ids = body.get("face_ids", [])
        if not isinstance(face_ids, list) or not face_ids:
            raise ValueError("face_ids required")
        with self.db() as con:
            restored = 0
            for face_id in face_ids:
                restored += con.execute(
                    """UPDATE face_embeddings SET ignored_at=NULL,unknown_at=NULL,skipped_at=NULL
                       WHERE id=? AND (ignored_at IS NOT NULL OR unknown_at IS NOT NULL)""",
                    (int(face_id),),
                ).rowcount
        console_log(f"Set-aside faces: {restored:,} put back for review")
        self.send_json({"ok": True, "restored": restored})

    def skip_faces(self, body):
        face_ids = body.get("face_ids", [])
        if not face_ids:
            raise ValueError("face_ids required")
        now = utc_now()
        with self.db() as con:
            updated = 0
            for fid in face_ids:
                updated += con.execute(
                    "UPDATE face_embeddings SET skipped_at=? WHERE id=? AND skipped_at IS NULL AND person_id IS NULL AND ignored_at IS NULL AND unknown_at IS NULL",
                    (now, int(fid)),
                ).rowcount
        self.send_json({"ok": True, "skipped": updated})

    def unskip_all_faces(self, body):
        with self.db() as con:
            updated = con.execute(
                "UPDATE face_embeddings SET skipped_at=NULL WHERE skipped_at IS NOT NULL"
            ).rowcount
        console_log(f"Show skipped faces again: {updated:,} faces brought back into review")
        self.send_json({"ok": True, "unskipped": updated})

    def set_person_aliases(self, body):
        person_id = int(body["person_id"])
        raw_aliases = body.get("aliases", [])
        if not isinstance(raw_aliases, list):
            raise ValueError("aliases must be a list")
        aliases: list[str] = []
        seen: set[str] = set()
        for value in raw_aliases:
            alias = clean_tag(str(value))
            key = alias.casefold()
            if alias and key not in seen:
                aliases.append(alias); seen.add(key)
        with self.db() as con:
            person = con.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()
            if not person:
                raise ValueError("person is no longer available")
            primary_key = person["name"].casefold()
            aliases = [alias for alias in aliases if alias.casefold() != primary_key]
            for alias in aliases:
                conflict = con.execute(
                    "SELECT id FROM people WHERE name=? COLLATE NOCASE AND id<>?", (alias, person_id)
                ).fetchone()
                alias_conflict = con.execute(
                    "SELECT person_id FROM person_aliases WHERE alias=? COLLATE NOCASE AND person_id<>?",
                    (alias, person_id),
                ).fetchone()
                if conflict or alias_conflict:
                    raise ValueError(f"“{alias}” already belongs to another person")
            con.execute("DELETE FROM person_aliases WHERE person_id=?", (person_id,))
            con.executemany(
                "INSERT INTO person_aliases(person_id,alias) VALUES (?,?)",
                [(person_id, alias) for alias in aliases],
            )
        self.send_json({"ok": True, "aliases": aliases})

    def set_person_groups(self, body):
        person_id = int(body["person_id"])
        raw_groups = body.get("groups", [])
        if not isinstance(raw_groups, list):
            raise ValueError("groups must be a list")
        groups: list[str] = []
        seen: set[str] = set()
        for value in raw_groups:
            name = clean_tag(str(value))
            key = name.casefold()
            if name and key not in seen:
                groups.append(name); seen.add(key)
        with self.db() as con:
            person = con.execute("SELECT id FROM people WHERE id=?", (person_id,)).fetchone()
            if not person:
                raise ValueError("person is no longer available")
            for name in groups:
                con.execute("INSERT OR IGNORE INTO person_groups(name) VALUES (?)", (name,))
            con.execute("DELETE FROM person_group_members WHERE person_id=?", (person_id,))
            for name in groups:
                group_id = con.execute(
                    "SELECT id FROM person_groups WHERE name=? COLLATE NOCASE", (name,)
                ).fetchone()["id"]
                con.execute(
                    "INSERT INTO person_group_members(group_id,person_id) VALUES (?,?)",
                    (group_id, person_id),
                )
        self.send_json({"ok": True, "groups": groups})

    def list_groups(self):
        with self.db() as con:
            rows = con.execute(
                """SELECT pg.id, pg.name, COUNT(pgm.person_id) member_count
                   FROM person_groups pg
                   LEFT JOIN person_group_members pgm ON pg.id=pgm.group_id
                   GROUP BY pg.id ORDER BY pg.name COLLATE NOCASE"""
            ).fetchall()
        self.send_json({"groups": [dict(row) for row in rows]})

    def delete_group(self, body):
        group_id = int(body["group_id"])
        with self.db() as con:
            group = con.execute("SELECT id FROM person_groups WHERE id=?", (group_id,)).fetchone()
            if not group:
                raise ValueError("group not found")
            con.execute("DELETE FROM person_groups WHERE id=?", (group_id,))
        self.send_json({"ok": True})

    def group_manager_page(self):
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Manage groups — {APP_NAME}</title><link rel="icon" href="/favicon.png?v={APP_VERSION}"><link rel="stylesheet" href="{asset_url('css/theme.css')}"><link rel="stylesheet" href="{asset_url('css/group-manager.css')}">
<link rel="stylesheet" href="{asset_url('css/confirm-dialog.css')}"><script src="{asset_url('js/confirm-dialog.js')}"></script><script src="{asset_url('js/theme.js')}"></script></head><body {bootstrap_attr({"csrf": self.csrf_token, "appVersion": APP_VERSION, "appTagline": APP_TAGLINE})}>
<header><div class="topbar"><button type="button" class="menu-toggle" id="menuToggle" aria-label="Open menu">☰</button><img src="/logo.png?v={APP_VERSION}" alt=""><div class="identity"><strong>{APP_NAME}</strong><small>Manage groups</small></div><span class="top-spacer"></span><a href="/?scope=people" class="button secondary gm-back-link">← People Index</a><button type="button" class="theme-toggle" aria-label="Toggle theme"></button><span class="version">v{APP_VERSION}</span></div></header>
{nav_menu("people-directory", str(self.library_root))}
<div class="gm-layout">
<aside class="gm-sidebar">
<div class="gm-sidebar-header">
<h3>Groups</h3>
<div class="gm-new-group"><input type="text" id="newGroupInput" placeholder="New group name"><button type="button" id="newGroupBtn">+ Create</button></div>
</div>
<div class="gm-group-list" id="groupList"></div>
<div class="gm-sidebar-hint" id="sidebarHint">Select a group, then check people to add or remove</div>
</aside>
<div class="gm-main">
<div class="gm-toolbar">
<label class="gm-select-all-wrap"><input type="checkbox" id="selectAll"><span>All</span></label>
<input type="text" class="gm-search" id="searchInput" placeholder="Search people by name, alias, or group…">
<span class="gm-selection-count" id="selectionCount"></span>
<div class="gm-actions">
<button type="button" class="gm-add" id="addToGroup" disabled>Add to group</button>
<button type="button" class="gm-remove" id="removeFromGroup" disabled>Remove from group</button>
</div>
</div>
<div class="gm-status" id="statusMsg"></div>
<div class="gm-alpha-bar" id="alphaBar"></div>
<div class="gm-people-grid" id="peopleGrid"></div>
</div>
</div>
<div class="gm-toast" id="toast"></div>
<script src="{asset_url('js/group-manager.js')}" defer></script>
</body></html>"""
        self.send_html(page)

    def all_people_with_groups(self):
        with self.db() as con:
            rows = con.execute(
                """SELECT p.id, p.name,
                       (SELECT COUNT(*) FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                        WHERE ap.person_id=p.id AND ap.state='confirmed' AND a.in_review_bin=0) confirmed_count,
                       COALESCE(
                         p.card_asset_id,
                         (SELECT ap.asset_id FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                          WHERE ap.person_id=p.id AND ap.state='confirmed' AND a.in_review_bin=0 AND a.media_type='image'
                          ORDER BY a.capture_date DESC,a.id DESC LIMIT 1),
                         (SELECT ap.asset_id FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                          WHERE ap.person_id=p.id AND ap.state='suggested' AND a.in_review_bin=0 AND a.media_type='image'
                          ORDER BY ap.confidence DESC,a.id DESC LIMIT 1)
                       ) representative_id
                   FROM people p ORDER BY p.name COLLATE NOCASE"""
            ).fetchall()
            people = []
            for row in rows:
                pid = row["id"]
                aliases = [r[0] for r in con.execute(
                    "SELECT alias FROM person_aliases WHERE person_id=? ORDER BY alias COLLATE NOCASE",
                    (pid,),
                )]
                groups = [r[0] for r in con.execute(
                    """SELECT pg.name FROM person_groups pg
                       JOIN person_group_members pgm ON pg.id=pgm.group_id
                       WHERE pgm.person_id=? ORDER BY pg.name COLLATE NOCASE""",
                    (pid,),
                )]
                face_id = None
                rep_id = row["representative_id"]
                if rep_id:
                    fb = con.execute(
                        """SELECT fe.id
                           FROM asset_people ap
                           JOIN face_embeddings fe ON fe.id=ap.face_id
                           WHERE ap.asset_id=? AND ap.person_id=?
                             AND fe.box_left IS NOT NULL""",
                        (rep_id, pid),
                    ).fetchone()
                    if fb:
                        face_id = fb[0]
                people.append({
                    "id": pid, "name": row["name"],
                    "confirmed_count": row["confirmed_count"],
                    "representative_id": rep_id,
                    "face_id": face_id,
                    "aliases": aliases, "groups": groups,
                })
        self.send_json({"people": people})

    def bulk_assign_group(self, body):
        group_name = clean_tag(str(body.get("group_name", "")))
        if not group_name:
            raise ValueError("group_name is required")
        person_ids = body.get("person_ids", [])
        if not isinstance(person_ids, list):
            raise ValueError("person_ids must be a list")
        person_ids = [int(pid) for pid in person_ids]
        added = 0
        with self.db() as con:
            con.execute("INSERT OR IGNORE INTO person_groups(name) VALUES (?)", (group_name,))
            group_id = con.execute(
                "SELECT id FROM person_groups WHERE name=? COLLATE NOCASE", (group_name,)
            ).fetchone()["id"]
            for pid in person_ids:
                person = con.execute("SELECT id FROM people WHERE id=?", (pid,)).fetchone()
                if not person:
                    continue
                existing = con.execute(
                    "SELECT 1 FROM person_group_members WHERE group_id=? AND person_id=?",
                    (group_id, pid),
                ).fetchone()
                if not existing:
                    con.execute(
                        "INSERT INTO person_group_members(group_id,person_id) VALUES (?,?)",
                        (group_id, pid),
                    )
                    added += 1
        console_log(f"Add people to a group: {added:,} people added to \"{group_name}\"")
        self.send_json({"ok": True, "added": added})

    def bulk_remove_group(self, body):
        group_name = clean_tag(str(body.get("group_name", "")))
        if not group_name:
            raise ValueError("group_name is required")
        person_ids = body.get("person_ids", [])
        if not isinstance(person_ids, list):
            raise ValueError("person_ids must be a list")
        person_ids = [int(pid) for pid in person_ids]
        removed = 0
        with self.db() as con:
            group_row = con.execute(
                "SELECT id FROM person_groups WHERE name=? COLLATE NOCASE", (group_name,)
            ).fetchone()
            if not group_row:
                console_log(f"Remove people from a group: nobody was in \"{group_name}\"")
                return self.send_json({"ok": True, "removed": 0})
            group_id = group_row["id"]
            for pid in person_ids:
                cur = con.execute(
                    "DELETE FROM person_group_members WHERE group_id=? AND person_id=?",
                    (group_id, pid),
                )
                removed += cur.rowcount
        console_log(f"Remove people from a group: {removed:,} removed from \"{group_name}\"")
        self.send_json({"ok": True, "removed": removed})

    def person_photo_thumbnails(self, params):
        person_id = int(params.get("person_id", ["0"])[0])
        if not person_id:
            raise ValueError("person_id is required")
        with self.db() as con:
            rows = con.execute(
                """SELECT a.id FROM asset_people ap
                   JOIN assets a ON a.id=ap.asset_id
                   WHERE ap.person_id=? AND ap.state='confirmed'
                     AND a.in_review_bin=0 AND a.media_type='image'
                   ORDER BY a.capture_date DESC, a.id DESC LIMIT 24""",
                (person_id,),
            ).fetchall()
            card_asset_id = con.execute(
                "SELECT card_asset_id FROM people WHERE id=?", (person_id,)
            ).fetchone()
        self.send_json({
            "photos": [{"id": int(row["id"])} for row in rows],
            "card_asset_id": int(card_asset_id["card_asset_id"]) if card_asset_id and card_asset_id["card_asset_id"] else None,
        })

    def set_person_card_photo(self, body):
        person_id = int(body["person_id"])
        asset_id = body.get("asset_id")
        if asset_id is not None:
            asset_id = int(asset_id)
        with self.db() as con:
            person = con.execute("SELECT id FROM people WHERE id=?", (person_id,)).fetchone()
            if not person:
                raise ValueError("person is no longer available")
            if asset_id is not None:
                asset = con.execute("SELECT id FROM assets WHERE id=?", (asset_id,)).fetchone()
                if not asset:
                    raise ValueError("photo is no longer available")
            con.execute("UPDATE people SET card_asset_id=? WHERE id=?", (asset_id, person_id))
            con.commit()
        self.send_json({"ok": True})

    def set_person_names(self, body):
        person_id = int(body["person_id"])
        primary_name = clean_tag(str(body.get("name", "")))
        if not primary_name:
            raise ValueError("enter the person's primary name")
        raw_aliases = body.get("aliases", [])
        if not isinstance(raw_aliases, list):
            raise ValueError("alternate names must be a list")
        aliases: list[str] = []
        seen = {primary_name.casefold()}
        for value in raw_aliases:
            alias = clean_tag(str(value))
            key = alias.casefold()
            if alias and key not in seen:
                aliases.append(alias); seen.add(key)

        renamed: list[int] = []
        with self.db() as con:
            person = con.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()
            if not person:
                raise ValueError("person is no longer available")
            old_name = str(person["name"])
            primary_conflict = con.execute(
                "SELECT id FROM people WHERE name=? COLLATE NOCASE AND id<>?",
                (primary_name, person_id),
            ).fetchone()
            primary_alias_conflict = con.execute(
                "SELECT person_id FROM person_aliases WHERE alias=? COLLATE NOCASE AND person_id<>?",
                (primary_name, person_id),
            ).fetchone()
            if primary_conflict or primary_alias_conflict:
                raise ValueError(f"“{primary_name}” already belongs to another person")
            for alias in aliases:
                name_conflict = con.execute(
                    "SELECT id FROM people WHERE name=? COLLATE NOCASE AND id<>?", (alias, person_id)
                ).fetchone()
                alias_conflict = con.execute(
                    "SELECT person_id FROM person_aliases WHERE alias=? COLLATE NOCASE AND person_id<>?",
                    (alias, person_id),
                ).fetchone()
                if name_conflict or alias_conflict:
                    raise ValueError(f"“{alias}” already belongs to another person")

            affected = con.execute(
                """SELECT DISTINCT a.id,a.relative_path FROM asset_people ap
                   JOIN assets a ON a.id=ap.asset_id
                   WHERE ap.person_id=? AND ap.state='confirmed'""",
                (person_id,),
            ).fetchall()
            embedded_old_assets: set[int] = set()
            if old_name.casefold() != primary_name.casefold():
                embedded_old_assets = {
                    int(row[0]) for row in con.execute(
                        """SELECT at.asset_id FROM asset_tags at JOIN tags t ON t.id=at.tag_id
                           WHERE at.asset_id IN (
                               SELECT asset_id FROM asset_people WHERE person_id=? AND state='confirmed'
                           ) AND at.source IN ('embedded_xmp','embedded_people')
                             AND t.name=? COLLATE NOCASE""",
                        (person_id, old_name),
                    )
                }

            con.execute("DELETE FROM person_aliases WHERE person_id=?", (person_id,))
            con.execute("UPDATE people SET name=? WHERE id=?", (primary_name, person_id))
            con.executemany(
                "INSERT INTO person_aliases(person_id,alias) VALUES (?,?)",
                [(person_id, alias) for alias in aliases],
            )
            name_changed = old_name != primary_name
            for asset in affected:
                asset_id = int(asset["id"])
                if asset_id in embedded_old_assets:
                    con.execute(
                        "INSERT OR IGNORE INTO asset_tag_exclusions(relative_path,tag) VALUES (?,?)",
                        (asset["relative_path"], old_name),
                    )
                sync_person_tags(con, asset_id)
                rebuild_search_row(con, asset_id)
                if name_changed:
                    tag_queue.remove_name(con, asset_id, old_name)
                    renamed.append(asset_id)
            if old_name.casefold() != primary_name.casefold():
                con.execute(
                    """DELETE FROM tags WHERE name=? COLLATE NOCASE AND NOT EXISTS (
                           SELECT 1 FROM asset_tags at WHERE at.tag_id=tags.id
                       )""",
                    (old_name,),
                )
            self._queue_writes(con, renamed)
        if old_name != primary_name:
            console_log(f'[People] Renamed "{old_name}" → "{primary_name}", updated {len(affected)} photo(s)')
        if aliases:
            console_log(f'[People] Aliases for "{primary_name}": {", ".join(aliases)}')
        elif old_name == primary_name:
            console_log(f'[People] Updated aliases for "{primary_name}"')
        self.send_json({
            "ok": True, "name": primary_name, "aliases": aliases,
            "updated_photos": len(affected),
        })

    @classmethod
    def _assert_catalog_idle_for_people_merge(cls) -> None:
        jobs = (
            (cls.library_lock, cls.library_job, {"scanning", "cancelling"}, "library scan"),
            (cls.ocr_lock, cls.ocr_job, {"running", "cancelling"}, "OCR"),
            (cls.semantic_lock, cls.semantic_job, {"running", "cancelling"}, "meaning indexing"),
        )
        for lock, job, active_states, label in jobs:
            with lock:
                if str(job.get("state", "")).casefold() in active_states:
                    raise ValueError(f"wait for {label} to finish before merging people")

    def possible_duplicate_people(self):
        with self.db() as con:
            pairs = find_possible_duplicates(con)
        self.send_json({"pairs": pairs})

    def dismiss_duplicate_people(self, body):
        try:
            left, right = (int(value) for value in body["person_ids"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("choose two people") from exc
        with self.db() as con:
            dismiss_duplicate_pair(con, left, right)
            con.commit()
        self.send_json({"ok": True})

    def merge_people(self, body):
        if not type(self).people_merge_lock.acquire(blocking=False):
            raise ValueError("another People merge is already in progress")
        try:
            return self._merge_people(body)
        finally:
            type(self).people_merge_lock.release()

    def _merge_people(self, body):
        """Merge duplicate person records into one chosen primary record."""
        try:
            target_id = int(body["target_person_id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("choose the person to keep") from exc
        raw_source_ids = body.get("source_person_ids", [])
        if not isinstance(raw_source_ids, list):
            raise ValueError("choose one or more names to merge")
        source_ids: list[int] = []
        for value in raw_source_ids:
            try:
                person_id = int(value)
            except (TypeError, ValueError) as exc:
                raise ValueError("invalid person selection") from exc
            if person_id == target_id:
                raise ValueError("the person to keep cannot also be merged")
            if person_id > 0 and person_id not in source_ids:
                source_ids.append(person_id)
        if not source_ids:
            raise ValueError("choose at least one other name to merge")
        if len(source_ids) > 50:
            raise ValueError("merge at most 50 names at a time")
        type(self)._assert_catalog_idle_for_people_merge()

        all_ids = [target_id, *source_ids]
        placeholders = ",".join("?" for _ in all_ids)
        source_placeholders = ",".join("?" for _ in source_ids)
        affected_asset_ids: list[int] = []
        target_name = ""
        source_names: list[str] = []
        database_backup = ""
        with self.db() as con:
            con.execute("BEGIN IMMEDIATE")
            rows = con.execute(
                f"SELECT id,name FROM people WHERE id IN ({placeholders})", all_ids
            ).fetchall()
            people = {int(row["id"]): str(row["name"]) for row in rows}
            missing = [person_id for person_id in all_ids if person_id not in people]
            if missing:
                raise ValueError("one of those people is no longer available")
            target_name = people[target_id]
            source_names = [people[person_id] for person_id in source_ids]

            target_aliases = [str(row[0]) for row in con.execute(
                "SELECT alias FROM person_aliases WHERE person_id=?", (target_id,)
            )]
            source_aliases = [str(row[0]) for row in con.execute(
                f"SELECT alias FROM person_aliases WHERE person_id IN ({source_placeholders})",
                source_ids,
            )]
            retained_names: list[str] = []
            retained_keys = {target_name.casefold(), *(name.casefold() for name in target_aliases)}
            for name in [*source_names, *source_aliases]:
                normalized = clean_tag(name)
                if normalized and normalized.casefold() not in retained_keys:
                    retained_names.append(normalized)
                    retained_keys.add(normalized.casefold())
            for name in retained_names:
                name_conflict = con.execute(
                    f"SELECT id FROM people WHERE name=? COLLATE NOCASE AND id NOT IN ({placeholders})",
                    (name, *all_ids),
                ).fetchone()
                alias_conflict = con.execute(
                    f"SELECT person_id FROM person_aliases WHERE alias=? COLLATE NOCASE "
                    f"AND person_id NOT IN ({placeholders})",
                    (name, *all_ids),
                ).fetchone()
                if name_conflict or alias_conflict:
                    raise ValueError(f"“{name}” already belongs to another person")

            database_backup = str(create_verified_database_backup(self.db_path))

            association_rows = con.execute(
                f"""SELECT asset_id,person_id,state,confidence,face_id,source,updated_at
                       FROM asset_people WHERE person_id IN ({placeholders})""",
                all_ids,
            ).fetchall()
            by_asset: dict[int, list[sqlite3.Row]] = {}
            for row in association_rows:
                by_asset.setdefault(int(row["asset_id"]), []).append(row)
            state_rank = {"rejected": 1, "suggested": 2, "confirmed": 3}

            merged_associations = []
            for asset_id, candidates in by_asset.items():
                winner = max(
                    candidates,
                    key=lambda row: (
                        state_rank[str(row["state"])],
                        row["face_id"] is not None,
                        float(row["confidence"]) if row["confidence"] is not None else -1.0,
                        str(row["updated_at"]),
                        int(row["person_id"]) == target_id,
                    ),
                )
                merged_associations.append((
                    asset_id,
                    str(winner["state"]),
                    winner["confidence"],
                    winner["face_id"],
                    str(winner["source"]) if int(winner["person_id"]) == target_id else "person-merge",
                    utc_now(),
                ))
            affected_asset_ids = sorted(by_asset)
            con.execute(
                f"DELETE FROM asset_people WHERE person_id IN ({placeholders})", all_ids
            )
            con.executemany(
                """INSERT INTO asset_people(asset_id,person_id,state,confidence,face_id,source,updated_at)
                   VALUES (?,?,?,?,?,?,?)""",
                [(asset_id, target_id, state, confidence, face_id, source, updated_at)
                 for asset_id, state, confidence, face_id, source, updated_at in merged_associations],
            )

            timestamp = utc_now()
            con.execute(
                f"""UPDATE people_review_actions SET undone_at=COALESCE(undone_at, ?)
                       WHERE person_id IN ({source_placeholders})
                          OR corrected_person_id IN ({source_placeholders})""",
                (timestamp, *source_ids, *source_ids),
            )
            con.execute(
                f"UPDATE people_review_actions SET person_id=? WHERE person_id IN ({source_placeholders})",
                (target_id, *source_ids),
            )
            con.execute(
                f"UPDATE people_review_actions SET corrected_person_id=? "
                f"WHERE corrected_person_id IN ({source_placeholders})",
                (target_id, *source_ids),
            )
            con.execute(
                f"DELETE FROM person_review_deferrals WHERE person_id IN ({source_placeholders})",
                source_ids,
            )
            con.execute(
                f"DELETE FROM person_face_profiles WHERE person_id IN ({placeholders})", all_ids
            )
            con.execute(
                f"DELETE FROM person_aliases WHERE person_id IN ({source_placeholders})", source_ids
            )
            con.executemany(
                "INSERT INTO person_aliases(person_id,alias) VALUES (?,?)",
                [(target_id, name) for name in retained_names],
            )
            con.execute(
                f"UPDATE face_embeddings SET person_id=? WHERE person_id IN ({source_placeholders})",
                (target_id, *source_ids),
            )
            con.execute(f"DELETE FROM people WHERE id IN ({source_placeholders})", source_ids)

            for asset_id in affected_asset_ids:
                sync_person_tags(con, asset_id)
                rebuild_search_row(con, asset_id)
            for name in source_names:
                con.execute(
                    """DELETE FROM tags WHERE name=? COLLATE NOCASE AND NOT EXISTS (
                           SELECT 1 FROM asset_tags WHERE tag_id=tags.id
                       )""",
                    (name,),
                )
            if affected_asset_ids:
                active_confirmed = con.execute(
                    f"""SELECT ap.asset_id FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                           WHERE ap.person_id=? AND ap.state='confirmed' AND a.in_review_bin=0
                             AND {_PUBLISHABLE_SQL}
                             AND ap.asset_id IN ({','.join('?' for _ in affected_asset_ids)})""",
                    (target_id, *affected_asset_ids),
                ).fetchall()
                for row in active_confirmed:
                    for name in source_names:
                        tag_queue.remove_name(con, int(row["asset_id"]), name)
                self._queue_writes(con, [row["asset_id"] for row in active_confirmed])

        learning_error = ""
        suggestions = None
        try:
            learned = learn_faces(self.db_path, apply=True)
            suggestions = int(learned["suggestions"])
        except Exception as exc:  # A merge remains valid even if face rebuilding is unavailable.
            learning_error = str(exc)
        # A merge folds one person's confirmed photos into another and cannot be
        # undone from the screen, so it is recorded in full.
        summary = (f"{len(source_names)} merged into \"{target_name}\", "
                   f"{len(affected_asset_ids):,} photos updated")
        if learning_error:
            summary += f"; face learning did not run — {learning_error}"
        console_log(f"Merge two people: {summary}")
        self.send_json({
            "ok": True,
            "person": target_name,
            "merged_names": source_names,
            "aliases": retained_names,
            "updated_photos": len(affected_asset_ids),
            "database_backup": database_backup,
            "suggestions": suggestions,
            "learning_error": learning_error,
        })

    def set_person_state(self, body):
        asset_id = int(body["id"]); name = clean_tag(str(body.get("name", "")))
        state = str(body.get("state", ""))
        if state not in {"confirmed", "rejected"}:
            raise ValueError("invalid person state")
        with self.db() as con:
            asset = self.get_active_asset(con, asset_id)
            row = con.execute("SELECT id,name FROM people WHERE name=? COLLATE NOCASE", (name,)).fetchone()
            if not row:
                raise ValueError("person is no longer available")
            changed = con.execute(
                "UPDATE asset_people SET state=?,updated_at=? WHERE asset_id=? AND person_id=?",
                (state, utc_now(), asset_id, int(row["id"])),
            ).rowcount
            if not changed:
                raise ValueError("person is no longer associated with this photo")
            if state == "rejected":
                self._reread_if_changed(con, asset)
                tag_queue.remove_name(con, asset_id, row["name"])
            else:
                tag_queue.drop_name_edit(con, asset_id, row["name"])
            sync_person_tags(con, asset_id); rebuild_search_row(con, asset_id)
            self._queue_writes(con, [asset_id])
        self.send_json({"ok": True})

    def version_info(self):
        install_root = Path(__file__).parent.parent.resolve()
        on_disk = _on_disk_app_version(install_root)
        self.send_json({
            "version": _STARTUP_VERSION,
            "startedAt": _STARTED_AT,
            "onDiskVersion": on_disk,
            "restartReady": bool(on_disk and on_disk != _STARTUP_VERSION),
            "pid": os.getpid(),
        })

    def _integrity(self, con) -> str:
        """SQLite's check of the whole database. It reads every page, so the
        answer is kept for a while: the Scan page asks every few seconds."""
        key, now = str(self.db_path), time.monotonic()
        checked = _integrity_answers.get(key)
        if checked is None or now - checked[0] > INTEGRITY_EVERY_SECONDS:
            checked = _integrity_answers[key] = (now, str(con.execute("PRAGMA quick_check").fetchone()[0]))
        return checked[1]

    def diagnostics(self):
        semantic = semantic_status(type(self).db_path)
        with self.db() as con:
            integrity = self._integrity(con)
            schema_version = int(con.execute("PRAGMA user_version").fetchone()[0])
            counts = {
                "assets": int(con.execute("SELECT COUNT(*) FROM assets WHERE in_review_bin=0").fetchone()[0]),
                "metadata_ready": int(con.execute("SELECT COUNT(*) FROM assets WHERE metadata_scanned=1 AND in_review_bin=0").fetchone()[0]),
                "cloud_only": int(con.execute("SELECT COUNT(*) FROM assets WHERE metadata_scanned=0 AND in_review_bin=0").fetchone()[0]),
                "mapped": int(con.execute("SELECT COUNT(*) FROM assets WHERE gps_latitude IS NOT NULL AND gps_longitude IS NOT NULL AND in_review_bin=0").fetchone()[0]),
                "location_pending": int(con.execute("SELECT COUNT(*) FROM assets WHERE location_scanned=0 AND in_review_bin=0").fetchone()[0]),
                "ocr_complete": int(con.execute("SELECT COUNT(*) FROM text_data WHERE ocr_scanned=1").fetchone()[0]),
                "ocr_with_text": int(con.execute("SELECT COUNT(*) FROM text_data WHERE ocr_text<>''").fetchone()[0]),
                "ocr_pending": int(con.execute("""SELECT COUNT(*) FROM text_data x JOIN assets a ON a.id=x.asset_id
                    WHERE a.media_type='image' AND a.metadata_scanned=1 AND a.in_review_bin=0 AND x.ocr_scanned=0""").fetchone()[0]),
                "ocr_errors": int(con.execute("SELECT COUNT(*) FROM text_data WHERE ocr_error<>''").fetchone()[0]),
                "scan_errors": int(con.execute("SELECT COUNT(*) FROM assets WHERE scan_error<>''").fetchone()[0]),
                "semantic_errors": int(con.execute("SELECT COUNT(*) FROM assets WHERE semantic_error<>''").fetchone()[0]),
                "face_scan_errors": int(con.execute("SELECT COUNT(*) FROM assets WHERE face_scan_error<>''").fetchone()[0]),
                "people_pending": int(con.execute(
                    """SELECT COUNT(DISTINCT ap.person_id) FROM asset_people ap JOIN assets a ON a.id=ap.asset_id
                       WHERE ap.state='suggested' AND a.in_review_bin=0 AND ap.person_id NOT IN (
                           SELECT person_id FROM person_review_deferrals
                       )"""
                ).fetchone()[0]),
                "unidentified_faces": int(con.execute(
                    """SELECT COUNT(*) FROM face_embeddings f JOIN assets a ON a.id=f.asset_id
                       WHERE f.ignored_at IS NULL AND f.unknown_at IS NULL AND f.skipped_at IS NULL
                         AND f.person_id IS NULL
                         AND a.in_review_bin=0
                         AND f.box_left IS NOT NULL AND f.box_top IS NOT NULL
                         AND f.box_right IS NOT NULL AND f.box_bottom IS NOT NULL"""
                ).fetchone()[0]),
                "publications": int(con.execute("SELECT COUNT(*) FROM metadata_publications").fetchone()[0]),
                "review_bin": int(con.execute("SELECT COUNT(*) FROM review_bin WHERE restored_at IS NULL").fetchone()[0]),
                "semantic_indexed": int(semantic["indexed"]),
                "semantic_remaining": int(semantic["remaining"]),
            }
            latest = con.execute(
                """SELECT finished_at,scanned,changed,unchanged,removed,errors,cancelled
                   FROM runs ORDER BY id DESC LIMIT 1"""
            ).fetchone()
        self.send_json({
            "app_version": APP_VERSION,
            "schema_version": schema_version,
            "current_schema": SCHEMA_VERSION,
            "integrity": integrity,
            "database": str(type(self).db_path),
            "database_bytes": type(self).db_path.stat().st_size if type(self).db_path.is_file() else 0,
            "library": str(type(self).library_root),
            "counts": counts,
            "last_scan": dict(latest) if latest else None,
        })

    def recent_log(self):
        from app_paths import log_dir
        log_file = log_dir() / "LensLedger.log"
        lines: list[str] = []
        if log_file.is_file():
            try:
                raw = log_file.read_text(encoding="utf-8", errors="replace")
                lines = raw.splitlines()[-200:]
            except Exception as exc:
                console_log(f"Could not read log file: {exc}")
        self.send_json({"lines": lines})

    @classmethod
    def _begin_update_check(cls, force: bool = False) -> bool:
        with cls.update_lock:
            if cls.update_job.get("state") == "checking":
                return False
            state = cls.update_job.get("state")
            if not force and state != "idle":
                if state == "available":
                    return False
                wait = cls.update_error_retry if state == "error" else cls.update_check_interval
                try:
                    checked = dt.datetime.fromisoformat(str(cls.update_job.get("checked_at", "")))
                    if dt.datetime.now(dt.timezone.utc) - checked < wait:
                        return False
                except ValueError:
                    # An error with no usable time is retried, as before; any
                    # other state without one is mid-install and left alone.
                    if state != "error":
                        return False
            cls.update_job = {
                "state": "checking",
                "message": "Checking GitHub for a verified LensLedger release…",
                "current_version": APP_VERSION,
            }

        def worker():
            try:
                result = check_for_update(APP_VERSION)
                release = result["release"]
                available = bool(result["available"])
                job = {
                    **result,
                    "state": "available" if available else "current",
                    "message": (
                        f"LensLedger {release['version']} is ready to install."
                        if available else f"LensLedger {APP_VERSION} is up to date."
                    ),
                    "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                }
            except Exception as exc:
                job = {
                    "state": "error",
                    "message": str(exc),
                    "current_version": APP_VERSION,
                    "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                }
            with cls.update_lock:
                cls.update_job = job

        threading.Thread(target=worker, name="LensLedger-update-check", daemon=True).start()
        return True

    def update_status(self):
        type(self)._begin_update_check()
        with type(self).update_lock:
            job = dict(type(self).update_job)
        install_root = Path(__file__).parent.parent.resolve()
        source_checkout = is_git_install(install_root)
        on_disk_version = _on_disk_app_version(install_root) if source_checkout else None
        job.update({
            "current_version": APP_VERSION,
            "managed_install": is_managed_install(install_root),
            "is_source_checkout": source_checkout,
            "current_install_root": str(install_root),
            "managed_install_root": str(managed_install_root()),
            "on_disk_version": on_disk_version,
            # The running process's APP_VERSION is baked in at import time and stays
            # stale until restarted; `git pull` (or any other on-disk change) doesn't
            # touch it. Comparing against a fresh read of product.py lets the update
            # panel tell "you're behind the on-disk code" apart from "you're behind
            # the latest GitHub release" and offer a plain restart for the former.
            "restart_ready": bool(source_checkout and on_disk_version and on_disk_version != APP_VERSION),
            # A source checkout used to be a dead end -- the panel could only
            # tell the user to run `git pull` themselves. It can now fetch and
            # check out the newest release tag in place, except on a working
            # copy with unpushed commits or edited files, which must be left
            # for its owner to handle with git directly.
            "git_available": git_available(),
            "can_git_update": bool(
                source_checkout and git_available() and not is_dev_checkout(install_root)
            ),
        })
        self.send_json(job)

    def check_update(self, _body):
        started = type(self)._begin_update_check(force=True)
        self.send_json({"ok": True, "state": "checking", "started": started}, 202)

    def _spawn_updater_helper(self, extra_args):
        helper_root = updates_root()
        helper_root.mkdir(parents=True, exist_ok=True)
        helper = helper_root / "lensledger-updater-helper.py"
        shutil.copy2(Path(__file__).parent / "lensledger_updater.py", helper)
        command = [sys.executable, str(helper), *extra_args]
        log_path = helper_root / "last-update.log"
        log_stream = log_path.open("w", encoding="utf-8")
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            subprocess.Popen(
                command, cwd=helper_root, stdin=subprocess.DEVNULL,
                stdout=log_stream, stderr=subprocess.STDOUT,
                close_fds=True, creationflags=flags,
            )
        finally:
            log_stream.close()

    def _schedule_shutdown(self):
        type(self).restart_requested = True

        def stop_server():
            threading.Event().wait(1.0)
            self.server.shutdown()

        threading.Thread(target=stop_server, name="LensLedger-update-shutdown", daemon=True).start()

    def install_update(self, body):
        install_root = Path(__file__).parent.parent.resolve()
        if self._refuse_restart_while_busy(body):
            return

        # A git checkout updates by fetching and checking out the newest release
        # tag. That is quick enough to do inline, and it reuses restart-source
        # for the reload rather than the managed install's helper handoff.
        if is_git_install(install_root):
            if not git_available():
                raise ValueError(
                    "This copy is a git checkout, but git is not installed or not on PATH. "
                    "Install git, or run Install LensLedger.cmd once to create a managed copy."
                )
            try:
                result = git_update(install_root)
            except UpdateError as exc:
                with type(self).update_lock:
                    type(self).update_job = {
                        "state": "error",
                        "message": str(exc),
                        "current_version": APP_VERSION,
                        "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                    }
                raise ValueError(str(exc)) from exc

            if not result.get("changed"):
                with type(self).update_lock:
                    type(self).update_job = {
                        "state": "current",
                        "message": f"LensLedger {APP_VERSION} is up to date.",
                        "current_version": APP_VERSION,
                        "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                    }
                self.send_json({
                    "ok": True,
                    "state": "current",
                    "message": f"Already on the newest release ({result.get('new_version')}).",
                })
                return

            with type(self).update_lock:
                type(self).update_job = {
                    "state": "restarting",
                    "message": (f"Updated to LensLedger {result.get('new_version')}. "
                                "Restarting…"),
                    "current_version": APP_VERSION,
                }
            if not launcher_restart_marker():
                try:
                    self._spawn_updater_helper([
                        "restart-source",
                        "--current-root", str(install_root),
                        "--wait-pid", str(os.getpid()),
                        "--old-window-pid", str(os.getppid()),
                    ])
                except Exception as exc:
                    message = (f"LensLedger was updated to {result.get('new_version')} but could not restart "
                               f"itself ({exc}). Close LensLedger and start it again to use the new version.")
                    with type(self).update_lock:
                        type(self).update_job = {
                            "state": "error",
                            "message": message,
                            "current_version": APP_VERSION,
                            "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                        }
                    raise ValueError(message) from exc
            self._schedule_shutdown()
            self.send_json({
                "ok": True,
                "state": "restarting",
                "previous_version": result.get("previous_version"),
                "new_version": result.get("new_version"),
                "message": (f"Updated {result.get('previous_version')} -> "
                            f"{result.get('new_version')}. LensLedger will reopen automatically."),
            }, 202)
            return

        if not is_managed_install(install_root):
            raise ValueError(
                "This copy is not a managed installation, so it cannot update itself. "
                "Update a source checkout with git pull, or run Install LensLedger.cmd "
                "once to create a separate managed copy."
            )
        with type(self).update_lock:
            if type(self).update_job.get("state") != "available":
                raise ValueError("No verified LensLedger update is ready to install")
            release = dict(type(self).update_job.get("release") or {})
            available_job = type(self).update_job
            type(self).update_job = {
                "state": "restarting",
                "message": f"Installing LensLedger {release.get('version', '')} and restarting…",
                "current_version": APP_VERSION,
                "release": release,
            }

        command_args = [
            "install-latest",
            "--current-root", str(install_root),
            "--current", APP_VERSION,
            "--wait-pid", str(os.getpid()),
            "--old-window-pid", str(os.getppid()),
        ]
        if (install_root / "photo-index.sqlite3").is_file():
            command_args.extend(["--legacy-root", str(install_root)])
        marker = launcher_restart_marker()
        if marker:
            marker.write_text("installing", encoding="utf-8")
            command_args.extend(["--no-launch", "--restart-marker", str(marker)])
        try:
            self._spawn_updater_helper(command_args)
        except Exception:
            if marker:
                marker.unlink(missing_ok=True)
            # Nothing is restarting, so the update has to stay available to try again.
            with type(self).update_lock:
                type(self).update_job = available_job
            raise
        self._schedule_shutdown()
        self.send_json({
            "ok": True,
            "state": "restarting",
            "message": "The verified update is being installed. LensLedger will reopen automatically.",
        }, 202)

    def _auto_writes_waiting(self) -> int:
        """Photos the automatic writer has yet to write, or 0 when it is not
        going to write any."""
        if not (auto_write_enabled() and self.library_is_chosen()
                and Path(self.db_path).is_file() and self.library_root.is_dir()):
            return 0
        try:
            with self.db() as con:
                return tag_queue.counts(con)["waiting"]
        except sqlite3.Error:
            # A restart may be how a troubled catalog gets sorted out.
            return 0

    def _refuse_restart_while_busy(self, body) -> bool:
        """Answer the request and return True when a running job, or photos
        waiting for the automatic tag writer, block the restart. With
        `stop_running`, ask the jobs to stop at their next safe point and wait
        for them -- the same stop Ctrl+C gives -- so the banner's "Stop and
        restart" is one click rather than a hunt for each job's own Stop
        button. Waiting photos need no stopping: shutdown lets the one being
        written finish, and the queue is kept for the next start."""
        handler_class = type(self)
        running = running_cancellable_jobs(handler_class)
        if running and body.get("stop_running"):
            cancel_running_jobs(handler_class)
            deadline = time.monotonic() + 60
            while running and time.monotonic() < deadline:
                time.sleep(0.5)
                running = running_cancellable_jobs(handler_class)
            if running:
                self.send_json({
                    "error": f"{' and '.join(running).capitalize()} did not stop within a minute. "
                             "Try again shortly.",
                    "running_jobs": running,
                }, 409)
                return True
            return False
        if body.get("stop_running"):
            return False
        warnings = []
        if "writing tags" in running:
            warnings.append("\"Write outstanding tags\" would stop before it finishes. Your changes "
                            "stay saved in LensLedger: click it again after the restart to write the rest.")
        else:
            waiting = self._auto_writes_waiting()
            if waiting:
                running.append("writing tags")
                photos = "1 photo is" if waiting == 1 else f"{waiting:,} photos are"
                warnings.append(f"{photos} still waiting to have tags written. Your changes stay "
                                "saved, and the writing carries on after LensLedger is back.")
        if not running:
            return False
        self.send_json({
            "error": " ".join([
                f"LensLedger is still busy with {' and '.join(running)}. Restarting now "
                "would interrupt it.", *warnings,
                "Choose \"Stop and restart\" to restart now, or wait for it to finish.",
            ]),
            "running_jobs": running,
            "warnings": warnings,
        }, 409)
        return True

    def restart_source(self, body):
        """Restart this process in place -- no download, no file changes. For a
        source checkout where `git pull` (or any other on-disk edit) already
        moved the code past what this running process has loaded; see
        update_status's `restart_ready`."""
        install_root = Path(__file__).parent.parent.resolve()
        if not (install_root / ".git").exists():
            raise ValueError("This copy is not a source checkout, so there is no on-disk code to restart into.")
        if self._refuse_restart_while_busy(body):
            return
        self._restart_in_place(
            "Restarting LensLedger to load the code already on disk…",
            "Restarting to load the code already on disk. LensLedger will reopen automatically.",
        )

    def restart_server(self, body):
        """The menu's "Restart server": a plain stop-and-start of this copy,
        whether it is a source checkout, a managed install or an extracted
        download -- the helper relaunches Start LensLedger.cmd from the
        install root in each case."""
        if self._refuse_restart_while_busy(body):
            return
        self._restart_in_place(
            "Restarting LensLedger…",
            "Restarting LensLedger. It will reopen automatically.",
        )

    def _restart_in_place(self, job_message, reply_message):
        install_root = Path(__file__).parent.parent.resolve()
        with type(self).update_lock:
            type(self).update_job = {
                "state": "restarting",
                "message": job_message,
                "current_version": APP_VERSION,
            }

        if not launcher_restart_marker():
            self._spawn_updater_helper([
                "restart-source",
                "--current-root", str(install_root),
                "--wait-pid", str(os.getpid()),
                "--old-window-pid", str(os.getppid()),
            ])
        self._schedule_shutdown()
        self.send_json({"ok": True, "state": "restarting", "message": reply_message}, 202)

    def reveal_file(self, body):
        asset_id = int(body["id"])
        with self.db() as con:
            asset = self.get_active_asset(con, asset_id)
        source_path = self.library_root / Path(asset["relative_path"])
        self._reveal_on_disk(source_path)

    def reveal_path(self, body):
        rel = body.get("path", "")
        if not rel:
            raise ValueError("Missing path")
        source_path = resolve_inside(self.library_root, rel)
        folder = source_path.parent
        if not folder.exists():
            raise ValueError("Folder not found on disk")
        if sys.platform == "win32":
            _open_explorer_in_front([str(folder)], folder)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
        self.send_json({"ok": True})

    def _reveal_on_disk(self, source_path: Path):
        if not source_path.exists():
            raise ValueError("File not found on disk")
        if sys.platform == "win32":
            _open_explorer_in_front(["/select,", str(source_path)], source_path.parent)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(source_path)])
        else:
            subprocess.Popen(["xdg-open", str(source_path.parent)])
        self.send_json({"ok": True})

    def ocr_status(self):
        with type(self).ocr_lock:
            job = dict(type(self).ocr_job)
        job["available"] = ocr_is_available()
        self.send_json(job)

    def ocr_errors(self):
        with self.db() as con:
            rows = con.execute(
                """SELECT a.path,a.relative_path,x.ocr_error FROM text_data x JOIN assets a ON a.id=x.asset_id
                   WHERE x.ocr_error<>'' ORDER BY a.id DESC LIMIT 200"""
            ).fetchall()
        self.send_json({"errors": [{"path": row["relative_path"], "full_path": row["path"], "error": row["ocr_error"]} for row in rows]})

    def start_ocr(self, body):
        if not ocr_is_available():
            raise ValueError("Text recognition (OCR) requires Windows — it uses the built-in Windows OCR engine")
        workers = max(1, min(8, int(body.get("workers", 4))))
        since = str(body.get("since", "")).strip() or None
        rescan = bool(body.get("rescan", False))
        if since:
            dt.date.fromisoformat(since)
        with type(self).ocr_lock:
            if type(self).ocr_job.get("state") == "running":
                raise ValueError("OCR is already running")
            with type(self).library_lock:
                if type(self).library_job.get("state") == "scanning":
                    raise ValueError("wait for the library scan to finish before starting OCR")
            if type(self).scan_all_job.get("state") == "running":
                raise ValueError("wait for \"Run all scans\" to finish, or stop it first")
            type(self).ocr_job = {
                "state": "running", "message": "Preparing local text recognition…",
                "total": 0, "attempted": 0, "with_text": 0, "errors": 0, "started_at": utc_now(),
            }
            type(self).ocr_cancel.clear()
        handler_class = type(self)
        database = handler_class.db_path
        started_at = handler_class.ocr_job["started_at"]
        threading.Thread(
            target=_run_ocr_job,
            args=(handler_class, database, since, workers, started_at, rescan),
            name="LensLedger-ocr", daemon=True,
        ).start()
        self.send_json({"ok": True, "state": "running"}, 202)

    def cancel_ocr(self, _body):
        with type(self).ocr_lock:
            if type(self).ocr_job.get("state") != "running":
                raise ValueError("OCR is not running")
            type(self).ocr_cancel.set()
            type(self).ocr_job["message"] = "Pausing after active images finish…"
        self.send_json({"ok": True, "state": "cancelling"}, 202)

    def semantic_job_status(self):
        coverage = semantic_status(type(self).db_path)
        with type(self).semantic_lock:
            job = dict(type(self).semantic_job)
        with type(self).semantic_install_lock:
            install = dict(type(self).semantic_install_job)
        cache = semantic_model_cache_info() if coverage.get("installed") else {}
        with type(self).model_download_lock:
            download = dict(type(self).model_download_job)
        device = semantic_device_status() if coverage.get("installed") else {}
        self.send_json({**coverage, **job, "install": install, "model_cache": cache, "model_download": download,
                        "device_summary": device.get("summary", ""), "device": device.get("device", ""),
                        "gpu_switch_available": semantic_gpu_switch_available() if device else False})

    def semantic_errors(self):
        with self.db() as con:
            rows = con.execute(
                """SELECT path, relative_path, semantic_error FROM assets
                   WHERE semantic_error<>'' AND in_review_bin=0
                   ORDER BY id DESC LIMIT 200"""
            ).fetchall()
            if not rows:
                model_row = con.execute(
                    "SELECT model FROM semantic_embeddings LIMIT 1"
                ).fetchone()
                if model_row:
                    rows = con.execute(
                        """SELECT a.path, a.relative_path FROM assets a
                           LEFT JOIN semantic_embeddings se ON se.asset_id=a.id AND se.model=?
                           WHERE a.media_type='image' AND a.metadata_scanned=1
                                 AND a.in_review_bin=0 AND se.asset_id IS NULL
                           ORDER BY a.id DESC LIMIT 200""",
                        (model_row["model"],),
                    ).fetchall()
                    self.send_json({
                        "errors": [{"path": row["relative_path"], "full_path": row["path"], "error": "Not indexed — no error recorded. Try rebuilding the meaning index."} for row in rows],
                    })
                    return
        self.send_json({
            "errors": [{"path": row["relative_path"], "full_path": row["path"], "error": row["semantic_error"]} for row in rows],
        })

    def start_semantic_index(self, body):
        settings = load_settings()
        scan_cfg = settings.get("scan", {})
        batch_size = max(1, min(64, int(body.get("batch_size", scan_cfg.get("semantic_batch_size", 16)))))
        mode = str(body.get("mode", "new") or "new")
        if mode not in SEMANTIC_BUILD_MODES:
            raise ValueError(f"Unknown meaning-search mode: {mode}")
        with type(self).semantic_lock:
            if type(self).semantic_job.get("state") == "running":
                raise ValueError("meaning indexing is already running")
            with type(self).library_lock:
                if type(self).library_job.get("state") == "scanning":
                    raise ValueError("wait for the library scan to finish first")
            with type(self).ocr_lock:
                if type(self).ocr_job.get("state") == "running":
                    raise ValueError("pause OCR before starting meaning indexing")
            if type(self).scan_all_job.get("state") == "running":
                raise ValueError("wait for \"Run all scans\" to finish, or stop it first")
            type(self).semantic_job = {
                "state": "running", "message": "Loading the optional local meaning model…",
                "total": 0, "indexed_this_pass": 0, "errors": 0, "started_at": utc_now(),
            }
            type(self).semantic_cancel.clear()
        handler_class = type(self)
        database = handler_class.db_path
        started_at = handler_class.semantic_job["started_at"]
        threading.Thread(
            target=_run_semantic_index_job,
            args=(handler_class, database, batch_size, started_at, mode),
            name="LensLedger-semantic", daemon=True,
        ).start()
        self.send_json({"ok": True, "state": "running"}, 202)

    def cancel_semantic_index(self, _body):
        with type(self).semantic_lock:
            if type(self).semantic_job.get("state") != "running":
                raise ValueError("meaning indexing is not running")
            type(self).semantic_cancel.set()
            type(self).semantic_job["message"] = "Pausing after the active image batch…"
        self.send_json({"ok": True, "state": "cancelling"}, 202)

    def install_semantic_requirements(self, _body):
        with type(self).semantic_install_lock:
            if type(self).semantic_install_job.get("state") == "installing":
                raise ValueError("Meaning search setup is already in progress")
            if semantic_is_available():
                raise ValueError("Meaning search is already installed")
            type(self).semantic_install_job = {
                "state": "installing",
                "message": "Downloading and installing the local meaning-search model software…",
                "started_at": utc_now(),
            }
        handler_class = type(self)
        packages = optional_requirements("meaning-search")

        def worker():
            action = Action("Meaning search setup", "installing the optional software with pip")
            try:
                tag = semantic_cuda_wheel_tag()
                if tag:
                    # An NVIDIA card is present: fetch the PyTorch build that can
                    # use it first, so the packages below find it already
                    # installed rather than pulling the card-less one from PyPI.
                    action.note(f"NVIDIA graphics card found; downloading PyTorch with graphics-card support ({tag})")
                    with handler_class.semantic_install_lock:
                        handler_class.semantic_install_job = {
                            "state": "installing",
                            "message": "Your NVIDIA graphics card was found. Downloading the PyTorch build that "
                                       "uses it (about 2.5 GB)…",
                            "started_at": utc_now(),
                        }
                    gpu_ok, gpu_tail = semantic_run_pip(
                        semantic_cuda_torch_pip_args(torch_requirement(packages), tag), timeout=3600)
                    if not gpu_ok:
                        action.note("graphics-card support could not be installed, continuing with the processor build: "
                                    + (gpu_tail.splitlines()[-1] if gpu_tail else "unknown error"))
                        with handler_class.semantic_install_lock:
                            handler_class.semantic_install_job = {
                                "state": "installing",
                                "message": "Graphics-card support could not be downloaded. Installing the "
                                           "processor version instead…",
                                "started_at": utc_now(),
                            }
                ok, tail = semantic_run_pip(["install", *packages], timeout=1800)
                if ok:
                    semantic_clear_cache()
                    with handler_class.semantic_install_lock:
                        handler_class.semantic_install_job = {
                            "state": "complete",
                            "message": "Meaning search is installed. You can build the index below.",
                        }
                    action.finish("installed")
                else:
                    with handler_class.semantic_install_lock:
                        handler_class.semantic_install_job = {
                            "state": "error",
                            "message": f"Install failed: {tail or 'unknown error'}",
                        }
                    action.failed(tail or "unknown error")
            except Exception as exc:
                action.failed(str(exc))
                with handler_class.semantic_install_lock:
                    handler_class.semantic_install_job = {"state": "error", "message": str(exc)}

        threading.Thread(target=worker, name="LensLedger-semantic-install", daemon=True).start()
        self.send_json({"ok": True, "state": "installing"}, 202)

    def semantic_gpu_setup(self, body):
        """Switch an installed, card-less PyTorch to the NVIDIA build. PyTorch is
        in use by this very process, so the swap cannot happen here: it is queued
        in a marker file and carried out by the next start, before PyTorch loads."""
        wanted = body.get("parts") or ["torch", "faces"]
        parts = [part for part, needed in (("torch", semantic_gpu_switch_available()),
                                           ("faces", face_gpu_switch_available()))
                 if needed and part in wanted]
        if not parts:
            raise ValueError("Nothing to switch: no NVIDIA graphics card was found, or it is already in use.")
        if self._refuse_restart_while_busy(body):
            return
        (data_root() / SEMANTIC_GPU_SWITCH_MARKER).write_text(json.dumps({"parts": parts}), encoding="ascii")
        self._restart_in_place(
            "Restarting LensLedger to download graphics-card support for meaning search…",
            "Restarting. The terminal window shows the download (about 2.5 GB); LensLedger reopens when it is done.",
        )

    def delete_semantic_model(self, body):
        model_id = str(body.get("model", ""))
        if not model_id:
            raise ValueError("No model specified")
        settings = load_settings()
        active_model = settings.get("scan", {}).get("semantic_model", "ViT-B-32/openai")
        if model_id == active_model:
            raise ValueError("Cannot delete the currently selected model. Switch to a different model first.")
        deleted = semantic_delete_model(model_id)
        self.send_json({"ok": True, "deleted": deleted})

    def download_semantic_model(self, body):
        model_id = str(body.get("model", ""))
        if not model_id or model_id not in SEMANTIC_SUPPORTED_MODELS:
            raise ValueError("Unsupported model")
        cache = semantic_model_cache_info()
        if cache.get(model_id, {}).get("downloaded"):
            raise ValueError("Model is already downloaded")
        handler_class = type(self)
        with handler_class.model_download_lock:
            if handler_class.model_download_job.get("state") == "downloading":
                raise ValueError("A model download is already in progress")
            model_name = model_id.split("/")[0]
            size_label = next((m["size"] for m in AVAILABLE_MODELS if m["id"] == model_id), "")
            handler_class.model_download_job = {
                "state": "downloading",
                "model": model_id,
                "message": f"Downloading {model_name} ({size_label})…",
            }

        def worker():
            try:
                console_log(f"Model download: downloading {model_id} ({size_label})…")
                semantic_encoder_for(model_id)
                console_log(f"Model download: {model_id} complete")
                with handler_class.model_download_lock:
                    handler_class.model_download_job = {"state": "complete", "model": model_id, "message": "Download complete"}
            except Exception as exc:
                console_log(f"Model download: failed — {exc}")
                with handler_class.model_download_lock:
                    handler_class.model_download_job = {"state": "error", "model": model_id, "message": str(exc)}

        threading.Thread(target=worker, name="LensLedger-model-download", daemon=True).start()
        self.send_json({"ok": True, "state": "downloading"}, 202)

    def face_scan_job_status(self):
        coverage = face_scan_status(type(self).db_path)
        with type(self).face_scan_lock:
            job = dict(type(self).face_scan_job)
        with type(self).face_install_lock:
            install = dict(type(self).face_install_job)
        cache = face_model_cache_info() if coverage.get("installed") else {}
        device = face_device_status() if coverage.get("installed") else {}
        self.send_json({**coverage, **job, "install": install, "model_cache": cache,
                        "device_summary": device.get("summary", ""),
                        "gpu_switch_available": face_gpu_switch_available() if device.get("device") == "cpu" else False})

    def face_scan_errors(self):
        self.send_json({"errors": face_scan_list_errors(type(self).db_path)})

    def start_face_scan(self, body):
        mode = str(body.get("mode", "new") or "new")
        if mode not in FACE_SCAN_MODES:
            raise ValueError(f"Unknown face-detection mode: {mode}")
        with type(self).face_scan_lock:
            if type(self).face_scan_job.get("state") == "running":
                raise ValueError("Face detection is already running")
            if not face_is_available():
                raise ValueError(
                    'Face detection is not set up yet. Install it from the Settings page first.'
                )
            with type(self).library_lock:
                if type(self).library_job.get("state") == "scanning":
                    raise ValueError("wait for the library scan to finish before starting face detection")
            if type(self).scan_all_job.get("state") == "running":
                raise ValueError("wait for \"Run all scans\" to finish, or stop it first")
            type(self).face_scan_job = {
                "state": "running", "message": "Preparing local face detection…",
                "total": 0, "processed": 0, "faces_found": 0, "errors": 0, "started_at": utc_now(),
            }
            type(self).face_scan_cancel.clear()
        handler_class = type(self)
        database = handler_class.db_path
        library_root = handler_class.library_root
        started_at = handler_class.face_scan_job["started_at"]
        threading.Thread(
            target=_run_face_scan_job, args=(handler_class, database, library_root, started_at, mode),
            name="LensLedger-face-scan", daemon=True,
        ).start()
        self.send_json({"ok": True, "state": "running"}, 202)

    def cancel_face_scan(self, _body):
        with type(self).face_scan_lock:
            if type(self).face_scan_job.get("state") != "running":
                raise ValueError("Face detection is not running")
            type(self).face_scan_cancel.set()
            type(self).face_scan_job["message"] = "Pausing after the active photo finishes…"
        self.send_json({"ok": True, "state": "cancelling"}, 202)

    def install_face_requirements(self, _body):
        with type(self).face_install_lock:
            if type(self).face_install_job.get("state") == "installing":
                raise ValueError("Face detection setup is already in progress")
            if face_is_available():
                raise ValueError("Face detection is already installed")
            type(self).face_install_job = {
                "state": "installing",
                "message": "Downloading and installing the local face-detection model software…",
                "started_at": utc_now(),
            }
        handler_class = type(self)
        packages = optional_requirements("face-locations")

        def worker():
            action = Action("Face detection setup", "installing the optional software with pip")
            try:
                result = subprocess.run(
                    [sys.executable, "-m", "pip", "install", *packages],
                    capture_output=True, text=True, timeout=1800,
                )
                if result.returncode == 0:
                    if semantic_cuda_wheel_tag() == "cu130":
                        action.note("NVIDIA graphics card found; switching to the graphics-card runtime")
                        gpu_ok, gpu_tail = switch_faces_to_gpu(packages)
                        if not gpu_ok:
                            action.note("graphics-card support could not be installed, using the processor: "
                                        + (gpu_tail.splitlines()[-1] if gpu_tail else "unknown error"))
                    with handler_class.face_install_lock:
                        handler_class.face_install_job = {
                            "state": "complete",
                            "message": "Face detection is installed. You can scan for faces below.",
                        }
                    action.finish("installed")
                else:
                    tail = "\n".join((result.stderr or result.stdout).strip().splitlines()[-8:])
                    with handler_class.face_install_lock:
                        handler_class.face_install_job = {
                            "state": "error",
                            "message": f"Install failed: {tail or 'unknown error'}",
                        }
                    action.failed(tail or "unknown error")
            except Exception as exc:
                action.failed(str(exc))
                with handler_class.face_install_lock:
                    handler_class.face_install_job = {"state": "error", "message": str(exc)}

        threading.Thread(target=worker, name="LensLedger-face-install", daemon=True).start()
        self.send_json({"ok": True, "state": "installing"}, 202)

    def scan_all_status(self):
        with type(self).scan_all_lock:
            job = dict(type(self).scan_all_job)
        self.send_json(job)

    def start_scan_all(self, _body):
        handler_class = type(self)
        with handler_class.scan_all_lock:
            if handler_class.scan_all_job.get("state") == "running":
                raise ValueError("\"Run all scans\" is already in progress")
            with handler_class.library_lock:
                if handler_class.library_job.get("state") == "scanning":
                    raise ValueError("wait for the current location scan to finish first")
            with handler_class.ocr_lock:
                if handler_class.ocr_job.get("state") == "running":
                    raise ValueError("wait for the current OCR pass to finish first")
            with handler_class.semantic_lock:
                if handler_class.semantic_job.get("state") == "running":
                    raise ValueError("wait for the current meaning-search pass to finish first")
            with handler_class.face_scan_lock:
                if handler_class.face_scan_job.get("state") == "running":
                    raise ValueError("wait for the current face-detection pass to finish first")
            started_at = utc_now()
            handler_class.scan_all_job = {
                "state": "running", "step": None, "message": "Starting…", "started_at": started_at,
            }
            handler_class.scan_all_cancel.clear()
        root = handler_class.library_root
        database = handler_class.db_path
        threading.Thread(
            target=_run_scan_all_job, args=(handler_class, root, database, started_at),
            name="LensLedger-scan-all", daemon=True,
        ).start()
        self.send_json({"ok": True, "state": "running"}, 202)

    def cancel_scan_all(self, _body):
        handler_class = type(self)
        with handler_class.scan_all_lock:
            if handler_class.scan_all_job.get("state") != "running":
                raise ValueError("\"Run all scans\" is not running")
            handler_class.scan_all_cancel.set()
            current_step = handler_class.scan_all_job.get("step")
            handler_class.scan_all_job["message"] = "Stopping after the current step…"
        if current_step == "location":
            handler_class.library_cancel.set()
        elif current_step == "ocr":
            handler_class.ocr_cancel.set()
        elif current_step == "semantic":
            handler_class.semantic_cancel.set()
        elif current_step == "face":
            handler_class.face_scan_cancel.set()
        self.send_json({"ok": True, "state": "cancelling"}, 202)

    def backup_database(self, _body):
        destination = create_verified_database_backup(type(self).db_path)
        size = destination.stat().st_size
        console_log(f"Create database backup: written to {destination.name} "
                    f"({metadata_backups.human_bytes(size)})")
        self.send_json({"ok": True, "path": str(destination), "bytes": size})

    def library_status(self):
        with type(self).library_lock:
            job = dict(type(self).library_job)
        job.pop("error_details", None)
        job["current_root"] = str(type(self).library_root)
        self.send_json(job)

    def library_errors(self):
        with type(self).library_lock:
            in_memory = list(type(self).library_job.get("error_details", []))
        if in_memory:
            root = str(type(self).library_root)
            for entry in in_memory:
                entry["full_path"] = str(Path(root) / entry["path"])
            self.send_json({"errors": in_memory[:200]})
            return
        with self.db() as con:
            rows = con.execute(
                """SELECT path, relative_path, scan_error FROM assets
                   WHERE scan_error<>'' ORDER BY id DESC LIMIT 200"""
            ).fetchall()
        self.send_json({"errors": [{"path": row["relative_path"], "full_path": row["path"], "error": row["scan_error"]} for row in rows]})

    def library_options(self):
        config = load_library_config()
        known = []
        for value in config.get("libraries", []):
            root = Path(str(value))
            if root.is_dir():
                known.append({"label": root.name or str(root), "path": str(root.resolve())})
        self.send_json({
            "suggestions": suggested_library_roots(),
            "known": known,
            "current_root": str(type(self).library_root),
        })

    def browse_library(self, _body):
        self.send_json({"path": choose_library_folder()})

    def add_library(self, body):
        value = str(body.get("path", "")).strip()
        if not value:
            raise ValueError("choose a photo library folder")
        root = Path(value).resolve()
        if not root.is_dir():
            raise ValueError("that folder does not exist")
        db_location = str(body.get("db_location", "library")).strip()
        if db_location == "appdata":
            database = library_db_path_appdata(root).resolve()
        else:
            database = library_db_path(root).resolve()
        database.parent.mkdir(parents=True, exist_ok=True)
        associate_db_path(root, database)
        save_library_state(root)
        self.send_json({"ok": True, "path": str(root), "database": str(database)})

    def relocate_library(self, body):
        old_path = str(body.get("old_path", "")).strip()
        new_path = str(body.get("new_path", "")).strip()
        if not old_path or not new_path:
            raise ValueError("both old and new paths are required")
        new_root = Path(new_path).resolve()
        if not new_root.is_dir():
            raise ValueError("the new folder does not exist")
        old_root = Path(old_path).resolve()
        database = library_db_path(old_root)
        if not database.is_file():
            # A database kept inside the folder moved along with it.
            database = library_db_path(new_root)
        if not database.is_file():
            raise ValueError("no database found for the original library, in its old folder or the new one")
        with type(self).library_lock:
            if type(self).library_job.get("state") == "scanning":
                raise ValueError("cannot relocate while a scan is running")
        associate_db_path(new_root, database)
        with connect(database) as con:
            old_prefix = str(old_root)
            new_prefix = str(new_root)
            con.execute(
                "UPDATE assets SET path = ? || SUBSTR(path, ?) WHERE path LIKE ? ESCAPE '\\'",
                (new_prefix, len(old_prefix) + 1, old_prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"),
            )
            try:
                con.execute("UPDATE assets SET library_root = ? WHERE library_root = ?", (new_prefix, old_prefix))
            except sqlite3.OperationalError:
                pass
        old_cf = str(old_root).casefold()
        move_library_record(old_root, new_root)
        if str(self.library_root).casefold() == old_cf:
            type(self).current_library = (new_root, database)
        self.send_json({"ok": True, "path": str(new_root)})

    def open_library(self, body):
        value = str(body.get("path", "")).strip()
        if not value:
            raise ValueError("choose a photo library folder")
        with type(self).write_tags_lock:
            tags_running = type(self).write_tags_job.get("state") == "running"
        if tags_running:
            raise ValueError("Tags are being written to the photos in this library. Wait for that to finish, or stop it, before opening another library")
        if type(self).keyword_cleanup_job.get("state") == "running":
            raise ValueError("Garbled keywords are being checked or removed in this library. "
                             "Wait for that to finish, or stop it, before opening another library")
        root = Path(value).resolve()
        if not root.is_dir():
            raise ValueError("that photo library folder does not exist")
        db_location = str(body.get("db_location", "library")).strip()
        if db_location == "appdata":
            database = library_db_path_appdata(root).resolve()
        else:
            database = library_db_path(root).resolve()
        database.parent.mkdir(parents=True, exist_ok=True)
        associate_db_path(root, database)
        with type(self).library_lock:
            if type(self).library_job.get("state") == "scanning":
                raise ValueError("another photo library is currently being indexed")
            if type(self).scan_all_job.get("state") == "running":
                raise ValueError("wait for \"Run all scans\" to finish, or stop it first")
            type(self).library_job = {
                "state": "scanning", "message": "Discovering photos and videos…",
                "target_root": str(root), "scanned": 0, "changed": 0,
                "unchanged": 0, "removed": 0, "errors": 0, "placeholders": 0,
                "started_at": utc_now(),
            }
            type(self).library_cancel.clear()
        handler_class = type(self)
        started_at = handler_class.library_job["started_at"]
        threading.Thread(
            target=_run_library_scan_job, args=(handler_class, root, database, started_at),
            name="LensLedger-library-index", daemon=True,
        ).start()
        self.send_json({"ok": True, "state": "scanning", "path": str(root)}, 202)

    def cancel_library_scan(self, _body):
        with type(self).library_lock:
            if type(self).library_job.get("state") != "scanning":
                raise ValueError("there is no scan running")
            type(self).library_cancel.set()
            type(self).library_job["message"] = "Pausing after the current file…"
        self.send_json({"ok": True, "state": "cancelling"}, 202)

    def update_subject(self, body):
        asset_id = int(body["id"]); subject = clean_tag(str(body.get("subject", "")))
        with self.db() as con:
            asset = self.get_active_asset(con, asset_id)
            before = con.execute(
                "SELECT subject FROM asset_annotations WHERE relative_path=?", (asset["relative_path"],)
            ).fetchone()
            con.execute("""INSERT INTO asset_annotations(relative_path,subject,tags) VALUES (?,?,'')
                ON CONFLICT(relative_path) DO UPDATE SET subject=excluded.subject""", (asset["relative_path"], subject))
            set_source_tags(con, asset_id, "subject", [subject] if subject else [])
            if subject:
                con.execute("DELETE FROM asset_tag_exclusions WHERE relative_path=? AND tag=? COLLATE NOCASE", (asset["relative_path"], subject))
            rebuild_search_row(con, asset_id)
            if subject != (before["subject"] if before else ""):
                self._queue_writes(con, [asset_id])
        self.send_json({"ok": True})

    def update_description(self, body):
        asset_id = int(body["id"])
        description = _clean_description(body["description"])
        with self.db() as con:
            self.get_active_asset(con, asset_id)
            save_description(con, asset_id, description, DESCRIPTION_WAITING)
            self._queue_writes(con, [asset_id])
        self.send_json({"ok": True, "description": description, "description_pending": True})

    def add_tag(self, body):
        asset_id = int(body["id"])
        incoming = [
            clean_tag(part) for part in re.split(r"[,;\n]+", str(body.get("tag", "")))
            if clean_tag(part)
        ]
        if not incoming: raise ValueError("enter at least one tag")
        with self.db() as con:
            asset = self.get_active_asset(con, asset_id)
            row = con.execute("SELECT subject,tags FROM asset_annotations WHERE relative_path=?", (asset["relative_path"],)).fetchone()
            names = split_tags(row["tags"] if row else "")
            known = {name.casefold() for name in names}
            changed = 0
            for tag in incoming:
                if tag.casefold() not in known:
                    names.append(tag); known.add(tag.casefold()); changed += 1
            con.execute("""INSERT INTO asset_annotations(relative_path,subject,tags) VALUES (?,?,?)
                ON CONFLICT(relative_path) DO UPDATE SET tags=excluded.tags""", (asset["relative_path"], row["subject"] if row else "", ";".join(names)))
            for tag in incoming:
                changed += con.execute("DELETE FROM asset_tag_exclusions WHERE relative_path=? AND tag=? COLLATE NOCASE", (asset["relative_path"], tag)).rowcount
            set_source_tags(con, asset_id, "asset_rule", names); rebuild_search_row(con, asset_id)
            if changed:
                self._queue_writes(con, [asset_id])
        self.send_json({"ok": True, "added": len(incoming)})

    def set_rating(self, body):
        ids = body.get("ids", [])
        if not isinstance(ids, list) or not ids:
            raise ValueError("select at least one photo")
        if len(ids) > 500:
            raise ValueError("too many photos selected (max 500)")
        rating = int(body.get("rating", -1))
        if rating not in range(0, 6):
            raise ValueError("a rating is 0 to 5 stars")
        changed: list[int] = []
        with self.db() as con:
            for asset_id in ids:
                asset = self.get_active_asset(con, int(asset_id))
                before = asset_rating(con, asset["relative_path"])
                if before != rating:
                    changed.append(int(asset_id))
                    if rating:
                        tag_queue.keep_rating(con, int(asset_id))
                    else:
                        tag_queue.clear_rating(con, int(asset_id))
                if rating:
                    con.execute(
                        """INSERT INTO asset_ratings(relative_path,rating,updated_at) VALUES (?,?,?)
                           ON CONFLICT(relative_path) DO UPDATE SET rating=excluded.rating,updated_at=excluded.updated_at""",
                        (asset["relative_path"], rating, utc_now()),
                    )
                else:
                    con.execute("DELETE FROM asset_ratings WHERE relative_path=?", (asset["relative_path"],))
            self._queue_writes(con, changed)
        self.send_json({"ok": True, "rating": rating, "photos_rated": len(ids)})

    def add_tag_batch(self, body):
        ids = body.get("ids", [])
        if not isinstance(ids, list) or not ids:
            raise ValueError("select at least one photo")
        if len(ids) > 500:
            raise ValueError("too many photos selected (max 500)")
        incoming = [
            clean_tag(part) for part in re.split(r"[,;\n]+", str(body.get("tag", "")))
            if clean_tag(part)
        ]
        if not incoming:
            raise ValueError("enter at least one tag")
        total = 0
        changed: list[int] = []
        with self.db() as con:
            for asset_id in ids:
                asset_id = int(asset_id)
                asset = self.get_active_asset(con, asset_id)
                row = con.execute("SELECT subject,tags FROM asset_annotations WHERE relative_path=?", (asset["relative_path"],)).fetchone()
                names = split_tags(row["tags"] if row else "")
                known = {name.casefold() for name in names}
                added = 0
                for tag in incoming:
                    if tag.casefold() not in known:
                        names.append(tag); known.add(tag.casefold()); added += 1
                if added:
                    con.execute("""INSERT INTO asset_annotations(relative_path,subject,tags) VALUES (?,?,?)
                        ON CONFLICT(relative_path) DO UPDATE SET tags=excluded.tags""", (asset["relative_path"], row["subject"] if row else "", ";".join(names)))
                    for tag in incoming:
                        con.execute("DELETE FROM asset_tag_exclusions WHERE relative_path=? AND tag=? COLLATE NOCASE", (asset["relative_path"], tag))
                    set_source_tags(con, asset_id, "asset_rule", names); rebuild_search_row(con, asset_id)
                    changed.append(asset_id)
                    total += 1
            self._queue_writes(con, changed)
        console_log(f"Add tags in bulk: {len(incoming):,} tags applied to {total:,} photos")
        self.send_json({"ok": True, "photos_tagged": total, "tags_applied": len(incoming)})

    def add_folder_tag(self, body):
        asset_id = int(body["id"])
        incoming = [
            clean_tag(part) for part in re.split(r"[,;\n]+", str(body.get("tag", "")))
            if clean_tag(part)
        ]
        if not incoming:
            raise ValueError("enter at least one event tag")
        with self.db() as con:
            asset = self.get_active_asset(con, asset_id)
            folder = asset["folder"]
            existing = {
                row[0].casefold() for row in con.execute(
                    "SELECT tag FROM folder_tags WHERE folder=?", (folder,)
                )
            }
            added = 0
            for tag in incoming:
                con.execute("DELETE FROM folder_tag_removals WHERE folder=? AND tag=?", (folder, tag))
                if tag.casefold() not in existing:
                    con.execute("INSERT INTO folder_tags(folder,tag) VALUES (?,?)", (folder, tag))
                    existing.add(tag.casefold())
                    added += 1
            folder_names = [
                row[0] for row in con.execute(
                    "SELECT tag FROM folder_tags WHERE folder=? ORDER BY tag", (folder,)
                )
            ]
            folder_assets = con.execute(
                "SELECT id FROM assets WHERE folder=?", (folder,)
            ).fetchall()
            for row in folder_assets:
                set_source_tags(con, int(row["id"]), "folder_rule", folder_names)
                rebuild_search_row(con, int(row["id"]))
            if added:
                self._queue_writes(con, [row["id"] for row in folder_assets])
        self.send_json({"ok": True, "added": added, "assets": len(folder_assets)})

    def remove_folder_tag(self, body):
        asset_id = int(body["id"]); tag = clean_tag(str(body.get("tag", "")))
        if not tag: raise ValueError("tag cannot be empty")
        with self.db() as con:
            folder = self.get_active_asset(con, asset_id)["folder"]
            if not con.execute("DELETE FROM folder_tags WHERE folder=? AND tag=?", (folder, tag)).rowcount:
                raise ValueError("that tag is not on this folder")
            con.execute("INSERT OR IGNORE INTO folder_tag_removals(folder,tag) VALUES (?,?)", (folder, tag))
            folder_names = [
                row[0] for row in con.execute(
                    "SELECT tag FROM folder_tags WHERE folder=? ORDER BY tag", (folder,)
                )
            ]
            folder_assets = con.execute("SELECT * FROM assets WHERE folder=?", (folder,)).fetchall()
            for row in folder_assets:
                photo_id = int(row["id"])
                self._reread_if_changed(con, row)
                set_source_tags(con, photo_id, "folder_rule", folder_names)
                # A copy already saved in the file has to be taken out of it. A
                # person of the same name stays.
                carried = self._file_carries(con, photo_id, tag)
                if carried["keyword"]:
                    tag_queue.set_name_edit(con, photo_id, tag, False, carried["person"])
                rebuild_search_row(con, photo_id)
            self._queue_writes(con, [row["id"] for row in folder_assets])
        self.send_json({"ok": True, "assets": len(folder_assets)})

    def remove_tag(self, body):
        asset_id = int(body["id"]); tag = clean_tag(str(body.get("tag", "")))
        if not tag: raise ValueError("tag cannot be empty")
        with self.db() as con:
            asset = self.get_active_asset(con, asset_id)
            self._reread_if_changed(con, asset)
            carried = self._file_carries(con, asset_id, tag)
            hidden = con.execute(
                """INSERT OR IGNORE INTO asset_tag_exclusions(relative_path,tag,in_keywords,in_people)
                   VALUES (?,?,?,?)""",
                (asset["relative_path"], tag, int(carried["keyword"]), int(carried["person"])),
            ).rowcount
            rebuild_search_row(con, asset_id)
            if hidden:
                self._queue_writes(con, [asset_id])
        self.send_json({"ok": True})

    def restore_tag(self, body):
        asset_id = int(body["id"]); tag = clean_tag(str(body.get("tag", "")))
        with self.db() as con:
            asset = self.get_active_asset(con, asset_id)
            hidden = con.execute(
                """SELECT in_keywords,in_people FROM asset_tag_exclusions
                   WHERE relative_path=? AND tag=? COLLATE NOCASE""", (asset["relative_path"], tag),
            ).fetchone()
            if hidden:
                self._reread_if_changed(con, asset)
                con.execute("DELETE FROM asset_tag_exclusions WHERE relative_path=? AND tag=? COLLATE NOCASE", (asset["relative_path"], tag))
                # A write since it was hidden has taken it out of the file.
                now = self._embedded_carries(con, asset_id, tag)
                keyword = now["keyword"] or bool(hidden["in_keywords"])
                person = now["person"] or bool(hidden["in_people"])
                if (keyword, person) != (now["keyword"], now["person"]):
                    tag_queue.set_name_edit(con, asset_id, tag, keyword, person)
                rebuild_search_row(con, asset_id)
                self._queue_writes(con, [asset_id])
        self.send_json({"ok": True})

    def move_to_review_bin(self, body):
        asset_id = int(body["id"])
        moves: list[tuple[Path, Path]] = []
        try:
            with self.db() as con:
                # Hold the write lock from before the photo is read until the
                # move is committed, so a library scan cannot remove the
                # photo's row while its file is out of the folder.
                con.execute("BEGIN IMMEDIATE")
                asset = self.get_active_asset(con, asset_id)
                review_id = self._move_asset_to_review_bin(con, asset, moves)
                if review_id is None:
                    raise ValueError("refusing to move this path")
                console_log("Move a photo to the Review Bin: moved out of the library — "
                            f"{asset['relative_path']}")
        except Exception:
            self._undo_noted_moves(moves)
            raise
        self._moves_recorded(moves)
        self.send_json({"ok": True, "review_id": review_id})

    def _move_asset_to_review_bin(self, con, asset, moves):
        """Move one catalogued file into the Review Bin and record it. Returns
        the review id, or None when the file is missing or in a protected
        folder. ``moves`` collects (source, destination) so a failure later in
        a batch can put every file back."""
        source = Path(asset["path"]).resolve(); source.relative_to(self.library_root)
        if any(part in {"!LensLedger", "_PhotoIndex", "_FaceData"} for part in source.relative_to(self.library_root).parts) or not source.is_file():
            return None
        review_root = review_bin_root().resolve()
        destination = review_root / Path(asset["relative_path"])
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination = unused_review_path(con, destination)
        destination.resolve().relative_to(review_root)
        review_id = con.execute("""INSERT INTO review_bin(asset_id,original_path,original_relative_path,review_path,moved_at)
            VALUES (?,?,?,?,?)""", (int(asset["id"]), str(source), asset["relative_path"], str(destination), utc_now())).lastrowid
        con.execute("UPDATE assets SET path=?,in_review_bin=1 WHERE id=?", (str(destination), int(asset["id"])))
        file_moves.note(self.db_path, source, destination)
        file_moves.safe_move(source, destination)
        moves.append((source, destination))
        return review_id

    def _keep_best_plan(self, con, body):
        """The sets the duplicates view currently shows, with a keeper chosen for each."""
        params = {key: [str(body.get(key, "") or "")] for key in (
            "q", "date", "rating", "near", "from", "to", "kind", "camera", "shape", "gps", "folder", "spot")}
        people = body.get("people")
        params["people"] = [str(person) for person in people] if isinstance(people, list) else []
        query, selected_date, _scope, _person, _sort, _page, near_point, min_rating = self.parse_photo_query(params)
        clauses = ["a.in_review_bin=0"]
        values: list[object] = []
        rating_clauses, rating_values = rating_place_filters(min_rating, near_point)
        clauses.extend(rating_clauses)
        values.extend(rating_values)
        filter_sql, filter_values = filter_clauses(parse_filters(params))
        clauses.extend(filter_sql)
        values.extend(filter_values)
        if selected_date:
            try:
                dt.date.fromisoformat(selected_date)
                clauses.append("a.capture_date=?")
                values.append(selected_date)
            except ValueError:
                pass
        groups = cached_groups(con, "duplicates", find_exact_duplicate_groups,
                               " AND ".join(clauses), values, TOKEN_RE.findall(query))
        return plan_keep_best(con, groups)

    def keep_best_preview(self, body):
        with self.db() as con:
            plan = self._keep_best_plan(con, body)
        extras = [extra for entry in plan for extra in entry["extras"]]
        moving = [extra for entry in one_run(plan, KEEP_BEST_LIMIT) for extra in entry["extras"]]
        self.send_json({
            "sets": len(plan),
            "extras": len(extras),
            "move_ids": [extra["id"] for extra in moving],
            "bytes": sum(extra["size_bytes"] for extra in moving),
            "token": plan_token(plan),
            "limit": KEEP_BEST_LIMIT,
            "examples": plan[:12],
        })

    def keep_best_apply(self, body):
        """Keep one copy of each set of identical photos, carry the user's tags,
        rating and people from the others onto it, and move the others to the
        Review Bin, where each can be restored."""
        token = str(body.get("token", ""))
        moves: list[tuple[Path, Path]] = []
        action = Action("Keep the best copy of each duplicate set", "")
        binned = 0
        done_sets = 0
        reclaimed = 0
        merged_total = {"rating": 0, "subject": 0, "tags": 0, "people": 0, "text": 0}
        review_ids: list[int] = []
        try:
            with self.db() as con:
                con.execute("BEGIN IMMEDIATE")
                plan = self._keep_best_plan(con, body)
                if not token or token != plan_token(plan):
                    raise ValueError("The duplicate sets changed since they were previewed. Preview them again.")
                for entry in one_run(plan, KEEP_BEST_LIMIT):
                    extra_ids = [extra["id"] for extra in entry["extras"]]
                    merged = merge_into_keeper(con, entry["keeper"]["id"], extra_ids)
                    if any(merged.values()):
                        self._queue_writes(con, [entry["keeper"]["id"]])
                    moved_here = 0
                    for extra in entry["extras"]:
                        asset = self.get_active_asset(con, extra["id"])
                        review_id = self._move_asset_to_review_bin(con, asset, moves)
                        if review_id is None:
                            continue
                        review_ids.append(review_id)
                        moved_here += 1
                        reclaimed += extra["size_bytes"]
                    if moved_here == 0:
                        continue
                    binned += moved_here
                    done_sets += 1
                    for key, count in merged.items():
                        merged_total[key] += count
                    action.progress(f"{done_sets:,} sets done, {binned:,} copies moved")
                remaining = max(0, sum(len(entry["extras"]) for entry in plan) - binned)
        except Exception:
            self._undo_noted_moves(moves)
            raise
        self._moves_recorded(moves)
        action.finish(f"{binned:,} copies from {done_sets:,} sets moved to the Review Bin")
        self.send_json({
            "ok": True, "sets": done_sets, "binned": binned, "bytes": reclaimed,
            "merged": merged_total, "remaining": remaining, "review_ids": review_ids,
        })

    def move_to_review_bin_batch(self, body):
        ids = body.get("ids", [])
        if not isinstance(ids, list) or not ids:
            raise ValueError("select at least one photo")
        if len(ids) > 500:
            raise ValueError("too many photos selected (max 500)")
        review_ids = []
        action = Action("Move photos to the Review Bin", f"{len(ids):,} selected")
        moves: list[tuple[Path, Path]] = []
        try:
            with self.db() as con:
                con.execute("BEGIN IMMEDIATE")
                for asset_id in ids:
                    asset_id = int(asset_id)
                    asset = self.get_active_asset(con, asset_id)
                    review_id = self._move_asset_to_review_bin(con, asset, moves)
                    if review_id is None:
                        continue
                    review_ids.append(review_id)
                    action.note(f"moved out of the library: {asset['relative_path']}")
        except Exception:
            self._undo_noted_moves(moves)
            raise
        self._moves_recorded(moves)
        skipped = len(ids) - len(review_ids)
        summary = f"{len(review_ids):,} photos moved to the Review Bin"
        if skipped > 0:
            summary += f", {skipped:,} skipped because the file was missing"
        action.finish(summary)
        self.send_json({"ok": True, "moved": len(review_ids), "review_ids": review_ids})

    def _moves_recorded(self, moves) -> None:
        """The catalog holds these moves now, so they need no further watching."""
        file_moves.done(self.db_path, [destination for _source, destination in moves])

    def _undo_noted_moves(self, moves) -> None:
        _undo_file_moves(moves)
        # One that could not be put back stays noted, to be tried again.
        file_moves.done(self.db_path, [destination for _source, destination in moves
                                       if not destination.exists()])

    def _restore_review_item(self, con, review_id, moves):
        row = con.execute("SELECT * FROM review_bin WHERE id=? AND restored_at IS NULL", (review_id,)).fetchone()
        if not row: raise ValueError("review item is no longer available")
        source = review_bin_file(row["review_path"])
        # By its place in the library, which still holds after the library moves.
        relative = row["original_relative_path"]
        destination = resolve_inside(self.library_root, relative)
        if not source.is_file() or destination.exists(): raise ValueError("cannot restore because the source is missing or destination exists")
        asset = con.execute("SELECT relative_path FROM assets WHERE id=?", (row["asset_id"],)).fetchone()
        self._free_path_for(con, row["asset_id"], relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        file_moves.note(self.db_path, source, destination)
        file_moves.safe_move(source, destination)
        moves.append((source, destination))
        folder = Path(relative).parent.as_posix()
        con.execute(
            "UPDATE assets SET path=?,relative_path=?,folder=?,filename=?,in_review_bin=0 WHERE id=?",
            (str(destination), relative, folder, destination.name, row["asset_id"]))
        if asset and asset["relative_path"] != relative:
            move_path_records(con, asset["relative_path"], relative)
        rebuild_search_row(con, row["asset_id"])
        con.execute("UPDATE review_bin SET restored_at=? WHERE id=?", (utc_now(), review_id))
        console_log("Restore from the Review Bin: put back — "
                    f"{row['original_relative_path']}")

    def _free_path_for(self, con, asset_id: int, relative: str) -> None:
        """Another record may still have the path of a photo coming back."""
        other = con.execute("SELECT id, in_review_bin FROM assets WHERE relative_path=? AND id<>?",
                            (relative, asset_id)).fetchone()
        if not other:
            return
        if other["in_review_bin"]:
            set_aside_binned_record(con, int(other["id"]), relative)
        else:
            # Its file is gone, or the restore would have been refused; the
            # next scan would remove it.
            delete_search_rows(con, [other["id"]])
            con.execute("DELETE FROM assets WHERE id=?", (other["id"],))

    def restore_from_review_bin(self, body):
        review_id = int(body["review_id"])
        moves: list[tuple[Path, Path]] = []
        try:
            with self.db() as con:
                # A scan waits until the record matches where the file now is.
                con.execute("BEGIN IMMEDIATE")
                self._restore_review_item(con, review_id, moves)
        except Exception:
            self._undo_noted_moves(moves)
            raise
        self._moves_recorded(moves)
        self.send_json({"ok": True})

    def restore_review_bin_batch(self, body):
        """Put back everything a bulk Trash moved. One photo that cannot be
        restored (its old spot is taken, its file is gone) must not strand the
        rest, so each is attempted and the failures are reported by name."""
        review_ids = body.get("review_ids", [])
        if not isinstance(review_ids, list) or not review_ids:
            raise ValueError("choose at least one photo to restore")
        if len(review_ids) > 500:
            raise ValueError("too many photos selected (max 500)")
        restored = 0
        failed = []
        with self.db() as con:
            for review_id in review_ids:
                review_id = int(review_id)
                row = con.execute("SELECT original_relative_path FROM review_bin WHERE id=?", (review_id,)).fetchone()
                name = row["original_relative_path"] if row else str(review_id)
                moves: list[tuple[Path, Path]] = []
                try:
                    # Each photo is saved before the next is moved.
                    con.execute("BEGIN IMMEDIATE")
                    self._restore_review_item(con, review_id, moves)
                    con.commit()
                    restored += 1
                except (ValueError, OSError, sqlite3.Error) as exc:
                    con.rollback()
                    self._undo_noted_moves(moves)
                    failed.append({"review_id": review_id, "path": name, "error": str(exc)})
                else:
                    self._moves_recorded(moves)
        self.send_json({"ok": not failed, "restored": restored, "failed": failed})

    def delete_from_review_bin(self, body):
        review_id = int(body["review_id"])
        with self.db() as con:
            row = con.execute("SELECT * FROM review_bin WHERE id=? AND restored_at IS NULL", (review_id,)).fetchone()
            if not row:
                raise ValueError("review item is no longer available")
            source = review_bin_file(row["review_path"])
            if source.is_file():
                source.unlink()
                console_log("Delete from the Review Bin: deleted permanently — "
                            f"{row['original_relative_path']}")
            else:
                console_log("Delete from the Review Bin: the file was already gone — "
                            f"{row['original_relative_path']}")
            if self._still_binned(con, row["asset_id"]):
                con.execute("DELETE FROM asset_tags WHERE asset_id=?", (row["asset_id"],))
                con.execute("DELETE FROM asset_people WHERE asset_id=?", (row["asset_id"],))
                con.execute("DELETE FROM face_embeddings WHERE asset_id=?", (row["asset_id"],))
                delete_search_rows(con, [row["asset_id"]])
                con.execute("DELETE FROM assets WHERE id=?", (row["asset_id"],))
            con.execute("DELETE FROM review_bin WHERE id=?", (review_id,))
        self.send_json({"ok": True})

    @staticmethod
    def _still_binned(con, asset_id) -> bool:
        return bool(con.execute("SELECT 1 FROM assets WHERE id=? AND in_review_bin=1",
                                (asset_id,)).fetchone())

    def empty_review_bin(self):
        deleted = 0
        missing = 0
        refused = 0
        with self.db() as con:
            ids = [row["id"] for row in con.execute(
                "SELECT id FROM review_bin WHERE restored_at IS NULL ORDER BY id")]
            action = Action("Empty the Review Bin", f"{len(ids):,} photos to delete permanently")
            for start in range(0, len(ids), REMOVAL_BATCH):
                if start:
                    time.sleep(REMOVAL_PAUSE_SECONDS)
                batch = ids[start:start + REMOVAL_BATCH]
                # Each batch is saved on its own so other work can write in
                # between, and is read again so that a photo restored in the
                # meantime is left alone.
                con.execute("BEGIN IMMEDIATE")
                rows = con.execute(
                    "SELECT * FROM review_bin WHERE restored_at IS NULL "
                    f"AND id IN ({','.join('?' * len(batch))}) ORDER BY id", batch,
                ).fetchall()
                gone = []
                for row in rows:
                    try:
                        source = review_bin_file(row["review_path"])
                    except ValueError as exc:
                        refused += 1
                        action.failure(row["original_relative_path"], str(exc))
                        continue
                    # Deleting a photo cannot be undone, so each one is named as it
                    # goes. This log is the only remaining record afterwards.
                    if source.is_file():
                        try:
                            source.unlink()
                        except OSError as exc:
                            refused += 1
                            action.failure(row["original_relative_path"], str(exc))
                            continue
                        action.note(f"deleted permanently: {row['original_relative_path']}")
                    else:
                        missing += 1
                        action.failure(row["original_relative_path"], "the file was already gone")
                    gone.append(row)
                    deleted += 1
                binned = [row["asset_id"] for row in gone if self._still_binned(con, row["asset_id"])]
                asset_ids = [(asset_id,) for asset_id in binned]
                delete_search_rows(con, binned)
                con.executemany("DELETE FROM asset_tags WHERE asset_id=?", asset_ids)
                con.executemany("DELETE FROM asset_people WHERE asset_id=?", asset_ids)
                con.executemany("DELETE FROM face_embeddings WHERE asset_id=?", asset_ids)
                con.executemany("DELETE FROM assets WHERE id=?", asset_ids)
                con.executemany("DELETE FROM review_bin WHERE id=?", [(row["id"],) for row in gone])
                con.commit()
        summary = f"{deleted:,} photos deleted permanently"
        if missing:
            summary += f", {missing:,} were already gone"
        if refused:
            summary += f", {refused:,} left alone because their file is outside the Review Bin"
        if not deleted and not refused:
            summary = "the Review Bin was already empty"
        action.finish(summary)
        self.send_json({"ok": not refused, "deleted": deleted, "refused": refused})

    def serve_web_asset(self, name: str):
        if not WEB_ASSET_NAME_RE.fullmatch(name):
            return self.send_error(404)
        path = (WEB_ROOT / name).resolve()
        try:
            path.relative_to(WEB_ROOT.resolve())
        except ValueError:
            return self.send_error(403)
        if not path.is_file():
            return self.send_error(404)
        content_type = WEB_ASSET_CONTENT_TYPES.get(path.suffix, "application/octet-stream")
        self.send_bytes(path.read_bytes(), content_type, cache="public, max-age=31536000, immutable")

    def serve_logo(self):
        path = Path(__file__).parent.parent / "assets" / "lensledger-logo.png"
        if not path.is_file(): return self.send_error(404)
        self.send_bytes(path.read_bytes(), "image/png", cache="private, max-age=86400")

    def serve_favicon(self):
        path = Path(__file__).parent.parent / "assets" / "lensledger-favicon.png"
        if not path.is_file(): return self.send_error(404)
        self.send_bytes(path.read_bytes(), "image/png", cache="private, max-age=86400")

    def serve_world_map(self):
        path = Path(__file__).parent.parent / "assets" / "world-map.svg"
        if not path.is_file(): return self.send_error(404)
        self.send_bytes(path.read_bytes(), "image/svg+xml", cache="private, max-age=86400")

    thumbnail_writes = 0
    thumbnail_lock = threading.Lock()

    def serve_thumb(self, params):
        """A small JPEG of a photo, made once and kept on disk.

        Lists and cards show photos far smaller than the originals, which can be
        many megabytes each. Anything that cannot be made into a thumbnail, or
        that is asked for larger than the largest one, is sent as the original.
        """
        try: asset_id = int(params.get("id", [""])[0])
        except ValueError: return self.send_error(400)
        try: requested = int(params.get("size", [str(THUMBNAIL_DEFAULT_SIZE)])[0])
        except ValueError: requested = THUMBNAIL_DEFAULT_SIZE
        bucket = thumbnail_bucket(requested)
        with self.db() as con:
            row = con.execute("SELECT path FROM assets WHERE id=? AND in_review_bin=0", (asset_id,)).fetchone()
        if not row: return self.send_error(404)
        path = Path(row["path"]).resolve()
        try: path.relative_to(self.library_root)
        except ValueError: return self.send_error(403)
        if not path.is_file(): return self.send_error(404)
        is_video = path.suffix.lower() in VIDEO_EXTENSIONS
        if bucket is None or not (is_video or path.suffix.lower() in IMAGE_EXTENSIONS):
            return self.serve_media(params)
        etag = picture_etag(path, f"thumb{bucket}")
        if self.send_if_held(etag):
            return
        try:
            cached = thumbnail_cache_file(path, bucket)
            try:
                data = cached.read_bytes()
            except OSError:
                data = (render_video_thumbnail if is_video else render_thumbnail)(path, bucket)
                self.keep_thumbnail(cached, data)
        except Exception:
            if is_video:
                return self.send_error(404)
            return self.serve_media(params)
        self.send_bytes(data, "image/jpeg", cache=PICTURE_CACHE_CONTROL, media=True, etag=etag)

    def keep_thumbnail(self, cached: Path, data: bytes):
        """Store a thumbnail; a full or unwritable disk only means it is made again."""
        temporary = None
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=cached.parent, suffix=".tmp")
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
            os.replace(temporary, cached)
            cls = type(self)
            with cls.thumbnail_lock:
                cls.thumbnail_writes += 1
                prune = cls.thumbnail_writes % THUMBNAIL_PRUNE_EVERY == 0
            if prune:
                # Off the request: sorting a full cache takes a second or more.
                threading.Thread(target=_prune_thumbnails_once, name="LensLedger-thumbnails",
                                 daemon=True).start()
        except OSError:
            if temporary:
                Path(temporary).unlink(missing_ok=True)

    def serve_media(self, params):
        try: asset_id = int(params.get("id", [""])[0])
        except ValueError: return self.send_error(400)
        with self.db() as con:
            row = con.execute("SELECT path FROM assets WHERE id=? AND in_review_bin=0", (asset_id,)).fetchone()
        if not row: return self.send_error(404)
        path = Path(row["path"]).resolve()
        try: path.relative_to(self.library_root)
        except ValueError: return self.send_error(403)
        if not path.is_file(): return self.send_error(404)
        etag = picture_etag(path, "media")
        if self.send_if_held(etag):
            return
        if path.suffix.lower() in (".heic", ".heif"):
            try:
                with Image.open(path) as image:
                    image = ImageOps.exif_transpose(image).convert("RGB")
                    buffer = io.BytesIO()
                    image.save(buffer, format="JPEG", quality=90)
            except Exception:
                return self.send_error(500)
            data = buffer.getvalue()
            self.send_bytes(data, "image/jpeg", cache=PICTURE_CACHE_CONTROL, media=True, etag=etag)
            return
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200); self.send_header("Content-Type", content_type); self.send_header("Content-Length", str(path.stat().st_size)); self.send_header("Cache-Control", PICTURE_CACHE_CONTROL); self.send_header("ETag", etag); self.send_media_headers(); self.end_headers()
        with path.open("rb") as stream:
            while chunk := stream.read(1024 * 1024): self.wfile.write(chunk)

    def log_message(self, format, *args):
        pass


class LensLedgerHTTPServer(ThreadingHTTPServer):
    """Silences the stock traceback dump for client disconnects mid-response.

    A browser tab navigating away or refreshing while a long-poll status
    request is in flight aborts the socket -- that is normal client
    behavior, not a server bug, so it should not spam the console."""

    daemon_threads = True
    # On Windows "reuse" lets a second copy listen on a port already in use.
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


# Ctrl+C during a long job used to kill LensLedger outright, which is not what
# anyone means by it: they want the batch to stop, not the program to go away.
# The first press cancels whatever is running and leaves the server up; a press
# with nothing running quits; and a second press within a few seconds always
# quits, so it can never become something you cannot get out of.
INTERRUPT_QUIT_WINDOW_SECONDS = 5.0

# job name shown to the user -> (lock attribute, job attribute, cancel attribute,
# the states that count as "still working")
CANCELLABLE_JOBS = (
    ("the photo location scan", "library_lock", "library_job", "library_cancel", ("scanning",)),
    ("text recognition", "ocr_lock", "ocr_job", "ocr_cancel", ("running",)),
    ("meaning search", "semantic_lock", "semantic_job", "semantic_cancel", ("running",)),
    ("face detection", "face_scan_lock", "face_scan_job", "face_scan_cancel", ("running",)),
    ("writing tags", "write_tags_lock", "write_tags_job", "write_tags_cancel", ("running",)),
    ("the garbled keyword cleanup", "keyword_cleanup_lock", "keyword_cleanup_job",
     "keyword_cleanup_cancel", ("running",)),
    ("classifying photos", "classify_lock", "classify_job", "classify_cancel", ("running",)),
    ("run all scans", "scan_all_lock", "scan_all_job", "scan_all_cancel", ("running",)),
)


def running_cancellable_jobs(handler_class) -> list[str]:
    """Names of the jobs currently doing work, in the words the user knows."""
    names = []
    for label, _lock_attr, job_attr, _cancel_attr, active_states in CANCELLABLE_JOBS:
        job = getattr(handler_class, job_attr, None)
        if job is None:
            continue
        # Read the state without taking the job's lock: classify holds its lock
        # for the whole run, so waiting for it here would hang the very key
        # press that is meant to interrupt it.
        try:
            state = dict(job).get("state")
        except Exception:
            continue
        if state in active_states:
            names.append(label)
    return names


def cancel_running_jobs(handler_class) -> list[str]:
    """Ask every running job to stop at its next safe point."""
    stopped = []
    for label, _lock_attr, job_attr, cancel_attr, active_states in CANCELLABLE_JOBS:
        job = getattr(handler_class, job_attr, None)
        cancel = getattr(handler_class, cancel_attr, None)
        if job is None or cancel is None:
            continue
        try:
            state = dict(job).get("state")
        except Exception:
            continue
        if state in active_states:
            cancel.set()
            stopped.append(label)
    return stopped


def install_interrupt_handler(server, handler_class) -> None:
    last_press = {"at": 0.0}

    def quit_now(reason: str) -> None:
        console_log(f"{APP_NAME} is stopping — {reason}")
        # shutdown() blocks until serve_forever() returns, so it cannot be
        # called from the thread that is inside serve_forever().
        threading.Thread(target=server.shutdown, name="LensLedger-shutdown",
                         daemon=True).start()

    def on_interrupt(_signum, _frame):
        now = time.monotonic()
        pressed_again = (now - last_press["at"]) < INTERRUPT_QUIT_WINDOW_SECONDS
        last_press["at"] = now

        running = running_cancellable_jobs(handler_class)
        if not running:
            return quit_now("nothing was running")
        if pressed_again:
            return quit_now(f"Ctrl+C pressed again while {', '.join(running)} was running")

        stopped = cancel_running_jobs(handler_class)
        console_log(
            f"Ctrl+C: stopping {', '.join(stopped)} at the next safe point. "
            f"{APP_NAME} is still running — press Ctrl+C again within "
            f"{int(INTERRUPT_QUIT_WINDOW_SECONDS)} seconds to quit instead."
        )

    try:
        signal.signal(signal.SIGINT, on_interrupt)
    except (ValueError, OSError):
        # Not the main thread, or a platform without SIGINT: leave the default.
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {APP_NAME} {APP_VERSION}")
    parser.add_argument("--db", type=Path)
    parser.add_argument("--root", type=Path)
    parser.add_argument(
        "--data-dir", type=Path,
        help="Keep settings, safety copies, logs and library state in this folder "
             "instead of the usual one. Use it to try things out without touching "
             "your real library or its settings.",
    )
    parser.add_argument("--port", type=int, default=5309)
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--restarted", action="store_true")
    parser.add_argument("--in-tab", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--handoff", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.data_dir:
        # Set before anything reads it. Every data path resolves per call, so
        # this redirects settings, safety copies, logs and library state
        # together -- a test run cannot half-escape into the real folder.
        os.environ["LENSLEDGER_DATA_DIR"] = str(args.data_dir.expanduser().resolve())
        console_log(f"Data folder: {os.environ['LENSLEDGER_DATA_DIR']} (set by --data-dir)")
    apply_pending_gpu_switch()
    root = (args.root or load_library_state()).resolve()
    database = (args.db or library_db_path(root)).resolve()
    associate_db_path(root, database)
    # Before anything opens it: a new version copies the catalog as the old one left it.
    _take_due_backup(database, opening=True)
    _settle_interrupted_moves(database)
    SearchHandler.root_given_at_launch = args.root is not None
    SearchHandler.current_library = (root, database); SearchHandler.csrf_token = secrets.token_urlsafe(32)
    url = f"http://localhost:{args.port}/"
    try:
        server = LensLedgerHTTPServer(("localhost", args.port), SearchHandler)
    except OSError as exc:
        raise SystemExit(
            f"LensLedger could not start: port {args.port} is in use, probably by another "
            f"copy of LensLedger. Close it, or open {url} ({exc})") from None
    # Only once the port is ours, so another running copy's write is left alone.
    _settle_unfinished_writes(database, root)
    settings = load_settings()
    # Only the copy a Start file launched: the link belongs to the whole user
    # account, and a test server must not take it over.
    SearchHandler.owns_browser_link = (
        browser_link.supported() and args.port == browser_link.PORT and not args.data_dir
        and bool(os.environ.get("LENSLEDGER_RESTART_MARKER")))
    SearchHandler.sync_browser_link(settings)
    watch_cfg = settings.get("watch", {})
    watcher = FolderWatcher(
        interval_minutes=int(watch_cfg["interval_minutes"]),
        scan_fn=lambda: _run_automatic_scan(SearchHandler),
    )
    SearchHandler.folder_watcher = watcher
    if watch_cfg.get("enabled"):
        watcher.start()
    ingest_cfg = settings.get("ingest", {})
    def _after_import(count):
        console_log(f"Auto-import: triggering scan for {count} new file(s)")
        watcher.scan_soon(delay=5)
    def _already_in_library(path):
        if not SearchHandler.library_is_chosen():
            return False
        try:
            with connect(SearchHandler.db_path) as con:
                return library_has_identical_file(con, path)
        except (sqlite3.Error, OSError):
            return False
    pipeline = IngestPipeline(
        source_folder=str(ingest_cfg.get("source_folder", "")),
        destination_folder=str(ingest_cfg.get("destination_folder", "")),
        rules=ingest_cfg.get("rules", []),
        default_template=str(ingest_cfg.get("default_template", "")),
        interval_minutes=int(ingest_cfg["interval_minutes"]),
        on_batch_complete=_after_import,
        is_already_in_library=_already_in_library,
    )
    SearchHandler.ingest_pipeline = pipeline
    if ingest_cfg.get("enabled"):
        pipeline.start()
    # Folder names saved during an earlier run are applied once nothing is busy.
    SearchHandler.waiting_renames.start()
    # Changes still waiting from an earlier run are written once it is under way.
    SearchHandler.tag_writer = tag_queue.TagWriter(SearchHandler.auto_write_step)
    SearchHandler.tag_writer.start()
    threading.Thread(target=_keep_backups_current, args=(SearchHandler,),
                     name="LensLedger-backups", daemon=True).start()
    print("\n" + "=" * 62, flush=True)
    if args.restarted:
        print(f"  {APP_NAME} v{APP_VERSION} — new version loaded.\n  {APP_TAGLINE}\n", flush=True)
    else:
        print(f"  {APP_NAME} v{APP_VERSION}\n  {APP_TAGLINE}\n", flush=True)
    print(f"  Local library: {url}\n  Press Ctrl+C in this window to stop LensLedger.", flush=True)
    print("=" * 62 + "\n", flush=True)
    console_log(f"{APP_NAME} v{APP_VERSION} started")
    console_log(f"Library: {root}")
    console_log(f"Database: {database}")
    if watch_cfg.get("enabled"):
        console_log(f"Folder watcher: enabled (every {int(watch_cfg['interval_minutes'])} min)")
    if ingest_cfg.get("enabled"):
        console_log(f"Auto-import: enabled (every {int(ingest_cfg['interval_minutes'])} min)")
    if not args.restarted and not args.no_open:
        browser_timer = threading.Timer(1.0, webbrowser.open, args=(url,))
        browser_timer.daemon = True
        browser_timer.start()
    install_interrupt_handler(server, SearchHandler)
    try: server.serve_forever()
    except KeyboardInterrupt: console_log(f"{APP_NAME} is stopping...")
    finally:
        # First, and waited for: a photo being written is finished, not cut off.
        SearchHandler.tag_writer.stop()
        watcher.stop()
        pipeline.stop()
        SearchHandler.waiting_renames.stop()
        server.server_close(); print(f"{APP_NAME} stopped.", flush=True)
    # Start LensLedger.cmd relaunches in the same window on this code (or, for
    # an older launcher, closes itself while a helper opens a new one); a window
    # killed from outside exits non-zero, and Windows Terminal keeps such tabs open.
    if getattr(SearchHandler, "restart_requested", False):
        sys.exit(RESTART_EXIT_CODE)


if __name__ == "__main__":
    main()
