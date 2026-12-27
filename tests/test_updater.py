import isolated_data  # noqa: F401
import hashlib
import http.client
import io
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
import urllib.error
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import lensledger_updater as updater
from photo_index import scan_library


def make_release_tree(root: Path, version: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name in updater.REQUIRED_FILES:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("placeholder\n", encoding="utf-8")
    (root / "src" / "product.py").write_text(f'APP_VERSION = "{version}"\n', encoding="utf-8")
    return root


class UpdaterTests(unittest.TestCase):
    def test_latest_release_selects_versioned_zip_and_digest(self):
        payload = {
            "tag_name": "v0.20.0",
            "name": "LensLedger v0.20.0",
            "html_url": "https://example.test/releases/v0.20.0",
            "assets": [{
                "name": "LensLedger-v0.20.0.zip",
                "url": "https://api.example.test/assets/20",
                "size": 42,
                "digest": "sha256:" + "a" * 64,
            }],
        }

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                self.close()

        class Opener:
            def open(self, *_args, **_kwargs):
                return Response(json.dumps(payload).encode("utf-8"))

        with patch.object(updater, "_opener", return_value=Opener()):
            release = updater.latest_release(token="test")
        self.assertEqual(release.version, "0.20.0")
        self.assertEqual(release.asset_name, "LensLedger-v0.20.0.zip")
        self.assertEqual(release.digest, "sha256:" + "a" * 64)

    def test_version_check_reports_only_newer_semantic_versions(self):
        release = updater.ReleaseInfo(
            version="0.20.0", tag="v0.20.0", name="LensLedger v0.20.0",
            page_url="https://example.test/release", asset_api_url="https://example.test/asset",
            asset_name="LensLedger-v0.20.0.zip", asset_size=10, digest="sha256:" + "0" * 64,
        )
        with patch.object(updater, "latest_release", return_value=release), \
             patch.object(updater, "release_changelog", return_value={"releases": [], "truncated": False}):
            self.assertTrue(updater.check_for_update("0.19.0", token="test")["available"])
            self.assertFalse(updater.check_for_update("0.20.0", token="test")["available"])
        with self.assertRaises(updater.UpdateError):
            updater.version_tuple("0.20")

    def test_download_requires_matching_digest_and_size(self):
        content = b"verified release bytes"
        release = updater.ReleaseInfo(
            version="0.20.0", tag="v0.20.0", name="LensLedger v0.20.0",
            page_url="https://example.test/release", asset_api_url="https://example.test/asset",
            asset_name="LensLedger-v0.20.0.zip", asset_size=len(content),
            digest="sha256:" + hashlib.sha256(content).hexdigest(),
        )

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                self.close()

        class Opener:
            def open(self, *_args, **_kwargs):
                return Response(content)

        with tempfile.TemporaryDirectory() as directory, patch.object(updater, "_opener", return_value=Opener()):
            destination = Path(directory) / release.asset_name
            updater._download_release(release, destination, "token")
            self.assertEqual(destination.read_bytes(), content)
            bad = updater.ReleaseInfo(**{**release.__dict__, "digest": "sha256:" + "f" * 64})
            with self.assertRaises(updater.UpdateError):
                updater._download_release(bad, destination, "token")

    def test_zip_traversal_and_git_working_copies_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "unsafe.zip"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("../outside.txt", "no")
            with self.assertRaises(updater.UpdateError):
                updater._extract_release(archive, root / "expanded")
            release = make_release_tree(root / "release", "0.20.0")
            (release / ".git").mkdir()
            with self.assertRaises(updater.UpdateError):
                updater.validate_release_tree(release)

    def test_managed_install_replaces_cleanly_and_keeps_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = make_release_tree(root / "release", "0.20.0")
            target = make_release_tree(root / "Programs" / "LensLedger", "0.19.0")
            (target / updater.MARKER_NAME).write_text(json.dumps({
                "managed_by": "LensLedger updater", "version": "0.19.0",
            }), encoding="utf-8")
            result = updater.install_tree(source, target)
            self.assertEqual(updater.read_tree_version(target), "0.20.0")
            self.assertTrue(updater.is_managed_install(target))
            rollback = Path(result["rollback_root"])
            self.assertTrue(rollback.is_dir())
            self.assertEqual(updater.read_tree_version(rollback), "0.19.0")

    def make_rollback(self, target, version, age_seconds=0):
        """A previous installation sitting beside the current one."""
        import os
        import time

        path = target.parent / f"{target.name}.previous-{version}-20260101-000000"
        make_release_tree(path, version)
        (path / updater.MARKER_NAME).write_text(json.dumps({
            "managed_by": "LensLedger updater", "version": version,
        }), encoding="utf-8")
        if age_seconds:
            when = time.time() - age_seconds
            os.utime(path, (when, when))
        return path

    def test_old_installations_are_cleared_after_an_update(self):
        """Each one is a whole installation; nothing was ever removing them."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_release_tree(root / "Programs" / "LensLedger", "0.19.0")
            (target / updater.MARKER_NAME).write_text(json.dumps({
                "managed_by": "LensLedger updater", "version": "0.19.0",
            }), encoding="utf-8")
            oldest = self.make_rollback(target, "0.16.0", age_seconds=9000)
            middle = self.make_rollback(target, "0.17.0", age_seconds=6000)
            newest = self.make_rollback(target, "0.18.0", age_seconds=3000)

            source = make_release_tree(root / "release", "0.20.0")
            result = updater.install_tree(source, target)

            # The copy this update just made counts toward the limit, so two
            # survive in total: the one from 0.19.0 and the next newest.
            self.assertTrue(Path(result["rollback_root"]).is_dir(),
                            "the copy this update just made must survive")
            self.assertTrue(newest.exists(), "the next newest must survive")
            self.assertFalse(middle.exists())
            self.assertFalse(oldest.exists(), "the oldest copies should go first")
            self.assertEqual(sorted(result["pruned_rollbacks"]),
                             sorted([middle.name, oldest.name]))
            self.assertEqual(len(updater.rollback_copies(target)),
                             updater.ROLLBACK_COPIES_KEPT)

    def test_pruning_leaves_anything_that_is_not_a_lensledger_installation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_release_tree(root / "Programs" / "LensLedger", "0.19.0")
            (target / updater.MARKER_NAME).write_text(json.dumps({
                "managed_by": "LensLedger updater", "version": "0.19.0",
            }), encoding="utf-8")

            # Same name shape, but no marker: not ours, so not ours to delete.
            impostor = target.parent / f"{target.name}.previous-notes-20260101-000000"
            impostor.mkdir()
            (impostor / "important.txt").write_text("keep me", encoding="utf-8")

            updater.prune_rollback_copies(target, keep=0)

            self.assertTrue(impostor.is_dir())
            self.assertEqual((impostor / "important.txt").read_text(encoding="utf-8"), "keep me")

    def test_pruning_never_touches_the_installation_in_use(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_release_tree(root / "Programs" / "LensLedger", "0.19.0")
            (target / updater.MARKER_NAME).write_text(json.dumps({
                "managed_by": "LensLedger updater", "version": "0.19.0",
            }), encoding="utf-8")
            self.make_rollback(target, "0.18.0")

            updater.prune_rollback_copies(target, keep=0)

            self.assertTrue(target.is_dir())
            self.assertEqual(updater.read_tree_version(target), "0.19.0")

    def test_rollback_copies_are_listed_newest_first(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = make_release_tree(root / "Programs" / "LensLedger", "0.19.0")
            (target / updater.MARKER_NAME).write_text(json.dumps({
                "managed_by": "LensLedger updater", "version": "0.19.0",
            }), encoding="utf-8")
            self.make_rollback(target, "0.16.0", age_seconds=9000)
            self.make_rollback(target, "0.18.0", age_seconds=3000)

            listed = [path.name for path in updater.rollback_copies(target)]

            self.assertEqual(len(listed), 2)
            self.assertIn("0.18.0", listed[0])
            self.assertIn("0.16.0", listed[1])

    def test_unmanaged_existing_target_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = make_release_tree(root / "release", "0.20.0")
            target = make_release_tree(root / "Programs" / "LensLedger", "0.19.0")
            sentinel = target / "user-file.txt"
            sentinel.write_text("keep", encoding="utf-8")
            with self.assertRaises(updater.UpdateError):
                updater.install_tree(source, target)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")
            self.assertEqual(updater.read_tree_version(target), "0.19.0")

    def test_legacy_launcher_handoff_preserves_original_and_can_be_refreshed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "runtime"
            managed = make_release_tree(root / "Programs" / "LensLedger", "0.20.0")
            (managed / updater.MARKER_NAME).write_text(json.dumps({
                "managed_by": "LensLedger updater", "version": "0.20.0",
            }), encoding="utf-8")
            legacy = root / "legacy-install"
            legacy.mkdir()
            (legacy / "photo_search.py").write_text("legacy app\n", encoding="utf-8")
            original = "@echo off\npython photo_search.py\n"
            start = legacy / "Start LensLedger.cmd"
            start.write_text(original, encoding="utf-8")

            with patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": str(runtime)}):
                result = updater.handoff_legacy_launcher(legacy, managed)
                self.assertEqual(result["status"], "handed_off")
                self.assertEqual(
                    (legacy / "Start LensLedger.pre-managed.cmd").read_text(encoding="utf-8"),
                    original,
                )
                handoff = start.read_text(encoding="utf-8")
                self.assertIn(updater.LEGACY_LAUNCHER_MARKER, handoff)
                self.assertIn(str(managed.resolve() / "Start LensLedger.cmd"), handoff)
                self.assertNotIn("python photo_search.py", handoff)

                start.write_text(original, encoding="utf-8")
                refreshed = updater.refresh_legacy_launcher_handoffs(managed)
                self.assertEqual(refreshed[0]["status"], "handed_off")
                self.assertEqual(
                    (legacy / "Start LensLedger.pre-managed.cmd").read_text(encoding="utf-8"),
                    original,
                )
                self.assertIn(updater.LEGACY_LAUNCHER_MARKER, start.read_text(encoding="utf-8"))

    def test_legacy_catalog_is_backed_up_migrated_and_registered(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "runtime"
            library = root / "photos"
            legacy = root / "legacy-install"
            library.mkdir()
            legacy.mkdir()
            Image.new("RGB", (8, 6), (10, 20, 30)).save(library / "one.jpg")
            Image.new("RGB", (8, 6), (40, 50, 60)).save(library / "two.jpg")
            database = legacy / "photo-index.sqlite3"
            self.assertEqual(scan_library(library, database), 0)
            face_data = legacy / "Face Data"
            face_data.mkdir()
            (face_data / "profile.bin").write_bytes(b"profile")
            review_bin = legacy / "Review Bin"
            review_bin.mkdir()
            shutil.copy2(library / "one.jpg", review_bin / "one.jpg")
            metadata_backups = legacy / "Metadata Backups"
            metadata_backups.mkdir()
            shutil.copy2(library / "two.jpg", metadata_backups / "two.jpg")
            with closing(sqlite3.connect(database)) as con:
                asset_id = con.execute(
                    "SELECT id FROM assets WHERE filename = ?", ("one.jpg",)
                ).fetchone()[0]
                con.execute(
                    "UPDATE assets SET path = ?, in_review_bin = 1 WHERE id = ?",
                    (str(review_bin / "one.jpg"), asset_id),
                )
                con.execute(
                    "INSERT INTO review_bin "
                    "(asset_id, original_path, original_relative_path, review_path, moved_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (asset_id, str(library / "one.jpg"), "one.jpg", str(review_bin / "one.jpg"), "2026-08-09T12:00:00Z"),
                )
                con.execute(
                    "INSERT INTO metadata_publications "
                    "(asset_id, relative_path, backup_path, before_json, after_json, published_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (asset_id, "one.jpg", str(metadata_backups / "two.jpg"), "{}", "{}", "2026-08-09T12:00:00Z"),
                )
                con.commit()
            before = hashlib.sha256(database.read_bytes()).hexdigest()
            install_root = Path(__file__).resolve().parents[1]

            with patch.dict(os.environ, {"LENSLEDGER_DATA_DIR": str(runtime)}):
                result = updater.migrate_legacy_data(legacy, install_root)

            migrated = Path(result["database"])
            self.assertTrue(migrated.is_file())
            con = sqlite3.connect(migrated)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM assets").fetchone()[0], 2)
            self.assertEqual(con.execute("PRAGMA quick_check").fetchone()[0], "ok")
            migrated_asset_path = Path(con.execute(
                "SELECT path FROM assets WHERE in_review_bin = 1"
            ).fetchone()[0])
            migrated_review_path = Path(con.execute(
                "SELECT review_path FROM review_bin WHERE asset_id = ?", (asset_id,)
            ).fetchone()[0])
            migrated_backup_path = Path(con.execute(
                "SELECT backup_path FROM metadata_publications WHERE asset_id = ?", (asset_id,)
            ).fetchone()[0])
            con.close()
            state = json.loads((runtime / "library-state.json").read_text(encoding="utf-8"))
            self.assertEqual(Path(state["current_root"]), library.resolve())
            self.assertEqual((runtime / "Face Data" / "profile.bin").read_bytes(), b"profile")
            self.assertTrue(os.path.samefile(migrated_asset_path, runtime / "Review Bin" / "one.jpg"))
            self.assertTrue(os.path.samefile(migrated_review_path, runtime / "Review Bin" / "one.jpg"))
            self.assertTrue(os.path.samefile(migrated_backup_path, runtime / "Metadata Backups" / "two.jpg"))
            self.assertTrue(migrated_asset_path.is_file())
            self.assertTrue(migrated_backup_path.is_file())
            self.assertEqual(hashlib.sha256(database.read_bytes()).hexdigest(), before)

    def test_restart_source_waits_for_the_old_process_then_relaunches_with_no_file_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            calls = []
            with patch.object(updater, "wait_for_process", lambda pid: calls.append(("wait", pid))), \
                 patch.object(
                     updater, "launch_lensledger",
                     lambda install_root, old_window_pid=None: calls.append(("launch", install_root, old_window_pid)),
                 ), \
                 patch(
                     "sys.argv",
                     ["lensledger_updater.py", "restart-source", "--current-root", str(root),
                      "--wait-pid", "4242", "--old-window-pid", "777"],
                 ):
                self.assertEqual(updater.main(), 0)
            self.assertEqual(calls, [("wait", 4242), ("launch", root.resolve(), 777)])

    def _run_install_latest(self, marker, install_result):
        launched = []
        with patch.object(updater, "install_latest", install_result), \
             patch.object(updater, "launch_lensledger", lambda *a, **k: launched.append(a)), \
             patch(
                 "sys.argv",
                 ["lensledger_updater.py", "install-latest", "--current-root", str(marker.parent),
                  "--current", "1.0.0", "--wait-pid", "4242", "--no-launch",
                  "--restart-marker", str(marker)],
             ):
            code = updater.main()
        return code, launched

    def test_install_latest_releases_the_launcher_marker_when_it_finishes(self):
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / "restart.pending"
            marker.write_text("installing", encoding="utf-8")
            code, launched = self._run_install_latest(marker, lambda *a, **k: {"installed": True})
            self.assertEqual(code, 0)
            self.assertFalse(marker.exists())
            self.assertEqual(launched, [])

    def test_failed_install_releases_the_marker_and_leaves_the_relaunch_to_the_launcher(self):
        def fails(*a, **k):
            raise updater.UpdateError("download failed")

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "src").mkdir()
            (root / "src" / "photo_search.py").write_text("", encoding="utf-8")
            marker = root / "restart.pending"
            marker.write_text("installing", encoding="utf-8")
            code, launched = self._run_install_latest(marker, fails)
            self.assertEqual(code, 1)
            self.assertFalse(marker.exists())
            self.assertEqual(launched, [], "the launcher window restarts the previous copy itself")

    def test_close_old_launcher_window_only_shells_out_for_a_positive_pid_on_windows(self):
        with patch.object(updater.os, "name", "nt"), patch.object(updater.subprocess, "run") as mocked_run:
            updater.close_old_launcher_window(0)
            updater.close_old_launcher_window(-5)
            mocked_run.assert_not_called()
        with patch.object(updater.os, "name", "posix"), patch.object(updater.subprocess, "run") as mocked_run:
            updater.close_old_launcher_window(4242)
            mocked_run.assert_not_called()

    def test_close_old_launcher_window_targets_the_exact_pid_and_launcher_script(self):
        with patch.object(updater.os, "name", "nt"), patch.object(updater.subprocess, "run") as mocked_run:
            updater.close_old_launcher_window(4242)
        mocked_run.assert_called_once()
        command = mocked_run.call_args.args[0]
        script = command[command.index("-Command") + 1]
        self.assertIn("4242", script)
        self.assertIn("Start LensLedger.cmd", script)
        self.assertIn("cmd.exe", script)

    def test_close_old_launcher_window_spares_a_window_started_after_the_cutoff(self):
        """A restarted launcher can inherit the old window's PID; it must not be closed."""
        import datetime as dt
        with patch.object(updater.os, "name", "nt"), patch.object(updater.subprocess, "run") as mocked_run:
            updater.close_old_launcher_window(4242, started_before=dt.datetime(2026, 9, 26, 18, 32, 45, 123456))
        command = mocked_run.call_args.args[0]
        script = command[command.index("-Command") + 1]
        self.assertIn("CreationDate -lt", script)
        self.assertIn("2026-09-26T18:32:45.123456", script)

    def test_launch_lensledger_only_closes_windows_older_than_the_new_launch(self):
        seen = {}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(updater.os, "name", "nt"), \
                 patch.object(updater, "_restart_in_terminal_tab", return_value=False), \
                 patch.object(updater.subprocess, "Popen"), \
                 patch.object(updater, "wait_for_process", lambda pid, timeout_seconds=180: None), \
                 patch.object(updater, "close_old_launcher_window",
                              lambda pid, started_before=None: seen.update(pid=pid, cutoff=started_before)):
                updater.launch_lensledger(root, old_window_pid=777)
        self.assertEqual(seen["pid"], 777)
        self.assertIsNotNone(seen["cutoff"], "the close must be limited to windows older than the launch")

    def test_launch_lensledger_starts_the_new_copy_before_closing_the_old_window(self):
        order = []
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(updater.os, "name", "nt"), \
                 patch.object(updater, "_restart_in_terminal_tab", return_value=False), \
                 patch.object(updater.subprocess, "Popen", lambda *a, **k: order.append("launch")), \
                 patch.object(updater, "wait_for_process",
                              lambda pid, timeout_seconds=180: order.append(("wait", pid))), \
                 patch.object(updater, "close_old_launcher_window", lambda pid, **kw: order.append(("close", pid))):
                updater.launch_lensledger(root, old_window_pid=777)
        self.assertEqual(order, ["launch", ("wait", 777), ("close", 777)],
                         "the old window gets to close itself before anything forces it")

    def test_launch_lensledger_still_closes_an_old_window_that_does_not_exit(self):
        closed = []

        def never_exits(pid, timeout_seconds=180):
            raise updater.UpdateError("still open")

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(updater.os, "name", "nt"), \
                 patch.object(updater, "_restart_in_terminal_tab", return_value=False), \
                 patch.object(updater.subprocess, "Popen"), \
                 patch.object(updater, "wait_for_process", never_exits), \
                 patch.object(updater, "close_old_launcher_window", lambda pid, **kw: closed.append(pid)):
                updater.launch_lensledger(root, old_window_pid=777)
        self.assertEqual(closed, [777])

    def test_launch_lensledger_skips_closing_when_no_old_window_pid_is_given(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(updater.os, "name", "nt"), \
                 patch.object(updater, "_restart_in_terminal_tab", return_value=False), \
                 patch.object(updater.subprocess, "Popen") as mocked_popen, \
                 patch.object(updater, "close_old_launcher_window") as mocked_close:
                updater.launch_lensledger(root)
        mocked_popen.assert_called_once()
        mocked_close.assert_not_called()


def _git(args, cwd):
    import subprocess
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)


def _write_version(root: Path, version: str) -> None:
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "src" / "product.py").write_text(
        f'APP_VERSION = "{version}"\n', encoding="utf-8")


