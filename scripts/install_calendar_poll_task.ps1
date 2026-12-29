# ---------------------------------------------------------------------------
# Install the Economist Hub release-alert poller in Windows Task Scheduler.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_calendar_poll_task.ps1
#
# One task is registered:
#
#   EconomistHub-CalendarPoll  ->  run_calendar_poll.cmd
#
# It polls the release calendar every five minutes and fires the Discord
# webhook when a High-impact release publishes a new actual.  The delivery
# guard is the platform's own, so a release can never notify twice.
#
# This is the LOCAL runner.  When the GitHub Actions host goes live it polls
# as well, and the two would post the same print twice - remove this task
# then:
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_calendar_poll_task.ps1 -Remove
# ---------------------------------------------------------------------------
param(
    [int]$EveryMinutes = 5,
    [string]$TaskName = "EconomistHub-CalendarPoll",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $PSScriptRoot "run_calendar_poll.cmd"
$python = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $runner)) {
    throw "The runner script is missing: $runner"
}
if (-not (Test-Path -LiteralPath $python)) {
    throw "The virtual environment is missing: $python"
}

if ($Remove) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "removed  $TaskName"
    }
    else {
        Write-Host "absent   $TaskName"
    }
    exit 0
}

$action = New-ScheduledTaskAction -Execute $runner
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
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Economist Hub: poll the release calendar and alert Discord on a high-impact print." `
    -Force | Out-Null

Write-Host "installed $TaskName  (every $EveryMinutes minute(s))"
Write-Host ""
Write-Host "The run log:"
Write-Host "  Get-Content '$root\data\calendar_poll.log' -Tail 20"
Write-Host ""
Write-Host "Remove it again with -Remove - do that once the GitHub Actions host is live,"
Write-Host "or the same print would be posted twice."
