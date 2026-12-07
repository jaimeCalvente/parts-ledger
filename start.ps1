param(
    [int]$Port = 8112,
    [switch]$Demo,
    [switch]$Industrial,
    [string]$Config
)
$ErrorActionPreference = 'Stop'
$launchArgs = @('--port', $Port)
if ($Demo -and $Industrial) { $launchArgs += @('--demo', 'industrial') }
elseif ($Demo) { $launchArgs += '--demo' }
if ($Config) { $launchArgs += @('--config', [System.IO.Path]::GetFullPath($Config)) }
Push-Location $PSScriptRoot
try {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw 'Install uv first: https://docs.astral.sh/uv/getting-started/installation/'
    }
    uv run --no-dev app.py @launchArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
