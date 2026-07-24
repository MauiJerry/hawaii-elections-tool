<#
.SYNOPSIS
    Run the Hawaii 2026 election-results pipeline with alerts.

.DESCRIPTION
    By default this POLLS the State media-results feed every SLEEP_MINUTES
    (from config.env) and alerts the operator when new results are processed:
    a banner plus the terminal bell on new data, and a quiet heartbeat line
    when the State re-posts with no new Maui data. Press Ctrl+C to stop.

    Run this from the folder that contains the hi2026 package (this script
    already changes to its own directory, so double-clicking or calling it by
    path both work).

.PARAMETER Once
    Run a single cycle and exit, instead of the polling loop.

.PARAMETER DryRun
    Read a local summary file instead of downloading (no credentials needed).

.PARAMETER NoTricaster
    Skip broadcast delivery (Tricaster copy + print) - for dev or a night you
    hand-copy. Without this, a configured-but-unreachable Tricaster fails loud.

.PARAMETER Random
    TEST: inject random vote counts each cycle so the new-data alert fires every
    cycle - use this to verify the bell + banner and the graphics without waiting
    on real State results.

.PARAMETER Quiet
    Suppress INFO logging (alerts still show).

.EXAMPLE
    .\run_pipeline.ps1
    Start the polling loop (live).

.EXAMPLE
    .\run_pipeline.ps1 -Once
    Process one live cycle and exit.

.EXAMPLE
    .\run_pipeline.ps1 -DryRun
    One offline cycle against the local sample - no credentials.
#>
param(
    [switch]$Once,
    [switch]$DryRun,
    [switch]$NoTricaster,
    [switch]$Random,
    [switch]$Quiet
)

$ErrorActionPreference = 'Stop'
Set-Location -Path $PSScriptRoot

# Prefer a local virtual environment if one is present.
$activate = Join-Path $PSScriptRoot '.venv\Scripts\Activate.ps1'
if (Test-Path $activate) { . $activate }

# Resolve a Python launcher (python, then the py launcher).
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) { $pyCmd = Get-Command py -ErrorAction SilentlyContinue }
if (-not $pyCmd) {
    Write-Error 'Python was not found on PATH. Install Python 3 or activate your venv.'
    exit 1
}
$pyExe = $pyCmd.Source

# Warn if the credentials are still placeholders on a live run.
if (-not $DryRun) {
    $secrets = Join-Path $PSScriptRoot 'secrets.local.env'
    if ((Test-Path $secrets) -and (Select-String -Path $secrets -Pattern 'REPLACEME' -Quiet)) {
        Write-Warning 'secrets.local.env still contains REPLACEME - edit it with real credentials before a live run.'
    }
}

# Build the python -m hi2026 argument list.
$pyArgs = @('-m', 'hi2026')
if ($DryRun)     { $pyArgs += '--dry-run' }
elseif ($Once)   { $pyArgs += '--once' }
else             { $pyArgs += '--loop' }
if ($NoTricaster) { $pyArgs += '--no-tricaster' }
if ($Random)      { $pyArgs += '--random' }
if (-not $Quiet)  { $pyArgs += '-v' }

Write-Host ("Running: python {0}   (Ctrl+C to stop)" -f ($pyArgs -join ' ')) -ForegroundColor Cyan
& $pyExe @pyArgs
exit $LASTEXITCODE
