$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$ExpectedEntry = [System.IO.Path]::GetFullPath((Join-Path $Root 'run_dashboard.py'))
$PidFile = Join-Path $Root 'data\.dashboard_api.pid'
$Port = 8765

function Get-ManagedDashboardProcess {
    param([int]$CandidatePid)

    if ($CandidatePid -le 0) { return $null }

    $ProcessInfo = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $CandidatePid" -ErrorAction SilentlyContinue
    if (-not $ProcessInfo -or [string]::IsNullOrWhiteSpace($ProcessInfo.CommandLine)) {
        return $null
    }

    # Only stop the dashboard entry point located in this repository.
    $EntryPattern = '(?i)(?:^|\s|")' + [regex]::Escape($ExpectedEntry) + '(?:"|\s|$)'
    if ($ProcessInfo.CommandLine -notmatch $EntryPattern) {
        return $null
    }

    return $ProcessInfo
}

$CandidatePids = @()

# Prefer the PID recorded by start_dashboard.ps1.
if (Test-Path $PidFile) {
    try {
        $RecordedPid = [int](Get-Content -Path $PidFile -Raw -ErrorAction Stop).Trim()
        if ($RecordedPid -gt 0) {
            $CandidatePids += $RecordedPid
        }
    }
    catch {
        Write-Warning 'The dashboard PID file is invalid. Checking the process listening on port 8765 instead.'
    }
}

# Also detect an instance started before PID tracking was added.
$ListenerPids = @()
try {
    $Connections = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop)
    $ListenerPids = @($Connections | ForEach-Object { [int]$_.OwningProcess })
}
catch {
    # Get-NetTCPConnection may not be available on older Windows installations.
}

if ($ListenerPids.Count -eq 0) {
    $Netstat = & "$env:SystemRoot\System32\netstat.exe" -ano -p tcp 2>$null
    foreach ($Line in $Netstat) {
        if ($Line -match "^\s*TCP\s+\S+:$Port\s+\S+\s+LISTENING\s+(\d+)\s*$") {
            $ListenerPids += [int]$Matches[1]
        }
    }
}

$CandidatePids += $ListenerPids
$CandidatePids = @($CandidatePids | Sort-Object -Unique)
$ManagedProcesses = @()

foreach ($CandidatePid in $CandidatePids) {
    $ManagedProcess = Get-ManagedDashboardProcess -CandidatePid $CandidatePid
    if ($ManagedProcess) {
        $ManagedProcesses += $ManagedProcess
    }
}

if ($ManagedProcesses.Count -eq 0) {
    if (Test-Path $PidFile) {
        Remove-Item -Path $PidFile -Force
    }

    if ($ListenerPids.Count -gt 0) {
        Write-Warning "Port $Port is in use, but its process does not belong to this repository. It was left running."
    }
    else {
        Write-Host 'No dashboard service from this repository is running.'
    }
    exit 0
}

foreach ($ManagedProcess in $ManagedProcesses) {
    $ServicePid = [int]$ManagedProcess.ProcessId
    Stop-Process -Id $ServicePid -Force -ErrorAction Stop
    Write-Host "Stopped dashboard service (PID $ServicePid)."
}

if (Test-Path $PidFile) {
    Remove-Item -Path $PidFile -Force
}