@unittest.skipUnless(updater.git_available(), "git is not installed")
class GitUpdateTests(unittest.TestCase):
    """A source checkout can now update itself. It could not before, which made
    a git install the one shape with no in-app update path."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.origin = base / "origin"
        self.origin.mkdir()
        _git(["init", "--bare", "--initial-branch=main"], self.origin)

        seed = base / "seed"
        _write_version(seed, "0.9.0")
        _git(["init", "--initial-branch=main"], seed)
        _git(["add", "-A"], seed)
        _git(["-c", "user.email=t@t", "-c", "user.name=T", "commit", "-m", "v0.9.0"], seed)
        _git(["tag", "v0.9.0"], seed)
        _write_version(seed, "0.9.1")
        _git(["add", "-A"], seed)
        _git(["-c", "user.email=t@t", "-c", "user.name=T", "commit", "-m", "v0.9.1"], seed)
        _git(["tag", "v0.9.1"], seed)
        _git(["remote", "add", "origin", str(self.origin)], seed)
        _git(["push", "--quiet", "origin", "main", "--tags"], seed)

        self.clone = base / "clone"
        _git(["clone", "--quiet", str(self.origin), str(self.clone)], base)
        _git(["-c", "advice.detachedHead=false", "checkout", "v0.9.0"], self.clone)

    def tearDown(self):
        self.temp.cleanup()

    def test_updates_to_the_newest_release_tag(self):
        result = updater.git_update(self.clone)
        self.assertTrue(result["changed"])
        self.assertEqual(result["previous_version"], "0.9.0")
        self.assertEqual(result["new_version"], "0.9.1")
        self.assertEqual(result["target"], "v0.9.1")
        self.assertEqual(updater.read_tree_version(self.clone), "0.9.1")

    def test_already_current_does_not_check_anything_out(self):
        updater.git_update(self.clone)
        head_before = _git(["rev-parse", "HEAD"], self.clone).stdout.strip()
        result = updater.git_update(self.clone)
        self.assertFalse(result["changed"])
        self.assertEqual(_git(["rev-parse", "HEAD"], self.clone).stdout.strip(), head_before)

    def test_updates_after_the_release_tags_were_replaced(self):
        """A rewritten history gives every tag a new commit."""
        seed = Path(self.temp.name) / "rewritten"
        identity = ["-c", "user.email=t@t", "-c", "user.name=T"]
        _write_version(seed, "0.9.0")
        _git(["init", "--initial-branch=main"], seed)
        for version in ("0.9.0", "0.9.1", "0.9.2"):
            _write_version(seed, version)
            _git(["add", "-A"], seed)
            _git([*identity, "commit", "-m", f"rewritten {version}"], seed)
            _git(["tag", f"v{version}"], seed)
        _git(["remote", "add", "origin", str(self.origin)], seed)
        pushed = _git(["push", "--force", "origin", "main", "--tags"], seed)
        self.assertEqual(pushed.returncode, 0, pushed.stderr)

        result = updater.git_update(self.clone)
        self.assertEqual(result["new_version"], "0.9.2")
        self.assertEqual(
            _git(["rev-parse", "v0.9.0"], self.clone).stdout,
            _git(["rev-parse", "v0.9.0"], seed).stdout)

    def test_tags_are_ordered_by_version_not_text(self):
        _git(["tag", "v0.9.10"], self.clone)
        _git(["tag", "v0.9.9"], self.clone)
        self.assertEqual(updater._latest_release_tag(self.clone), "v0.9.10")

    def test_refuses_when_tracked_files_are_edited(self):
        (self.clone / "src" / "product.py").write_text('APP_VERSION = "9.9.9"\n',
                                                       encoding="utf-8")
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.git_update(self.clone)
        self.assertIn("local", str(ctx.exception).lower())

    def test_untracked_files_do_not_block_an_update(self):
        (self.clone / "notes.txt").write_text("mine", encoding="utf-8")
        result = updater.git_update(self.clone)
        self.assertTrue(result["changed"])
        self.assertTrue((self.clone / "notes.txt").is_file(), "must be left alone")

    def test_refuses_a_working_copy_with_unpushed_commits(self):
        _git(["checkout", "main"], self.clone)
        (self.clone / "extra.txt").write_text("wip", encoding="utf-8")
        _git(["add", "-A"], self.clone)
        _git(["-c", "user.email=t@t", "-c", "user.name=T", "commit", "-m", "wip"], self.clone)
        self.assertTrue(updater.is_dev_checkout(self.clone))
        with self.assertRaises(updater.UpdateError):
            updater.git_update(self.clone)

    def test_a_detached_release_checkout_is_not_a_dev_checkout(self):
        self.assertFalse(updater.is_dev_checkout(self.clone))

    def test_a_clean_branch_clone_is_not_a_dev_checkout(self):
        _git(["checkout", "main"], self.clone)
        self.assertFalse(updater.is_dev_checkout(self.clone))

    def test_refuses_a_directory_that_is_not_a_checkout(self):
        plain = Path(self.temp.name) / "plain"
        _write_version(plain, "0.9.0")
        with self.assertRaises(updater.UpdateError):
            updater.git_update(plain)


class ChangelogTests(unittest.TestCase):
    """Release notes shown above the update button (synthetic releases only)."""

    @staticmethod
    def entry(tag, body="", **extra):
        return {"tag_name": tag, "name": "LensLedger " + tag, "body": body,
                "html_url": "https://example.test/releases/" + tag, "draft": False,
                "prerelease": False, **extra}

    @staticmethod
    def opener_returning(payload):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                self.close()

        class Opener:
            requested = []

            def open(self, request, **_kwargs):
                Opener.requested.append(request.full_url)
                return Response(raw)

        return Opener()

    def test_parse_orders_newest_first_by_number_not_by_text(self):
        parsed = updater.parse_release_list([
            self.entry("v1.9.0"), self.entry("v1.10.2"), self.entry("v1.10.10"),
        ])
        self.assertEqual([item["version"] for item in parsed], ["1.10.10", "1.10.2", "1.9.0"])

    def test_parse_returns_version_title_notes_and_url(self):
        parsed = updater.parse_release_list([self.entry("v1.2.3", "## What changed\n\n- One thing.")])
        self.assertEqual(parsed, [{
            "version": "1.2.3", "title": "", "notes": "## What changed\n\n- One thing.",
            "url": "https://example.test/releases/v1.2.3",
        }])

    def test_parse_skips_drafts_prereleases_and_unversioned_tags(self):
        parsed = updater.parse_release_list([
            self.entry("v1.0.0"), self.entry("v1.1.0", draft=True),
            self.entry("v1.2.0", prerelease=True), self.entry("nightly"),
            "not a release", None, {"tag_name": ""},
        ])
        self.assertEqual([item["version"] for item in parsed], ["1.0.0"])

    def test_parse_drops_a_files_changed_section_and_everything_after_it(self):
        body = "## What changed\n\n- Kept.\n\n## Files changed\n\n- src/example.py\n\n## Verified\n\n- Later."
        parsed = updater.parse_release_list([self.entry("v1.0.0", body)])
        self.assertEqual(parsed[0]["notes"], "## What changed\n\n- Kept.")

    def test_parse_drops_verified_and_verification_sections(self):
        for heading in ("## Verified", "## Verification", "## verified"):
            with self.subTest(heading=heading):
                body = "## What changed\n\n- Kept.\n\n" + heading + "\n\n- 210 tests passing."
                parsed = updater.parse_release_list([self.entry("v1.0.0", body)])
                self.assertEqual(parsed[0]["notes"], "## What changed\n\n- Kept.")

    def test_parse_keeps_headings_that_only_start_like_a_cut_heading(self):
        body = "## What changed\n\n## Verifying imports\n\n- Kept."
        parsed = updater.parse_release_list([self.entry("v1.0.0", body)])
        self.assertEqual(parsed[0]["notes"], body)

    def test_parse_leaves_a_mid_body_h1_alone(self):
        body = "## What changed\n\n# Not a title\n\n- Kept."
        parsed = updater.parse_release_list([self.entry("v1.0.0", body)])
        self.assertEqual(parsed[0]["title"], "")
        self.assertEqual(parsed[0]["notes"], body)

    def test_parse_lifts_a_leading_title_and_normalises_line_endings(self):
        parsed = updater.parse_release_list([self.entry("v2.0.0", "# Faster scans\r\n\r\n- Quick.\r\n")])
        self.assertEqual(parsed[0]["title"], "Faster scans")
        self.assertEqual(parsed[0]["notes"], "- Quick.")

    def test_parse_does_not_mistake_a_section_heading_for_a_title(self):
        parsed = updater.parse_release_list([self.entry("v2.0.0", "## Why this release\n\nText.")])
        self.assertEqual(parsed[0]["title"], "")
        self.assertTrue(parsed[0]["notes"].startswith("## Why this release"))

    def test_parse_bounds_long_notes_and_titles(self):
        long_notes = "\n".join(f"- line {number}" for number in range(2000))
        parsed = updater.parse_release_list([self.entry("v1.0.0", "# " + "T" * 500 + "\n\n" + long_notes)])
        self.assertLessEqual(len(parsed[0]["title"]), updater.CHANGELOG_MAX_TITLE_CHARS)
        self.assertLessEqual(len(parsed[0]["notes"]), updater.CHANGELOG_MAX_NOTES_CHARS + 2)
        self.assertTrue(parsed[0]["notes"].endswith("…"))

    def test_parse_ignores_a_payload_that_is_not_a_list(self):
        self.assertEqual(updater.parse_release_list({"message": "Not Found"}), [])

    def test_changelog_keeps_only_releases_newer_than_the_running_version(self):
        payload = [self.entry(tag) for tag in ("v1.3.0", "v1.2.0", "v1.1.0", "v1.0.0")]
        opener = self.opener_returning(payload)
        with patch.object(updater, "_opener", return_value=opener):
            result = updater.release_changelog("1.1.0", token="test")
        self.assertEqual([item["version"] for item in result["releases"]], ["1.3.0", "1.2.0"])
        self.assertFalse(result["truncated"])
        self.assertIn("per_page=30", opener.requested[0])

    def test_changelog_is_empty_when_already_current(self):
        with patch.object(updater, "_opener", return_value=self.opener_returning([self.entry("v1.0.0")])):
            result = updater.release_changelog("1.0.0", token="test")
        self.assertEqual(result, {"releases": [], "truncated": False})

    def test_changelog_notes_a_full_page_of_newer_releases_as_truncated(self):
        payload = [self.entry(f"v2.{number}.0") for number in range(updater.CHANGELOG_PAGE_SIZE)]
        with patch.object(updater, "_opener", return_value=self.opener_returning(payload)):
            result = updater.release_changelog("1.0.0", token="test")
        self.assertEqual(len(result["releases"]), updater.CHANGELOG_PAGE_SIZE)
        self.assertTrue(result["truncated"])

    def test_changelog_full_page_reaching_the_running_version_is_not_truncated(self):
        payload = [self.entry(f"v1.{number}.0") for number in range(updater.CHANGELOG_PAGE_SIZE)]
        with patch.object(updater, "_opener", return_value=self.opener_returning(payload)):
            result = updater.release_changelog("1.10.0", token="test")
        self.assertFalse(result["truncated"])

    def test_changelog_failures_give_an_empty_list_instead_of_an_error(self):
        empty = {"releases": [], "truncated": False}

        class Failing:
            def __init__(self, error):
                self.error = error

            def open(self, *_args, **_kwargs):
                raise self.error

        failures = [
            Failing(urllib.error.HTTPError("https://example.test", 403, "rate limited", {}, None)),
            Failing(urllib.error.URLError("offline")),
            Failing(TimeoutError("slow")),
            Failing(http.client.IncompleteRead(b"par")),
        ]
        for opener in failures:
            with self.subTest(error=type(opener.error).__name__), \
                 patch.object(updater, "_opener", return_value=opener):
                self.assertEqual(updater.release_changelog("1.0.0", token="test"), empty)
        for garbage in (b"<html>not json</html>", b"{}", b"x" * (updater.CHANGELOG_MAX_RESPONSE_BYTES + 1)):
            with self.subTest(garbage=garbage[:12]), \
                 patch.object(updater, "_opener", return_value=self.opener_returning(garbage)):
                self.assertEqual(updater.release_changelog("1.0.0", token="test"), empty)

    def test_check_for_update_includes_the_changelog_only_when_an_update_exists(self):
        release = updater.ReleaseInfo(
            version="0.20.0", tag="v0.20.0", name="LensLedger v0.20.0",
            page_url="https://example.test/release", asset_api_url="https://example.test/asset",
            asset_name="LensLedger-v0.20.0.zip", asset_size=10, digest="sha256:" + "0" * 64,
        )
        changelog = {"releases": [{"version": "0.20.0", "title": "", "notes": "- Note.", "url": ""}],
                     "truncated": False}
        with patch.object(updater, "latest_release", return_value=release), \
             patch.object(updater, "release_changelog", return_value=changelog) as fetched:
            behind = updater.check_for_update("0.19.0", token="test")
            current = updater.check_for_update("0.20.0", token="test")
        self.assertEqual(behind["changelog"], changelog)
        self.assertEqual(current["changelog"], {"releases": [], "truncated": False})
        fetched.assert_called_once_with("0.19.0", "test")

    def test_an_update_is_still_offered_when_the_notes_cannot_be_fetched(self):
        release = updater.ReleaseInfo(
            version="0.20.0", tag="v0.20.0", name="LensLedger v0.20.0",
            page_url="https://example.test/release", asset_api_url="https://example.test/asset",
            asset_name="LensLedger-v0.20.0.zip", asset_size=10, digest="sha256:" + "0" * 64,
        )

        class Offline:
            def open(self, *_args, **_kwargs):
                raise urllib.error.URLError("offline")

        with patch.object(updater, "latest_release", return_value=release), \
             patch.object(updater, "_opener", return_value=Offline()):
            result = updater.check_for_update("0.19.0", token="test")
        self.assertTrue(result["available"])
        self.assertEqual(result["changelog"], {"releases": [], "truncated": False})

    def test_shared_changelog_files_are_part_of_the_release_zip_contract(self):
        self.assertIn("web/js/release-changelog.js", updater.REQUIRED_FILES)
        self.assertIn("web/js/release-changelog.css", updater.REQUIRED_FILES)


if __name__ == "__main__":
    unittest.main()
