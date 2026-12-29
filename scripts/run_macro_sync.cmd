@echo off
rem ---------------------------------------------------------------------------
rem Refresh the FRED macro series, so the readings rest on current data.
rem
rem   run_macro_sync.cmd
rem
rem The pull is *incremental*: it re-requests a short window of each stored
rem series (FRED_FAST_LOOKBACK_DAYS, 30 days by default), which finds every
rem new print and every revision of the recent past without re-downloading
rem the whole history.
rem
rem The store is shared with everything else - the terminal, the bot, the
rem briefs and the printed document all read the same database - so one
rem refresh here updates all of them.
rem ---------------------------------------------------------------------------
setlocal
for %%I in ("%~dp0..") do set "HUB=%%~fI"
set "PY=%HUB%\.venv\Scripts\python.exe"
set "LOG=%HUB%\data\macro_sync.log"

if not exist "%PY%" (
    echo The virtual environment is missing: %PY% >&2
    exit /b 1
)

cd /d "%HUB%"

>>"%LOG%" echo ==== %DATE% %TIME% macro sync ====
"%PY%" pipelines\sync_hub.py --mode macro --fast >>"%LOG%" 2>&1
exit /b %ERRORLEVEL%
