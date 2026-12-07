<#
.SYNOPSIS
    Installs Parts Ledger on a plant PC: data folders, a Python environment, and two scheduled tasks
    (the desk at startup, a nightly backup). Run it again to update; -Uninstall removes the tasks.
.DESCRIPTION
    Run from an elevated Windows PowerShell inside the app folder you want to run, for example
    C:\PartsLedger\app. The data folder must be outside the app folder. Existing workspace files,
    ledgers, exports and backups are never overwritten. Use -WhatIf to see every step without doing it.
.EXAMPLE
    .\deploy\install-plant.ps1 -DataDir D:\PartsLedger\data -WhatIf
.EXAMPLE
    .\deploy\install-plant.ps1 -DataDir D:\PartsLedger\data
.EXAMPLE
    .\deploy\install-plant.ps1 -Uninstall
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$DataDir = 'C:\PartsLedger\data',
    [string]$RunAsUser = 'NT AUTHORITY\LOCAL SERVICE',
    [int]$Port = 8112,
    [double]$Poll = 10,
    [string]$BackupTime = '02:30',
    [int]$KeepBackups = 30,
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
$app = Split-Path $PSScriptRoot -Parent
$deskTask = 'Parts Ledger'
$backupTask = 'Parts Ledger backup'

if ($Uninstall) {
    foreach ($name in $deskTask, $backupTask) {
        $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        if ($task -and $PSCmdlet.ShouldProcess($name, 'Stop and remove scheduled task')) {
            Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
        }
    }
    Write-Host "Scheduled tasks removed. The data folder and its backups were left in place."
    return
}

$identity = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -and -not $WhatIfPreference) {
    throw 'Run this from an elevated PowerShell (Run as administrator).'
}
$DataDir = [IO.Path]::GetFullPath($DataDir)
if ($DataDir.TrimEnd('\').StartsWith($app.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)) {
    throw "Keep the data folder outside the app folder ($app)."
}
if ($Port -lt 1024 -or $Port -gt 65535) { throw 'Use a port between 1024 and 65535.' }
if ($KeepBackups -lt 1) { throw 'Keep at least one backup.' }
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { throw 'Install uv first: https://docs.astral.sh/uv/getting-started/installation/' }

# 1. Data folders. The ledger lives next to workspace.json; nothing here is replaced on a re-run.
foreach ($sub in '', 'inbox', 'exports', 'backups', 'logs') {
    $path = Join-Path $DataDir $sub
    if (-not (Test-Path $path) -and $PSCmdlet.ShouldProcess($path, 'Create folder')) {
        New-Item -ItemType Directory -Path $path | Out-Null
    }
}
$workspace = Join-Path $DataDir 'workspace.json'
if (-not (Test-Path $workspace) -and $PSCmdlet.ShouldProcess($workspace, 'Copy the workspace template')) {
    Copy-Item (Join-Path $PSScriptRoot 'workspace.industrial.example.json') $workspace
}
$catalogue = Join-Path $DataDir 'catalogue.csv'
if (-not (Test-Path $catalogue) -and $PSCmdlet.ShouldProcess($catalogue, 'Create an empty catalogue')) {
    Set-Content -Path $catalogue -Encoding utf8 -Value 'part,description,aliases,units,superseded_by,contract_price'
}

# 2. Python environment inside the app folder, so the task account needs no user profile and no uv.
if ($PSCmdlet.ShouldProcess($app, 'Prepare the Python environment (uv sync --no-dev --locked)')) {
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $app '.python'
    Push-Location $app
    try {
        & $uv sync --no-dev --locked --managed-python
        if ($LASTEXITCODE -ne 0) { throw "uv sync failed with exit code $LASTEXITCODE." }
    } finally {
        Pop-Location
    }
}
$python = Join-Path $app '.venv\Scripts\python.exe'

# 3. Permissions: the task account reads the app folder and writes the data folder, nothing else.
if ($PSCmdlet.ShouldProcess($app, "Grant $RunAsUser read and execute")) {
    & icacls $app /grant "${RunAsUser}:(OI)(CI)RX" /T /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls failed on $app." }
}
if ($PSCmdlet.ShouldProcess($DataDir, "Grant $RunAsUser modify")) {
    & icacls $DataDir /grant "${RunAsUser}:(OI)(CI)M" /T /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls failed on $DataDir." }
}

# 4. Scheduled tasks. Built-in service accounts need no password; a named account runs without a stored
#    password (S4U), which is enough for local folders but not for network shares.
$logonType = if ($RunAsUser -like 'NT AUTHORITY\*') { 'ServiceAccount' } else { 'S4U' }
$principal = New-ScheduledTaskPrincipal -UserId $RunAsUser -LogonType $logonType -RunLevel Limited
$deskAction = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $app -Argument (
    "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $PSScriptRoot 'run-plant.ps1')`" " +
    "-Config `"$workspace`" -Port $Port -Poll $Poll")
$deskSettings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
$backupAction = New-ScheduledTaskAction -Execute $python -WorkingDirectory $app -Argument (
    "`"$(Join-Path $app 'app.py')`" --config `"$workspace`" --backup `"$(Join-Path $DataDir 'backups')`" " +
    "--keep $KeepBackups")
$backupSettings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Hours 1) -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
if ($PSCmdlet.ShouldProcess($deskTask, 'Register scheduled task (at startup, restarts on failure)')) {
    Register-ScheduledTask -TaskName $deskTask -Action $deskAction -Trigger (New-ScheduledTaskTrigger -AtStartup) `
        -Principal $principal -Settings $deskSettings -Force `
        -Description "Parts Ledger review desk on http://127.0.0.1:$Port for $workspace" | Out-Null
}
if ($PSCmdlet.ShouldProcess($backupTask, "Register scheduled task (daily at $BackupTime)")) {
    Register-ScheduledTask -TaskName $backupTask -Action $backupAction `
        -Trigger (New-ScheduledTaskTrigger -Daily -At $BackupTime) -Principal $principal -Settings $backupSettings `
        -Force -Description "Nightly copy of the Parts Ledger ledger, workspace and catalogue" | Out-Null
}
if ($PSCmdlet.ShouldProcess($deskTask, 'Restart the desk')) {
    Stop-ScheduledTask -TaskName $deskTask -ErrorAction SilentlyContinue
    Start-ScheduledTask -TaskName $deskTask
}

Write-Host ''
if ($WhatIfPreference) {
    Write-Host 'WhatIf: nothing was changed. Run again without -WhatIf to install.'
    return
}
Write-Host "Parts Ledger is set up for $workspace"
Write-Host "  Desk:     http://127.0.0.1:$Port (on this PC only)"
Write-Host "  Inbox:    $(Join-Path $DataDir 'inbox')"
Write-Host "  Exports:  $(Join-Path $DataDir 'exports')"
Write-Host "  Logs:     $(Join-Path $DataDir 'logs')"
Write-Host "  Backups:  $(Join-Path $DataDir 'backups') (daily at $BackupTime, newest $KeepBackups kept)"
Write-Host 'Next: fill in workspace.json and catalogue.csv, then follow the go-live checklist in docs/plant-install.md.'
