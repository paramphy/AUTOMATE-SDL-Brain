$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Python = Join-Path $Root '.venv\Scripts\python.exe'
$Server = Join-Path $Root 'run_dashboard.py'

if (-not (Test-Path $Python)) {
    throw 'Python environment not found. Run .\setup_windows.ps1 first.'
}

Write-Host 'Starting FastAPI backend at http://127.0.0.1:8765'
Write-Host 'Press Ctrl+C to stop the backend.'
& $Python $Server
if ($LASTEXITCODE -ne 0) {
    throw "Backend exited with code $LASTEXITCODE."
}
