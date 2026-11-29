"""Persist and discover LensLedger photo-library locations."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from app_paths import (
    default_library_root, libraries_root, read_json_object, settings_path, write_json_atomically,
)


def library_state_file() -> Path:
    """Where the record of known libraries lives.

    Resolved on every call rather than once at import. Binding it at import
    meant whatever LENSLEDGER_DATA_DIR said at that moment won for the life of
    the process, so anything pointing elsewhere afterwards -- a test, a second
    library, a tool -- still read and wrote the real file.
    """
    return settings_path()


def library_database_root() -> Path:
    return libraries_root()


def default_library() -> Path:
    return default_library_root()


def library_db_path(root: Path) -> Path:
    root = root.resolve()
    config = _load_db_mappings()
    root_key = str(root).casefold()
    if root_key in config:
        mapped = config[root_key]
        if os.path.isabs(mapped):
            candidate = Path(mapped)
        else:
            candidate = library_database_root() / mapped
        if candidate.is_file():
            return candidate
    label = re.sub(r'[<>:"/\\|?*]+', " ", root.name).strip() or "photo-library"
    expected = root / ".LensLedger" / f"LensLedger-{label}.sqlite3"
    if not expected.is_file():
        # The folder was renamed, taking its database with it under the old name.
        carried = database_inside(root)
        if carried:
            return carried
    return expected


def database_inside(root: Path) -> Path | None:
    """The one database kept inside a library folder, whatever it is called."""
    try:
        found = [path for path in (root / ".LensLedger").glob("LensLedger-*.sqlite3") if path.is_file()]
    except OSError:
        return None
    return found[0] if len(found) == 1 else None


def library_db_path_appdata(root: Path) -> Path:
    """Legacy: return a database path inside the central AppData Libraries folder."""
    root = root.resolve()
    if root == default_library().resolve():
        return library_database_root() / "default.sqlite3"
    label = re.sub(r"[^A-Za-z0-9._-]+", "-", root.name).strip("-") or "photo-library"
    digest = hashlib.sha256(str(root).casefold().encode("utf-8")).hexdigest()[:12]
    return library_database_root() / f"{label}-{digest}.sqlite3"


def associate_db_path(root: Path, db_path: Path) -> None:
    """Record that `root` uses `db_path`, so renaming root doesn't lose the database."""
    config = _load_db_mappings()
    config[str(root.resolve()).casefold()] = str(db_path.resolve())
    _save_db_mappings(config)


def _load_db_mappings() -> dict[str, str]:
    raw, _damaged = read_json_object(library_state_file())
    return dict((raw or {}).get("db_mappings", {}))


def _save_db_mappings(mappings: dict[str, str]) -> None:
    target = library_state_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = _read_state()
    raw["db_mappings"] = mappings
    write_json_atomically(target, raw)


def load_all_known_libraries() -> list[dict[str, object]]:
    """Return every library ever recorded, including ones whose folders no longer exist."""
    try:
        value = read_json_object(library_state_file())[0]
        if isinstance(value, dict):
            current_raw = str(value.get("current_root") or value.get("root") or "")
            try:
                current = str(Path(current_raw).resolve()).casefold() if current_raw else ""
            except OSError:
                current = current_raw.casefold() if current_raw else ""
            libraries = value.get("libraries", [])
            if not isinstance(libraries, list):
                libraries = []
            seen: set[str] = set()
            result: list[dict[str, object]] = []
            for item in libraries:
                if not isinstance(item, str) or not item.strip():
                    continue
                try:
                    resolved = str(Path(item).resolve())
                except OSError:
                    resolved = item
                key = resolved.casefold()
                if key in seen:
                    continue
                seen.add(key)
                accessible = Path(item).is_dir()
                result.append({
                    "path": resolved,
                    "label": Path(resolved).name or resolved,
                    "accessible": accessible,
                    "is_current": key == current if current else False,
                })
            return result
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return []


def has_chosen_library() -> bool:
    """Whether anyone has picked a library yet, reachable or not.

    Until they have, the startup root is only a guess (the Pictures folder,
    or the home folder when there is none), and nothing may scan it or put
    a `.LensLedger` folder in it.
    """
    value, damaged = read_json_object(library_state_file())
    if damaged:
        # Something was recorded, so this is not a first run.
        return True
    if not isinstance(value, dict):
        return False
    if str(value.get("current_root") or value.get("root") or "").strip():
        return True
    libraries = value.get("libraries", [])
    return isinstance(libraries, list) and any(isinstance(item, str) and item.strip() for item in libraries)


