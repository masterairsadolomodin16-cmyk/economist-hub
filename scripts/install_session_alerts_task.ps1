# ---------------------------------------------------------------------------
# Install the Economist Hub session briefs in Windows Task Scheduler.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_session_alerts_task.ps1
#
# Two tasks are registered, one per session:
#
#   EconomistHub-SessionBrief-Tokyo     -> run_session_brief.cmd tokyo
#   EconomistHub-SessionBrief-Newyork   -> run_session_brief.cmd newyork
#
# Each task runs every five minutes.  The brief itself decides whether it is
# due: it only goes out an hour before the session opens (and for half an hour
# after that), so the task sends exactly one brief per session and stays quiet
# at every other run.  The times are computed from the IANA timezones, so a
# daylight-saving change cannot shift them.
#
# Uninstall again with:
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_session_alerts_task.ps1 -Remove
# ---------------------------------------------------------------------------
param(
    [int]$EveryMinutes = 5,
    [string]$TaskPrefix = "EconomistHub-SessionBrief",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $PSScriptRoot "run_session_brief.cmd"
$shim = Join-Path $PSScriptRoot "hidden_run_session_brief.vbs"
$python = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $runner)) {
    throw "The runner script is missing: $runner"
}
if (-not (Test-Path -LiteralPath $shim)) {
    throw "The hidden launcher is missing: $shim"
}
if (-not (Test-Path -LiteralPath $python)) {
    throw "The virtual environment is missing: $python"
}

$sessions = @("tokyo", "newyork")

if ($Remove) {
    foreach ($session in $sessions) {
        $name = "$TaskPrefix-$($session.Substring(0,1).ToUpper() + $session.Substring(1))"
        $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        if ($task) {
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
            Write-Host "removed  $name"
        }
        else {
            Write-Host "absent   $name"
        }
    }
    exit 0
}

foreach ($session in $sessions) {
    $name = "$TaskPrefix-$($session.Substring(0,1).ToUpper() + $session.Substring(1))"
    # The task runs the hidden launcher, which starts the batch file with no
    # window: a scheduled cmd.exe would flash a black console on the desktop
    # every five minutes.  The session name travels with the task.
    $action = New-ScheduledTaskAction `
        -Execute "wscript.exe" `
        -Argument "//nologo `"$shim`" $session" `
        -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger `
        -Once `
        -At (Get-Date).AddMinutes(1) `
        -RepetitionInterval (New-TimeSpan -Minutes $EveryMinutes)
    $settings = New-ScheduledTaskSettingsSet `
        -StartWhenAvailable `
        -MultipleInstances IgnoreNew `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 10) `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries

    Register-ScheduledTask `
        -TaskName $name `
        -Action $action `
        -Trigger $trigger `
        -Settings $settings `
        -Description "Economist Hub: the USD condition brief before the $session session." `
        -Force | Out-Null

    Write-Host "installed $name  (every $EveryMinutes minute(s))"
}

Write-Host ""
Write-Host "The next brief times:"
& $python -m pipelines.session_alerts --times

Write-Host "Run one now to see the log:"
Write-Host "  $runner newyork"
Write-Host "  Get-Content '$root\data\session_alerts.log' -Tail 20"
