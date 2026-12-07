<#
.SYNOPSIS
    Runs the Parts Ledger desk for one plant workspace and appends its output to a monthly log.
.DESCRIPTION
    Started by the "Parts Ledger" scheduled task that install-plant.ps1 registers. It uses the Python
    environment that the installer prepared in the app folder, so the task needs no uv and no user profile.
#>
param(
    [Parameter(Mandatory)][string]$Config,
    [int]$Port = 8112,
    [double]$Poll = 10
)
$ErrorActionPreference = 'Stop'
$app = Split-Path $PSScriptRoot -Parent
$python = Join-Path $app '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "No Python environment at $python. Run deploy\install-plant.ps1 again." }
$logs = Join-Path (Split-Path $Config -Parent) 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$log = Join-Path $logs ('parts-ledger-{0:yyyy-MM}.log' -f (Get-Date))
$env:PYTHONUNBUFFERED = '1'
"$(Get-Date -Format s) starting Parts Ledger on port $Port with $Config" | Out-File -Append -Encoding utf8 $log
# Native stderr (the request log) is captured too; do not let it stop the script.
$ErrorActionPreference = 'Continue'
& $python (Join-Path $app 'app.py') --config $Config --port $Port --poll $Poll 2>&1 |
    ForEach-Object { "$_" } | Out-File -Append -Encoding utf8 $log
$code = $LASTEXITCODE
"$(Get-Date -Format s) Parts Ledger stopped with exit code $code" | Out-File -Append -Encoding utf8 $log
exit $code