def load_library_config() -> dict[str, object]:
    try:
        value = read_json_object(library_state_file())[0]
        if isinstance(value, dict):
            current = str(value.get("current_root") or value.get("root") or "")
            libraries = value.get("libraries", [])
            if not isinstance(libraries, list):
                libraries = []
            normalized = []
            for item in libraries:
                if not isinstance(item, str) or not item.strip():
                    continue
                candidate = Path(item)
                if candidate.is_dir():
                    normalized.append(str(candidate.resolve()))
            if current and Path(current).is_dir() and str(Path(current).resolve()) not in normalized:
                normalized.insert(0, str(Path(current).resolve()))
            return {"current_root": current, "libraries": normalized}
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return {"current_root": "", "libraries": []}


def load_library_state() -> Path:
    """Resolve the library to open at startup.

    Falls back through the recently-known libraries list before giving up
    and pointing at the OS Pictures folder -- a `current_root` that no
    longer exists (a deleted removable drive, a cleaned-up temp folder)
    should never silently swap the user's real library for an empty
    default with no indication anything changed.
    """
    config = load_library_config()
    value = config.get("current_root", "")
    if value:
        root = Path(str(value)).resolve()
        if root.is_dir():
            return root
    for candidate in config.get("libraries", []):
        root = Path(str(candidate)).resolve()
        if root.is_dir():
            return root
    return default_library().resolve()


def _read_state() -> dict[str, object]:
    """The whole library-state file, or an empty dict when missing or unreadable."""
    raw, _damaged = read_json_object(library_state_file())
    return raw or {}


def _recorded_libraries(state: dict[str, object]) -> list[str]:
    """Every library path in the state file, including folders that are offline.

    `load_library_config` drops folders that are not there right now, which is
    right for deciding what to open but wrong for deciding what to write back:
    an unplugged drive's library must still be on the list when it returns.
    """
    value = state.get("libraries", [])
    if not isinstance(value, list):
        return []
    recorded: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            continue
        try:
            recorded.append(str(Path(item).resolve()))
        except OSError:
            recorded.append(item)
    return recorded


def _write_state(state: dict[str, object]) -> None:
    target = library_state_file()
    if read_json_object(target)[1]:
        # Kept, so that what it recorded can still be recovered by hand.
        target.replace(target.with_suffix(".damaged"))
    target.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomically(library_state_file(), state)


def save_library_state(root: Path) -> None:
    """Make `root` the current library and move it to the front of the list.

    Everything else in the file is kept: the database location recorded for each
    library, and libraries whose folders are not reachable at the moment.
    """
    state = _read_state()
    root_text = str(root.resolve())
    libraries = [item for item in _recorded_libraries(state) if item.casefold() != root_text.casefold()]
    libraries.insert(0, root_text)
    state["current_root"] = root_text
    state["libraries"] = libraries
    _write_state(state)


def forget_library(path: Path) -> None:
    """Drop `path` from the list of known libraries, leaving every other entry as it was."""
    state = _read_state()
    target = str(path.resolve()).casefold()
    state["libraries"] = [item for item in _recorded_libraries(state) if item.casefold() != target]
    _write_state(state)


def move_library_record(old_root: Path, new_root: Path) -> None:
    """Point the list of known libraries (and the current one) at `new_root` instead of `old_root`."""
    state = _read_state()
    old_text = str(old_root.resolve()).casefold()
    new_text = str(new_root.resolve())
    libraries = [new_text if item.casefold() == old_text else item for item in _recorded_libraries(state)]
    if new_text not in libraries:
        libraries.insert(0, new_text)
    current = str(state.get("current_root") or state.get("root") or "")
    try:
        current_matches = bool(current) and str(Path(current).resolve()).casefold() == old_text
    except OSError:
        current_matches = False
    if current_matches:
        current = new_text
    state["current_root"] = current
    state["libraries"] = libraries
    _write_state(state)


def suggested_library_roots() -> list[dict[str, str]]:
    candidates: list[tuple[str, Path]] = [
        ("Pictures", Path.home() / "Pictures"),
        ("Dropbox Photos", Path.home() / "Dropbox" / "Photos"),
        ("Dropbox Camera Uploads", Path.home() / "Dropbox" / "Camera Uploads"),
    ]
    for variable, label in (("OneDrive", "OneDrive Pictures"), ("Dropbox", "Dropbox Photos")):
        value = os.environ.get(variable, "").strip()
        if value:
            candidates.append((label, Path(value) / "Pictures" if variable == "OneDrive" else Path(value) / "Photos"))
    if sys.platform == "win32":
        for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
            root = Path(f"{letter}:\\")
            try:
                if root.is_dir() and ctypes.windll.kernel32.GetDriveTypeW(str(root)) == 2:
                    candidates.append((f"Removable drive {letter}:", root))
            except (AttributeError, OSError):
                pass
    elif sys.platform == "linux":
        for mount_dir in [Path("/media") / os.getlogin(), Path("/run/media") / os.getlogin(), Path("/mnt")]:
            try:
                if mount_dir.is_dir():
                    for child in mount_dir.iterdir():
                        if child.is_dir():
                            candidates.append((f"Mount: {child.name}", child))
            except OSError:
                pass
    elif sys.platform == "darwin":
        volumes = Path("/Volumes")
        try:
            if volumes.is_dir():
                for child in volumes.iterdir():
                    if child.is_dir() and child.name != "Macintosh HD":
                        candidates.append((f"Volume: {child.name}", child))
        except OSError:
            pass
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for label, path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        key = str(resolved).casefold()
        if resolved.is_dir() and key not in seen:
            result.append({"label": label, "path": str(resolved)})
            seen.add(key)
    return result


