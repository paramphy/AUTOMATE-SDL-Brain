$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$BackendScript = Join-Path $Root 'start_backend.ps1'
$FrontendScript = Join-Path $Root 'start_frontend.ps1'
$CaddyScript = Join-Path $Root 'start_caddy.ps1'
$CaddyInstaller = Join-Path $Root 'install_caddy.ps1'
$Url = 'http://127.0.0.1:8080'
$BackendUrl = 'http://127.0.0.1:8765/api/health'
$FrontendUrl = 'http://127.0.0.1:5173/'

if (-not (Test-Path (Join-Path $Root '.venv\Scripts\python.exe'))) {
    throw 'Python environment not found. Run .\setup_windows.ps1 first.'
}
if (-not (Test-Path (Join-Path $Root 'frontend\node_modules'))) {
    throw 'Frontend dependencies are missing. Run .\setup_windows.ps1 first.'
}

# Download and verify Caddy before opening the three service windows.
& $CaddyInstaller
if (-not (Test-Path (Join-Path $Root 'tools\caddy\caddy.exe'))) {
    throw 'Caddy runtime is missing after installation.'
}

$Shell = if (Get-Command pwsh.exe -ErrorAction SilentlyContinue) { 'pwsh.exe' } else { 'powershell.exe' }
$BackendArgs = '-NoExit -ExecutionPolicy Bypass -File "' + $BackendScript + '"'
$FrontendArgs = '-NoExit -ExecutionPolicy Bypass -File "' + $FrontendScript + '"'
$CaddyArgs = '-NoExit -ExecutionPolicy Bypass -File "' + $CaddyScript + '"'

Start-Process -FilePath $Shell -ArgumentList $BackendArgs
Start-Process -FilePath $Shell -ArgumentList $FrontendArgs
Start-Process -FilePath $Shell -ArgumentList $CaddyArgs

$BackendReady = $false
$FrontendReady = $false
$CaddyReady = $false

for ($Attempt = 0; $Attempt -lt 30; $Attempt++) {
    try {
        $HealthResponse = Invoke-WebRequest -Uri $BackendUrl -TimeoutSec 2 -UseBasicParsing
        $Health = $HealthResponse.Content | ConvertFrom-Json
        $BackendReady = ($Health.status -eq 'ok')
    }
    catch {
        $BackendReady = $false
    }

    try {
        Invoke-WebRequest -Uri $FrontendUrl -TimeoutSec 2 -UseBasicParsing | Out-Null
        $FrontendReady = $true
    }
    catch {
        $FrontendReady = $false
    }

    if ($BackendReady -and $FrontendReady) {
        try {
            Invoke-WebRequest -Uri "$Url/api/health" -TimeoutSec 2 -UseBasicParsing | Out-Null
            Invoke-WebRequest -Uri "$Url/" -TimeoutSec 2 -UseBasicParsing | Out-Null
            $CaddyReady = $true
            break
        }
        catch {
            $CaddyReady = $false
        }
    }
    Start-Sleep -Seconds 1
}

if ($CaddyReady) {
    Start-Process $Url
    Write-Host 'Development servers are ready.'
    Write-Host "Single URL: $Url"
}
else {
    Write-Warning 'The combined development URL did not become ready. The browser was not opened.'
    Write-Host "FastAPI ready: $BackendReady ($BackendUrl)"
    Write-Host "Vite ready:    $FrontendReady ($FrontendUrl)"
    Write-Host "Caddy ready:   $CaddyReady ($Url)"
    if (-not $FrontendReady) {
        Write-Host 'Vite did not respond. Check the frontend PowerShell window for npm/Vite startup errors.'
    }
    if (-not $BackendReady) {
        Write-Host 'FastAPI did not respond. Check the backend PowerShell window for startup errors.'
    }
    if ($BackendReady -and $FrontendReady -and -not $CaddyReady) {
        Write-Host 'Both application services respond directly; check the Caddy PowerShell window.'
    }
}

Write-Host 'Development servers were launched in separate PowerShell windows.'
Write-Host 'Caddy routes /api/* to FastAPI (8765) and all other paths to Vite (5173).'
Write-Host 'For debugging, the direct services remain available at 127.0.0.1:8765 and 127.0.0.1:5173.'
Write-Host 'Close each server window or press Ctrl+C there to stop it.'
