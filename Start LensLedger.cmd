@echo off
title LensLedger
cd /d "%~dp0"

REM Run on the newest Python installed, not whichever happens to come first on
REM PATH: an older one left ahead of it never gets the newer packages. The py
REM launcher knows every installed Python; a pre-release is never chosen, and
REM neither is anything below the minimum, which falls back to PATH's python.
set "PY=python"
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) and sys.version_info.releaselevel == 'final' else 1)" >nul 2>&1
    if not errorlevel 1 set "PY=py -3"
)
%PY% -c "import sys" >nul 2>&1
if errorlevel 1 (
    echo.
    echo LensLedger needs Python 3.11 or newer.
    echo Download it from https://www.python.org/downloads/ and select "Add Python to PATH".
    echo.
    pause
    exit /b 1
)

REM Open in a tab of the Windows Terminal window already on screen, rather than
REM a console of our own. tools\terminal_tab.py decides: it exits 0 once the tab
REM has confirmed it is running this launcher, and 1 for "stay here" -- already
REM inside a terminal, switched off in Settings, no wt.exe, or a tab that never
REM started. The tab passes --in-tab back so it can never open a second one from
REM inside itself, and claims the launch so it and this window cannot both run it.
if /i not "%~1"=="--in-tab" goto :offer_tab
if /i not "%~2"=="--handoff" goto :launcher_ready
%PY% -m tools.terminal_tab --claim "%~3" 2>nul
if errorlevel 1 exit /b 0
goto :launcher_ready
:offer_tab
%PY% -m tools.terminal_tab "%~f0" 2>nul
if not errorlevel 1 exit /b 0
:launcher_ready

REM Check the Python version, then install or update whatever requirements.txt
REM lists that is missing, too old or broken -- on first launch, and again after
REM any update that changes the file, with no edit here. src\environment_check.py
REM reads requirements.txt itself. An installation that already satisfies it
REM starts without contacting the network.
%PY% src\environment_check.py --fix
if errorlevel 1 (
    echo.
    pause
    exit /b 1
)

REM Remove the empty pre-v0.15 working-folder shell after older processes let go
REM of it. RD without /S is intentionally harmless if the directory is not empty.
if exist "%~dp0..\_PhotoIndex" rd "%~dp0..\_PhotoIndex" >nul 2>&1

REM A folder with neither the managed-install marker nor a .git checkout is a
REM raw extracted release ZIP that was started directly instead of through
REM Install LensLedger.cmd -- it will run fine, but "Check for updates" can
REM never do anything for it, since there is no managed copy to replace.
if not exist "%~dp0.lensledger-managed.json" if not exist "%~dp0.git" (
    echo.
    echo Note: this looks like a direct extracted copy of LensLedger, not an
    echo installed one. It will run fine, but it can't update itself. Run
    echo "Install LensLedger.cmd" once instead to enable automatic updates.
    echo.
)

REM Stop any previous LensLedger server on its dedicated local port so every
REM launch uses the current code, and close that old launcher's now-dead
REM window too (it would otherwise sit forever at the "pause" below) --
REM but only when it's unambiguously this same script, never an unrelated
REM window, which is why the check below matches on the parent process
REM being cmd.exe with this exact script on its command line.
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 5309 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $ownerId = $_.OwningProcess; $owner = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $ownerId) -ErrorAction SilentlyContinue; if ($owner) { $parent = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $owner.ParentProcessId) -ErrorAction SilentlyContinue; if ($parent -and $parent.Name -eq 'cmd.exe' -and $parent.CommandLine -like '*Start LensLedger.cmd*') { Stop-Process -Id $parent.ProcessId -Force -ErrorAction SilentlyContinue } }; Stop-Process -Id $ownerId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

REM Exit code 75 means the server stopped to restart. This window stays open
REM and starts it again here, so a restart keeps the same terminal tab instead
REM of opening a new one (closing this window's process would close the tab).
REM An update may be installing meanwhile: the server leaves the marker file
REM below in place, the updater deletes it when it has finished, and this waits
REM for that for up to ten minutes. The loop is one parenthesised block, with no
REM labels or GOTOs, so cmd never re-reads this file after an update has
REM replaced it.
set "LENSLEDGER_RESTART_MARKER=%TEMP%\lensledger-restart-%RANDOM%%RANDOM%.pending"
if exist "%LENSLEDGER_RESTART_MARKER%" del "%LENSLEDGER_RESTART_MARKER%" >nul 2>&1

setlocal EnableDelayedExpansion
set "RESTART_FLAG="
for /l %%n in (1,1,100000) do (
    %PY% src\photo_search.py !RESTART_FLAG! %*
    set "RC=!errorlevel!"
    if "!RC!"=="75" (
        echo Restarting LensLedger...
        for /l %%w in (1,1,600) do if exist "%LENSLEDGER_RESTART_MARKER%" ping -n 2 127.0.0.1 >nul
        del "%LENSLEDGER_RESTART_MARKER%" >nul 2>&1
        %PY% src\environment_check.py --fix
        cls
        set "RESTART_FLAG=--restarted"
    ) else (
        echo.
        if "!RC!"=="0" (
            echo LensLedger has closed normally.
        ) else (
            echo LensLedger could not start. Review the error above.
        )
        pause
        exit /b !RC!
    )
)
