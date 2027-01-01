"""Start LensLedger from a browser bookmark (`lensledger:start`, Windows only).

A browser cannot run a program, but it can hand an address of a registered kind
to Windows. `sync` registers `lensledger:` for the current user, pointing at
this file; clicking such a link runs `main`, which opens the page when
LensLedger is already running and otherwise starts it.

**Any web page can try such a link**, so nothing in it is ever used: the
registered command leaves the address out, and `main` reads no arguments. The
most a link can do is start LensLedger or open its page. It never restarts a
running copy, which `Start LensLedger.cmd` on its own would do.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

SCHEME = "lensledger"
LINK = f"{SCHEME}:start"
PORT = 5309
PAGE = f"http://localhost:{PORT}/"
KEY = rf"Software\Classes\{SCHEME}"
COMMAND_KEY = KEY + r"\shell\open\command"

# How long a click keeps later clicks from starting a second copy. Ends early
# once LensLedger answers.
START_WAIT_SECONDS = 30.0

# A browser that LensLedger opened inherits these from its terminal. Left in
# place, the launcher would take itself to be inside that terminal.
TERMINAL_VARIABLES = ("WT_SESSION", "WT_PROFILE_ID", "TERM_PROGRAM")


def supported() -> bool:
    return os.name == "nt"


def link_command(executable: str | None = None, script: Path | None = None) -> str:
    """The command Windows runs for a link. It has no %1 on purpose."""
    python = Path(executable or sys.executable)
    windowless = python.with_name("pythonw.exe")
    if windowless.is_file():
        python = windowless
    return f'"{python}" "{script or Path(__file__).resolve()}"'


def registered_command(registry=None) -> str | None:
    if registry is None:
        import winreg as registry
    try:
        with registry.OpenKey(registry.HKEY_CURRENT_USER, COMMAND_KEY) as key:
            return registry.QueryValueEx(key, "")[0]
    except OSError:
        return None


def sync(enabled: bool, registry=None) -> None:
    """Register the link for this copy of LensLedger, or remove it."""
    if registry is None:
        import winreg as registry
    current = registered_command(registry)
    if enabled:
        command = link_command()
        if current == command:
            return
        with registry.CreateKey(registry.HKEY_CURRENT_USER, KEY) as key:
            registry.SetValueEx(key, "", 0, registry.REG_SZ, "URL:LensLedger")
            registry.SetValueEx(key, "URL Protocol", 0, registry.REG_SZ, "")
        with registry.CreateKey(registry.HKEY_CURRENT_USER, COMMAND_KEY) as key:
            registry.SetValueEx(key, "", 0, registry.REG_SZ, command)
    elif current is not None:
        # DeleteKey only takes a key with nothing below it, so deepest first.
        for path in (COMMAND_KEY, KEY + r"\shell\open", KEY + r"\shell", KEY):
            registry.DeleteKey(registry.HKEY_CURRENT_USER, path)


def is_running(port: int = PORT) -> bool:
    try:
        with socket.create_connection(("localhost", port), timeout=2):
            return True
    except OSError:
        return False


def _claim_start():
    """An open, locked file, or None while another click is starting LensLedger.

    Windows drops the lock when the process ends, however it ends.
    """
    import msvcrt

    handle = open(Path(tempfile.gettempdir()) / "lensledger-link.lock", "a+")
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        return None
    return handle


def start_launcher(popen=subprocess.Popen) -> None:
    root = Path(__file__).resolve().parent.parent
    env = {name: value for name, value in os.environ.items()
           if name.upper() not in TERMINAL_VARIABLES}
    popen(["cmd.exe", "/c", str(root / "Start LensLedger.cmd")], cwd=root, env=env,
          close_fds=True, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))


def main() -> int:
    if is_running():
        webbrowser.open(PAGE)
        return 0
    claim = _claim_start()
    if claim is None:
        return 0
    with claim:
        # LensLedger opens its own page once it is up.
        start_launcher()
        deadline = time.monotonic() + START_WAIT_SECONDS
        while time.monotonic() < deadline and not is_running():
            time.sleep(0.5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
