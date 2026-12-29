@echo off
rem ---------------------------------------------------------------------------
rem Poll the release calendar, so a new high-impact print alerts Discord.
rem
rem   run_calendar_poll.cmd
rem
rem The sync refreshes the stored calendar and fires the release webhook when a
rem High-impact release publishes a new actual.  The delivery guard is the
rem platform's own: a release can never notify twice.
rem
rem NOTE: this is the *local* runner.  Once the GitHub Actions host is live it
rem polls as well, and the two would post the same print twice - remove this
rem task then (scripts\install_calendar_poll_task.ps1 -Remove).
rem ---------------------------------------------------------------------------
setlocal
for %%I in ("%~dp0..") do set "HUB=%%~fI"
set "PY=%HUB%\.venv\Scripts\python.exe"
set "LOG=%HUB%\data\calendar_poll.log"

if not exist "%PY%" (
    echo The virtual environment is missing: %PY% >&2
    exit /b 1
)

cd /d "%HUB%"

>>"%LOG%" echo ==== %DATE% %TIME% calendar poll ====
"%PY%" pipelines\sync_hub.py --mode calendar >>"%LOG%" 2>&1
exit /b %ERRORLEVEL%
