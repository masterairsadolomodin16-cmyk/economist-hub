# ---------------------------------------------------------------------------
# Install the Economist Hub macro refresher in Windows Task Scheduler.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_macro_sync_task.ps1
#
# One task is registered:
#
#   EconomistHub-MacroSync  ->  run_macro_sync.cmd
#
# It pulls the FRED macro series on a short window every fifteen minutes, so a
# new print or a revision reaches the store - and therefore the terminal, the
# bot and the briefs - within the quarter hour.  The terminal repaints itself
# when the evidence moves, so the screen is current without a reload.
#
# The local task and the GitHub Actions host write the same store in the same
# format, so either one can be the only refresher:
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_macro_sync_task.ps1 -Remove
# ---------------------------------------------------------------------------
param(
    [int]$EveryMinutes = 15,
    [string]$TaskName = "EconomistHub-MacroSync",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $PSScriptRoot "run_macro_sync.cmd"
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
    -Description "Economist Hub: refresh the FRED macro series so the readings rest on current data." `
    -Force | Out-Null

Write-Host "installed $TaskName  (every $EveryMinutes minute(s))"
Write-Host ""
Write-Host "The run log:"
Write-Host "  Get-Content '$root\data\macro_sync.log' -Tail 20"
Write-Host ""
Write-Host "Remove it again with -Remove once the GitHub Actions host is refreshing the"
Write-Host "same store, so the two do not pull over each other."