def choose_library_folder() -> str:
    if sys.platform == "win32":
        return _choose_folder_windows()
    if sys.platform == "darwin":
        return _choose_folder_macos()
    return _choose_folder_linux()


def _choose_folder_windows() -> str:
    script = """
Add-Type -AssemblyName System.Windows.Forms
Add-Type -Name FgW -Namespace Util -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);'
$f = New-Object System.Windows.Forms.Form
$f.TopMost = $true
$f.ShowInTaskbar = $false
$f.WindowState = 'Minimized'
$f.Show()
[Util.FgW]::SetForegroundWindow($f.Handle) | Out-Null
$d = New-Object System.Windows.Forms.FolderBrowserDialog
$d.Description = 'Choose a photo library folder'
$d.UseDescriptionForTitle = $true
if ($d.ShowDialog($f) -eq [System.Windows.Forms.DialogResult]::OK) {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    Write-Output $d.SelectedPath
}
$f.Dispose()
"""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-STA", "-Command", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=600, check=False,
    )
    if result.returncode:
        raise ValueError((result.stderr or "The folder chooser could not open").strip())
    return result.stdout.strip()


def _choose_folder_macos() -> str:
    result = subprocess.run(
        ["osascript", "-e", 'POSIX path of (choose folder with prompt "Choose a photo library folder")'],
        capture_output=True, text=True, timeout=600, check=False,
    )
    if result.returncode:
        return ""
    return result.stdout.strip().rstrip("/")


def _choose_folder_linux() -> str:
    for cmd, args in [
        ("zenity", ["zenity", "--file-selection", "--directory", "--title=Choose a photo library folder"]),
        ("kdialog", ["kdialog", "--getexistingdirectory", str(Path.home()), "--title", "Choose a photo library folder"]),
    ]:
        if shutil.which(cmd):
            result = subprocess.run(args, capture_output=True, text=True, timeout=600, check=False)
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
            return ""
    raise ValueError("No folder picker available — install zenity or kdialog")


def choose_file(title: str = "Choose a file", filter_label: str = "All files", filter_ext: str = "*") -> str:
    if sys.platform == "win32":
        return _choose_file_windows(title, filter_label, filter_ext)
    if sys.platform == "darwin":
        return _choose_file_macos(title, filter_ext)
    return _choose_file_linux(title, filter_ext)


def _choose_file_windows(title: str, filter_label: str, filter_ext: str) -> str:
    win_filter = f"{filter_label} (*.{filter_ext})|*.{filter_ext}" if filter_ext != "*" else "All files (*.*)|*.*"
    script = f"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -Name FgW -Namespace Util -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);'
$f = New-Object System.Windows.Forms.Form
$f.TopMost = $true
$f.ShowInTaskbar = $false
$f.WindowState = 'Minimized'
$f.Show()
[Util.FgW]::SetForegroundWindow($f.Handle) | Out-Null
$d = New-Object System.Windows.Forms.OpenFileDialog
$d.Title = '{title}'
$d.Filter = '{win_filter}'
if ($d.ShowDialog($f) -eq [System.Windows.Forms.DialogResult]::OK) {{
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    Write-Output $d.FileName
}}
$f.Dispose()
"""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-STA", "-Command", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=600, check=False,
    )
    if result.returncode:
        raise ValueError((result.stderr or "The file chooser could not open").strip())
    return result.stdout.strip()


def _choose_file_macos(title: str, filter_ext: str) -> str:
    type_clause = f' of type {{"{filter_ext}"}}' if filter_ext != "*" else ""
    script = f'POSIX path of (choose file with prompt "{title}"{type_clause})'
    result = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True, text=True, timeout=600, check=False,
    )
    if result.returncode:
        return ""
    return result.stdout.strip()


def _choose_file_linux(title: str, filter_ext: str) -> str:
    file_filter = f"*.{filter_ext}" if filter_ext != "*" else "*"
    for cmd, args in [
        ("zenity", ["zenity", "--file-selection", f"--title={title}", f"--file-filter={file_filter}"]),
        ("kdialog", ["kdialog", "--getopenfilename", str(Path.home()), file_filter, "--title", title]),
    ]:
        if shutil.which(cmd):
            result = subprocess.run(args, capture_output=True, text=True, timeout=600, check=False)
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
            return ""
    raise ValueError("No file picker available — install zenity or kdialog")
