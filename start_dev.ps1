$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$BackendScript = Join-Path $Root 'start_backend.ps1'
$FrontendScript = Join-Path $Root 'start_frontend.ps1'

if (-not (Test-Path (Join-Path $Root '.venv\Scripts\python.exe'))) {
    throw 'Python environment not found. Run .\setup_windows.ps1 first.'
}
if (-not (Test-Path (Join-Path $Root 'frontend\node_modules'))) {
    throw 'Frontend dependencies are missing. Run .\setup_windows.ps1 first.'
}

$Shell = if (Get-Command pwsh.exe -ErrorAction SilentlyContinue) { 'pwsh.exe' } else { 'powershell.exe' }
$BackendArgs = '-NoExit -ExecutionPolicy Bypass -File "' + $BackendScript + '"'
$FrontendArgs = '-NoExit -ExecutionPolicy Bypass -File "' + $FrontendScript + '"'
Start-Process -FilePath $Shell -ArgumentList $BackendArgs
Start-Process -FilePath $Shell -ArgumentList $FrontendArgs
Start-Sleep -Seconds 2
Start-Process 'http://127.0.0.1:5173'
Write-Host 'Development servers launched in separate PowerShell windows.'
Write-Host 'Frontend: http://127.0.0.1:5173'
Write-Host 'Backend:  http://127.0.0.1:8765'
Write-Host 'Close each server window or press Ctrl+C there to stop it.'
