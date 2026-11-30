#!/bin/bash
# Starts LensLedger on macOS (and Linux). Windows uses "Start LensLedger.cmd".
#
# The work is in functions, and the last line both runs it and exits, so bash has
# read the whole script before any of it runs: an update can replace this file
# while LensLedger is open.

# Prints a sortable number for a Python that can run LensLedger, and nothing for
# one that cannot. A Python that refuses package installs (Homebrew's) ranks
# below any that accepts them, since the requirements could not be installed.
rank_python() {
    "$1" -c '
import os, sys, sysconfig
v = sys.version_info
if v >= (3, 11) and v.releaselevel == "final":
    managed = os.path.exists(os.path.join(sysconfig.get_path("stdlib"), "EXTERNALLY-MANAGED"))
    print((0 if managed else 1000000) + v[0] * 10000 + v[1] * 100 + min(v[2], 99))
' 2>/dev/null | tr -d '\r'
}

# The newest Python installed, whether or not it is first on PATH.
find_python() {
    local best="" best_rank=0 candidate rank
    for candidate in python3 python \
        /Library/Frameworks/Python.framework/Versions/*/bin/python3 \
        /usr/local/bin/python3 /usr/local/bin/python3.1[0-9] \
        /opt/homebrew/bin/python3 /opt/homebrew/bin/python3.1[0-9]; do
        command -v "$candidate" >/dev/null 2>&1 || continue
        rank=$(rank_python "$candidate")
        if [ -n "$rank" ] && [ "$rank" -gt "$best_rank" ]; then
            best=$candidate
            best_rank=$rank
        fi
    done
    printf '%s' "$best"
}

pause_before_closing() {
    echo
    read -r -p "Press Return to close this window. "
}

main() {
    cd "$(dirname "$0")" || return 1

    local py old rc waited restart_flag=""
    py=$(find_python)
    if [ -z "$py" ]; then
        echo
        echo "LensLedger needs Python 3.11 or newer."
        echo "Install it from https://www.python.org/downloads/ and start LensLedger again."
        pause_before_closing
        return 1
    fi

    # Installs or updates whatever requirements.txt lists that is missing, too
    # old or broken. An installation that satisfies it starts without the network.
    if ! "$py" src/environment_check.py --fix; then
        pause_before_closing
        return 1
    fi

    # Stop any previous LensLedger server on its port, so this launch runs the
    # current code.
    old=$(lsof -ti tcp:5309 -sTCP:LISTEN 2>/dev/null)
    if [ -n "$old" ]; then
        kill $old 2>/dev/null
        sleep 1
        kill -9 $old 2>/dev/null
    fi

    # Exit code 75 means the server stopped to restart, and it is started again
    # here. An update may be installing meanwhile: the server leaves the marker
    # file in place, the updater deletes it when finished, and this waits for
    # that for up to ten minutes.
    export LENSLEDGER_RESTART_MARKER="${TMPDIR:-/tmp}/lensledger-restart-$$.pending"
    rm -f "$LENSLEDGER_RESTART_MARKER"
    while true; do
        "$py" src/photo_search.py $restart_flag "$@"
        rc=$?
        [ "$rc" -eq 75 ] || break
        echo "Restarting LensLedger..."
        waited=0
        while [ -e "$LENSLEDGER_RESTART_MARKER" ] && [ "$waited" -lt 600 ]; do
            sleep 1
            waited=$((waited + 1))
        done
        rm -f "$LENSLEDGER_RESTART_MARKER"
        "$py" src/environment_check.py --fix
        clear 2>/dev/null
        restart_flag="--restarted"
    done

    echo
    if [ "$rc" -eq 0 ]; then
        echo "LensLedger has closed normally."
    else
        echo "LensLedger could not start. Review the error above."
    fi
    pause_before_closing
    return "$rc"
}

main "$@"; exit $?
