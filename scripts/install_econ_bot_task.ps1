# ---------------------------------------------------------------------------
# Install the Economist Hub economic bot in Windows Task Scheduler.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_econ_bot_task.ps1
#
# One task is registered:
#
#   EconomistHub-EconBot  ->  run_econ_bot.cmd
#
# It runs every five minutes.  The bot itself decides whether an alert is
# warranted: its deduplication key is a hash of the reading's discrete parts,
# so a cycle that finds nothing new sends nothing and an identical scenario is
# never posted twice.
#
# Uninstall again with:
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_econ_bot_task.ps1 -Remove
# ---------------------------------------------------------------------------
param(
    [int]$EveryMinutes = 5,
    [string]$TaskName = "EconomistHub-EconBot",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $PSScriptRoot "run_econ_bot.cmd"
$shim = Join-Path $PSScriptRoot "hidden_run_econ_bot.vbs"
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

# The task runs the hidden launcher, which starts the batch file with no
# window: a scheduled cmd.exe would flash a black console on the desktop
# every five minutes.
$action = New-ScheduledTaskAction `
    -Execute "wscript.exe" `
    -Argument "//nologo `"$shim`"" `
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
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Economist Hub: live USD economic scenario updates to Discord." `
    -Force | Out-Null

Write-Host "installed $TaskName  (every $EveryMinutes minute(s))"
Write-Host ""
Write-Host "Build one alert without sending it:"
Write-Host "  $python -m pipelines.econ_bot --dry-run"
Write-Host ""
Write-Host "The run log:"
Write-Host "  Get-Content '$root\data\econ_bot.log' -Tail 20"
Write-Host ""
Write-Host "Remove it again with -Remove."
