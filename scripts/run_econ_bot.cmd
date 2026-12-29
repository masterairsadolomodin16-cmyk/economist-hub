@echo off
rem ---------------------------------------------------------------------------
rem One cycle of the Economist Hub economic bot.
rem
rem   run_econ_bot.cmd
rem
rem The bot reads the scenario with the platform's own engine and posts it to
rem Discord only when the reading has actually changed, so this script can be
rem run as often as the scheduler likes: it never repeats itself.
rem ---------------------------------------------------------------------------
setlocal
for %%I in ("%~dp0..") do set "HUB=%%~fI"
set "PY=%HUB%\.venv\Scripts\python.exe"
set "LOG=%HUB%\data\econ_bot.log"

if not exist "%PY%" (
    echo The virtual environment is missing: %PY% >&2
    exit /b 1
)

cd /d "%HUB%"

>>"%LOG%" echo ==== %DATE% %TIME% economic bot cycle ====
"%PY%" -m pipelines.econ_bot --once >>"%LOG%" 2>&1
exit /b %ERRORLEVEL%
