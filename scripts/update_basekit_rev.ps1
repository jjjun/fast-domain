param(
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")

if ($DryRun) {
    Write-Host "Dry run: uv.lock and the environment were not changed."
    Write-Host "Would run:"
    Write-Host "  uv lock --upgrade-package basekit"
    Write-Host "  uv sync --all-extras --dev"
    exit 0
}

Write-Host "Updating basekit to the latest commit on the configured branch..."

Push-Location $repoRoot
try {
    # $ErrorActionPreference does not apply to native command exit codes on
    # Windows PowerShell 5.1, so check $LASTEXITCODE after every uv call.
    uv lock --upgrade-package basekit
    if ($LASTEXITCODE -ne 0) {
        Write-Error "uv lock --upgrade-package basekit failed (exit $LASTEXITCODE)."
        exit $LASTEXITCODE
    }

    # --all-extras keeps the optional feature sets (auth / assets / ai / ...)
    # installed. A bare `uv sync` uninstalls them, which both breaks the dev
    # environment and fails with "Access is denied" when a running process
    # still holds a native extension such as _argon2_cffi_bindings/_ffi.pyd.
    uv sync --all-extras --dev
    if ($LASTEXITCODE -ne 0) {
        Write-Error @"
uv sync failed (exit $LASTEXITCODE). uv.lock may already point at the new
basekit revision while the environment is not synced yet.
If the failure is "Access is denied" on a .pyd or .dll, stop anything running
from .venv (the api_server task, pytest, an MCP server) and run:
  uv sync --all-extras --dev
"@
        exit $LASTEXITCODE
    }
}
finally {
    Pop-Location
}

Write-Host "basekit lockfile entry and environment are updated."
