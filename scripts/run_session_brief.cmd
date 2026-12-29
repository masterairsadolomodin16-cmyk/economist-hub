@echo off
rem ---------------------------------------------------------------------------
rem Send the USD condition brief before one trading session.
rem
rem   run_session_brief.cmd tokyo
rem   run_session_brief.cmd newyork
rem
rem The brief is only sent when the session is an hour away, so this script can
rem be run as often as the scheduler likes: it sends exactly one brief per
rem session and stays quiet at every other run.
rem ---------------------------------------------------------------------------
setlocal
for %%I in ("%~dp0..") do set "HUB=%%~fI"
set "PY=%HUB%\.venv\Scripts\python.exe"
set "LOG=%HUB%\data\session_alerts.log"

if not exist "%PY%" (
    echo The virtual environment is missing: %PY% >&2
    exit /b 1
)

cd /d "%HUB%"

>>"%LOG%" echo ==== %DATE% %TIME% brief for %1 ====
"%PY%" -m pipelines.session_alerts --session %1 >>"%LOG%" 2>&1
exit /b %ERRORLEVEL%
