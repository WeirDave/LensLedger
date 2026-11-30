"""Runs the real Start files, in a throwaway copy where the server and the
requirements check are stand-ins that only record how they were called.

The copy never touches port 5309: the line that stops an earlier server is
pointed at another port, so running the tests leaves a running LensLedger alone.
"""
import isolated_data  # noqa: F401
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOWS_START = "Start LensLedger.cmd"
MAC_START = "Start LensLedger.command"

STAND_IN_SERVER = """\
import pathlib, sys
log = pathlib.Path("ran.txt")
first = not log.exists()
with log.open("a") as handle:
    handle.write(" ".join(sys.argv[1:]) + "\\n")
sys.exit(75 if first and "--restart-once" in sys.argv else 0)
"""


def git_bash():
    """Git's own bash on Windows (a bare "bash" there can be WSL's)."""
    if os.name != "nt":
        return shutil.which("bash")
    git = shutil.which("git")
    if not git:
        return None
    # git.exe sits in <Git>\cmd, <Git>\bin or <Git>\mingw64\bin.
    for folder in Path(git).resolve().parents[1:3]:
        found = folder / "bin" / "bash.exe"
        if found.is_file():
            return str(found)
    return None


class ThrowawayCopy(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temp = Path(folder.name)
        self.app = self.temp / "app"
        (self.app / "src").mkdir(parents=True)
        (self.app / "src" / "photo_search.py").write_text(STAND_IN_SERVER)
        (self.app / "src" / "environment_check.py").write_text("")

    def copy_launcher(self, name, port_text, other_port_text):
        content = (ROOT / name).read_bytes()
        self.assertIn(port_text, content)
        target = self.app / name
        target.write_bytes(content.replace(port_text, other_port_text))
        return target

    def launches(self):
        log = self.app / "ran.txt"
        return log.read_text().splitlines() if log.exists() else []


@unittest.skipUnless(os.name == "nt", "cmd.exe is Windows only")
class WindowsStartInATabTests(ThrowawayCopy):
    def start(self, *arguments):
        shutil.copytree(ROOT / "tools", self.app / "tools", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("ExifTool", "__pycache__"))
        launcher = self.copy_launcher(WINDOWS_START, b"-LocalPort 5309", b"-LocalPort 1")
        environment = dict(os.environ, TEMP=str(self.temp), TMP=str(self.temp))
        return subprocess.run(
            ["cmd.exe", "/c", str(launcher), *arguments], env=environment,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)

    def test_the_tab_claims_the_launch_and_runs_the_server(self):
        result = self.start("--in-tab", "--handoff", "abc")
        self.assertEqual(self.launches(), ["--in-tab --handoff abc"], result.stdout + result.stderr)
        self.assertTrue((self.temp / "lensledger-tab-abc.claim").is_file())

    def test_a_tab_that_arrives_late_closes_without_running_anything(self):
        (self.temp / "lensledger-tab-abc.claim").write_text("")
        result = self.start("--in-tab", "--handoff", "abc")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.launches(), [])

    def test_a_tab_opened_for_a_restart_needs_no_claim(self):
        result = self.start("--in-tab", "--restarted")
        self.assertEqual(self.launches(), ["--in-tab --restarted"], result.stdout + result.stderr)


@unittest.skipUnless(git_bash(), "bash is needed to run the Mac Start file")
class MacStartTests(ThrowawayCopy):
    def test_it_runs_the_server_and_starts_it_again_after_a_restart(self):
        launcher = self.copy_launcher(MAC_START, b"tcp:5309", b"tcp:1")
        result = subprocess.run(
            [git_bash(), launcher.as_posix(), "--restart-once"], cwd=self.temp,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(
            self.launches(), ["--restart-once", "--restarted --restart-once"],
            result.stdout + result.stderr)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("closed normally", result.stdout)


class LauncherFileTests(unittest.TestCase):
    def test_the_mac_file_has_unix_line_endings(self):
        self.assertNotIn(b"\r", (ROOT / MAC_START).read_bytes())

    def test_line_endings_are_fixed_for_every_checkout(self):
        """The release ZIP is built on Linux, where a checkout would otherwise
        give the Windows files the line endings cmd.exe mishandles."""
        rules = [line.split() for line in (ROOT / ".gitattributes").read_text().splitlines()]
        self.assertIn(["*.cmd", "text", "eol=crlf"], rules)
        self.assertIn(["*.command", "text", "eol=lf"], rules)

    def test_the_mac_file_is_committed_as_runnable(self):
        if not (ROOT / ".git").exists() or not shutil.which("git"):
            self.skipTest("not a git checkout")
        listed = subprocess.run(
            ["git", "ls-files", "-s", "--", MAC_START], cwd=ROOT,
            capture_output=True, text=True, timeout=60, check=True).stdout
        self.assertTrue(listed.startswith("100755"), listed or "not tracked")

    def test_both_start_files_ship_in_the_release(self):
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn(f'"{WINDOWS_START}"', workflow)
        self.assertIn(f'"{MAC_START}"', workflow)


if __name__ == "__main__":
    unittest.main()
