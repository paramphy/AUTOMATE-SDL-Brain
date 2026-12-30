$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$BackendScript = Join-Path $Root 'start_backend.ps1'
$FrontendScript = Join-Path $Root 'start_frontend.ps1'
$CaddyScript = Join-Path $Root 'start_caddy.ps1'
$CaddyInstaller = Join-Path $Root 'install_caddy.ps1'
$Url = 'http://127.0.0.1:8080'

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

$Ready = $false
for ($Attempt = 0; $Attempt -lt 30; $Attempt++) {
    try {
        Invoke-WebRequest -Uri "$Url/" -TimeoutSec 2 -UseBasicParsing | Out-Null
        $HealthResponse = Invoke-WebRequest -Uri "$Url/api/health" -TimeoutSec 2 -UseBasicParsing
        $Health = $HealthResponse.Content | ConvertFrom-Json
        if ($Health.status -eq 'ok') {
            $Ready = $true
            break
        }
    }
    catch {
        Start-Sleep -Seconds 1
    }
}
Start-Process $Url
if (-not $Ready) {
    Write-Warning 'The combined URL did not become ready. Check the backend, frontend, and Caddy windows.'
}
Write-Host 'Development servers launched in separate PowerShell windows.'
Write-Host "Single URL: $Url"
Write-Host 'Caddy routes /api/* to FastAPI (8765) and all other paths to Vite (5173).'
Write-Host 'For debugging, the direct services remain available at 127.0.0.1:8765 and 127.0.0.1:5173.'
Write-Host 'Close each server window or press Ctrl+C there to stop it.'
