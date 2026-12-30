$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Python = Join-Path $Root '.venv\Scripts\python.exe'
$Frontend = Join-Path $Root 'frontend'
$Url = 'http://127.0.0.1:8765'

if (-not (Test-Path $Python)) { throw 'Virtual environment not found. Run .\setup_windows.ps1 first.' }
if (-not (Test-Path (Join-Path $Frontend 'node_modules'))) { throw 'Frontend dependencies not found. Run .\setup_windows.ps1 first.' }

Push-Location $Frontend
try {
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed with exit code $LASTEXITCODE." }
}
finally { Pop-Location }

try {
    Invoke-WebRequest -Uri "$Url/api/health" -TimeoutSec 2 -UseBasicParsing | Out-Null
    Write-Host "Active Learning dashboard is already running at $Url"
}
catch {
    Write-Host 'Starting local FastAPI dashboard server...'
    Start-Process -FilePath $Python -ArgumentList @((Join-Path $Root 'run_dashboard.py')) -WorkingDirectory $Root -WindowStyle Hidden
    Start-Sleep -Seconds 2
}

Start-Process $Url
Write-Host "Active Learning Workbench: $Url"
