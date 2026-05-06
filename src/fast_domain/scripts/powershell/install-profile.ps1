param(
    [string] $ProjectRoot = (Get-Location).Path,
    [string] $ProfilePath = $PROFILE,
    [switch] $EnableMenuComplete
)

$ProfileScript = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "fast-domain-profile.ps1")).Path
$ResolvedProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path

function ConvertTo-PowerShellSingleQuotedLiteral {
    param(
        [Parameter(Mandatory = $true)]
        [string] $Value
    )

    return "'" + ($Value -replace "'", "''") + "'"
}

$ProfileScriptLiteral = ConvertTo-PowerShellSingleQuotedLiteral $ProfileScript
$ProjectRootLiteral = ConvertTo-PowerShellSingleQuotedLiteral $ResolvedProjectRoot

$ProfileLine = ". $ProfileScriptLiteral -ProjectRoot $ProjectRootLiteral"
if ($EnableMenuComplete) {
    $ProfileLine = "$ProfileLine -EnableMenuComplete"
}

$StartMarker = "# >>> fast-domain task helper >>>"
$EndMarker = "# <<< fast-domain task helper <<<"
$Block = @"
$StartMarker
$ProfileLine
$EndMarker
"@

$ProfileDirectory = Split-Path -Parent $ProfilePath
if ($ProfileDirectory -and !(Test-Path $ProfileDirectory)) {
    New-Item -ItemType Directory -Path $ProfileDirectory -Force | Out-Null
}

if (!(Test-Path $ProfilePath)) {
    New-Item -ItemType File -Path $ProfilePath -Force | Out-Null
}

$ExistingContent = Get-Content -Path $ProfilePath -Raw -ErrorAction SilentlyContinue
if ($null -eq $ExistingContent) {
    $ExistingContent = ""
}

$Pattern = "(?s)\r?\n?# >>> fast-domain task helper >>>.*?# <<< fast-domain task helper <<<"

if ($ExistingContent -match $Pattern) {
    $NewContent = [regex]::Replace($ExistingContent, $Pattern, "`r`n$Block")
}
elseif ($ExistingContent.Trim().Length -eq 0) {
    $NewContent = "$Block`r`n"
}
else {
    $NewContent = "$ExistingContent`r`n$Block`r`n"
}

Set-Content -Path $ProfilePath -Value $NewContent -Encoding UTF8

Write-Host "Installed fast-domain task helper:"
Write-Host "  Profile : $ProfilePath"
Write-Host "  Project : $ResolvedProjectRoot"
Write-Host ""
Write-Host "Reload profile:"
Write-Host "  . `$PROFILE"
Write-Host ""
Write-Host "Try:"
Write-Host "  fast-domain tas<Tab>"
Write-Host "  fast-domain tasks.list-cron"
