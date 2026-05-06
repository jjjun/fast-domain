param(
    [Parameter(Mandatory = $true)]
    [string] $ProjectRoot,

    [switch] $EnableMenuComplete
)

$FastDomainRepo = (Resolve-Path -LiteralPath $ProjectRoot).Path

function Get-FastDomainProjectCacheKey {
    param(
        [Parameter(Mandatory = $true)]
        [string] $Value
    )

    $sha256 = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($Value.ToLowerInvariant())
        $hash = [System.BitConverter]::ToString($sha256.ComputeHash($bytes)).Replace("-", "").ToLowerInvariant()
        return $hash.Substring(0, 12)
    }
    finally {
        $sha256.Dispose()
    }
}

$FastDomainProjectName = Split-Path -Leaf $FastDomainRepo
$FastDomainProjectCacheKey = Get-FastDomainProjectCacheKey $FastDomainRepo
$FastDomainInvokeTaskCache = Join-Path $env:TEMP "fast-domain-invoke-tasks-$FastDomainProjectName-$FastDomainProjectCacheKey.txt"

function Update-FastDomainInvokeTasks {
    param(
        [switch] $Force
    )

    if (
        !$Force `
        -and (Test-Path $FastDomainInvokeTaskCache) `
        -and ((Get-Date) - (Get-Item $FastDomainInvokeTaskCache).LastWriteTime).TotalMinutes -lt 10
    ) {
        return
    }

    Push-Location $FastDomainRepo
    try {
        $tasks = poetry run invoke --list 2>$null |
            Select-String '^\s{2}([A-Za-z0-9_.-]+)\s{2,}' |
            ForEach-Object { $_.Matches[0].Groups[1].Value } |
            Sort-Object -Unique

        $tasks | Set-Content -Encoding UTF8 $FastDomainInvokeTaskCache
    }
    finally {
        Pop-Location
    }
}

function fast-domain {
    param(
        [Parameter(Position = 0, ValueFromRemainingArguments = $true)]
        [string[]] $InvokeArgs
    )

    Push-Location $FastDomainRepo
    try {
        poetry run invoke @InvokeArgs
    }
    finally {
        Pop-Location
    }
}

function Show-FastDomainInvokeTasks {
    param(
        [string] $Prefix = ""
    )

    Update-FastDomainInvokeTasks

    Get-Content $FastDomainInvokeTaskCache |
        Where-Object { $_ -like "$Prefix*" }
}

Register-ArgumentCompleter -CommandName fast-domain -ParameterName InvokeArgs -ScriptBlock {
    param($commandName, $parameterName, $wordToComplete, $commandAst, $fakeBoundParameters)

    Update-FastDomainInvokeTasks

    if (!(Test-Path $FastDomainInvokeTaskCache)) {
        return
    }

    Get-Content $FastDomainInvokeTaskCache |
        Where-Object { $_ -like "$wordToComplete*" } |
        ForEach-Object {
            [System.Management.Automation.CompletionResult]::new(
                $_,
                $_,
                "ParameterValue",
                $_
            )
        }
}

if ($EnableMenuComplete -and (Get-Command Set-PSReadLineKeyHandler -ErrorAction SilentlyContinue)) {
    Set-PSReadLineKeyHandler -Key Tab -Function MenuComplete
}
