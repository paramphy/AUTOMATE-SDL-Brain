$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Frontend = Join-Path $Root 'frontend'

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw 'npm was not found. Install Node.js 20 or newer.'
}
if (-not (Test-Path (Join-Path $Frontend 'node_modules'))) {
    throw 'Frontend dependencies are missing. Run .\setup_windows.ps1 first.'
}

Push-Location $Frontend
try {
    Write-Host 'Starting Vite frontend at http://127.0.0.1:5173'
    Write-Host 'API requests are proxied to http://127.0.0.1:8765.'
    Write-Host 'Press Ctrl+C to stop the frontend.'
    npm run dev
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend exited with code $LASTEXITCODE."
    }
}
finally {
    Pop-Location
}
