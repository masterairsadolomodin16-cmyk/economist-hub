@echo off
setlocal enabledelayedexpansion
title Economist Hub
cd /d "%~dp0"

set "HUB=%~dp0"
set "PY=%HUB%.venv\Scripts\python.exe"
set "PYW=%HUB%.venv\Scripts\pythonw.exe"
set "READY=%HUB%data\desktop_ready.flag"

if not exist "%PY%" (
    echo.
    echo   First run - creating the Python environment. This takes a minute...
    echo.
    py -3 -m venv "%HUB%.venv"
    if errorlevel 1 goto :fail
    "%PY%" -m pip install --upgrade pip
    "%PY%" -m pip install -r "%HUB%requirements.txt"
    "%PY%" -m pip install pywebview
    if errorlevel 1 goto :fail
)

if not exist "%HUB%data\economist_hub.db" (
    echo.
    echo   Seeding the database from the bundled fixtures...
    echo.
    "%PY%" "%HUB%pipelines\sync_hub.py" --mode all --offline
)

rem ---------------------------------------------------------------------------
rem Only the real switches are forwarded.  A stray path (for example the script
rem name, which older shortcuts used to append) must never reach desktop_app.py,
rem because an unexpected positional argument makes argparse exit immediately
rem and the application dies silently under pythonw.
rem ---------------------------------------------------------------------------
set "ARGS="
:collect
if "%~1"=="" goto :collected
set "ARG=%~1"
if /i "%ARG:~0,1%"=="-" set "ARGS=!ARGS! %1"
shift
goto :collect
:collected

rem Remember when this launch started so the readiness check below only
rem accepts a flag file written by *this* run.
set "LAUNCHED="
for /f %%T in ('powershell -NoProfile -NonInteractive -Command "[DateTime]::UtcNow.Ticks"') do set "LAUNCHED=%%T"

echo.
echo   Starting the Economist Hub desktop application...
echo   The app opens in its own window - no console, no browser tabs.
echo   Use --browser for the plain browser version.
echo.
if exist "%PYW%" (
    start "Economist Hub" "%PYW%" "%HUB%desktop_app.py"!ARGS! >nul 2>&1
) else (
    start "Economist Hub" "%PY%" "%HUB%desktop_app.py"!ARGS! >nul 2>&1
)

rem ---------------------------------------------------------------------------
rem Wait for the application to report that it is up.  "timeout" is not used
rem here because it fails outright when standard input is redirected.
rem ---------------------------------------------------------------------------
powershell -NoProfile -NonInteractive -Command ^
  "$deadline=(Get-Date).AddSeconds(90); while((Get-Date) -lt $deadline){ $f=Get-Item -LiteralPath '%READY%' -ErrorAction SilentlyContinue; if($f -and $f.LastWriteTimeUtc.Ticks -gt %LAUNCHED%){ exit 0 }; Start-Sleep -Milliseconds 400 }; exit 1"

if errorlevel 1 goto :failed
echo   The window is opening.
exit /b 0

:failed
echo.
echo   The application did not start.  The details are in this log:
echo.
echo     %HUB%data\desktop_app.log
echo.
echo   The last lines of that log:
echo.
if exist "%HUB%data\desktop_app.log" (type "%HUB%data\desktop_app.log") else (echo   (no log was written)
)
pause
exit /b 1

:fail
echo.
echo   Could not create the virtual environment. Install Python 3.11 or newer and retry.
pause
exit /b 1
