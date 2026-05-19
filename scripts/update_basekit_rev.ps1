param(
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")

if ($DryRun) {
    Write-Host "Dry run: uv.lock and the environment were not changed."
    Write-Host "Would run:"
    Write-Host "  uv lock --upgrade-package basekit"
    Write-Host "  uv sync"
    exit 0
}

Write-Host "Updating basekit to the latest commit on the configured branch..."

Push-Location $repoRoot
try {
    uv lock --upgrade-package basekit
    uv sync
}
finally {
    Pop-Location
}

Write-Host "basekit lockfile entry and environment are updated."
