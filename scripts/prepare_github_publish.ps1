# ---------------------------------------------------------------------------
# Prepare this repository for a PUBLIC GitHub copy.
#
#   powershell -ExecutionPolicy Bypass -File scripts\prepare_github_publish.ps1
#
# The two reference textbooks are somebody else's copyrighted material: a
# public repository would publish them.  This script stops git *tracking*
# them - the PDFs stay on this machine and the terminal keeps opening them -
# and leaves the copyright-safe index in place: the titles, the chapters and
# the printed page numbers.
#
# The change is reversible at any time:
#
#   git add "reference/textbooks/Acemoglu - Introduction to Modern Economic Growth (2009).pdf"
#   git add "reference/textbooks/McConnell Brue Flynn - Economics 21st Edition.pdf"
#
# Use -Revert to put the tracking back.
# ---------------------------------------------------------------------------
param(
    [switch]$Revert
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$textbooks = Join-Path $root "reference\textbooks"
$gitignore = Join-Path $root ".gitignore"
$pattern = "reference/textbooks/*.pdf"

if ($Revert) {
    Write-Host "restoring the tracked textbooks"
    Push-Location $root
    try {
        git add -- "reference/textbooks/*.pdf"
        git status --short -- "reference/textbooks"
    }
    finally {
        Pop-Location
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $textbooks)) {
    Write-Host "There is no reference\textbooks folder - nothing to prepare."
    exit 0
}

# 1. The ignore rule, so the PDFs never come back by accident.
$lines = Get-Content -LiteralPath $gitignore
if ($lines -notcontains $pattern) {
    Add-Content -LiteralPath $gitignore -Value "`n# the reference textbooks are not published with the repository`n$pattern"
    Write-Host "added the ignore rule to .gitignore"
}
else {
    Write-Host "the ignore rule is already in .gitignore"
}

# 2. Stop tracking them, without touching the files on disk.
Push-Location $root
try {
    $tracked = git ls-files -- "reference/textbooks/*.pdf"
    if ($tracked) {
        git rm --cached --quiet -- "reference/textbooks/*.pdf"
        Write-Host "stopped tracking:"
        $tracked | ForEach-Object { Write-Host "  $_" }
    }
    else {
        Write-Host "the textbooks were not tracked"
    }
}
finally {
    Pop-Location
}

Write-Host ""
Write-Host "The index (titles, chapters, printed pages) is still tracked:"
Push-Location $root
try {
    git ls-files -- "reference/index/*"
}
finally {
    Pop-Location
}
Write-Host ""
Write-Host "Next: create the repository and push it."
Write-Host "  gh repo create economist-hub --public --source=. --remote=origin --push"
Write-Host "  git remote add origin https://github.com/<you>/economist-hub.git"
Write-Host "  git push -u origin main"
Write-Host ""
Write-Host "Then add the three secrets (FRED_API_KEY, WEBHOOK_URL, DISCORD_WEBHOOK_URL)"
Write-Host "and read docs\github-actions-24x7.md."
