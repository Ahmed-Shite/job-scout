<#
.SYNOPSIS
  Run job-scout for one profile and append the output to
  profiles\<name>\reports\cron.log. Windows equivalent of run_daily.sh.
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_daily.ps1 alice
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$ProfileName
)

$ErrorActionPreference = 'Stop'

# Letters, digits, underscore and hyphen only: no path or shell injection.
if ($ProfileName -notmatch '^[A-Za-z0-9_-]+$') {
    [Console]::Error.WriteLine("Invalid profile name '$ProfileName': use letters, digits, '_' and '-' only.")
    exit 2
}

$RepoDir = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $RepoDir

# Task Scheduler may not have uv on PATH; add the usual install location.
$env:PATH = "$env:USERPROFILE\.local\bin;$env:PATH"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    [Console]::Error.WriteLine('uv not found. Install it from https://docs.astral.sh/uv/ and try again.')
    exit 127
}

$LogDir = Join-Path $RepoDir "profiles\$ProfileName\reports"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir 'cron.log'

Add-Content -LiteralPath $LogFile -Value ("=== {0} run --profile {1} ===" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz'), $ProfileName)
# Native stderr output must not abort the script; we check the exit code ourselves.
$ErrorActionPreference = 'Continue'
& uv run job-scout run --profile $ProfileName 2>&1 | ForEach-Object { "$_" } | Add-Content -LiteralPath $LogFile
$code = $LASTEXITCODE
Add-Content -LiteralPath $LogFile -Value "=== finished with exit code $code ==="
exit $code
