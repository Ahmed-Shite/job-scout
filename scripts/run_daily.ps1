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

# Same rule as the CLI (PROFILE_NAME_RE in profile_loader.py): lowercase letters,
# numbers, '_' and '-', starting with a letter or number, at most 40 characters.
# The built-in example profile "_example" is also accepted. -cnotmatch is
# case-sensitive (plain -notmatch ignores case).
if (($ProfileName -cne '_example') -and ($ProfileName -cnotmatch '^[a-z0-9][a-z0-9_-]{0,39}$')) {
    [Console]::Error.WriteLine("Invalid profile name '$ProfileName': use lowercase letters, numbers, '_' and '-' (max 40, start with a letter or number).")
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

# Check the profile exists BEFORE creating any directory.
$ProfileFile = Join-Path $RepoDir "profiles\$ProfileName\profile.yaml"
if (-not (Test-Path -LiteralPath $ProfileFile -PathType Leaf)) {
    [Console]::Error.WriteLine("Profile '$ProfileName' not found: profiles\$ProfileName\profile.yaml does not exist. Create it with: uv run job-scout init $ProfileName")
    exit 2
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
