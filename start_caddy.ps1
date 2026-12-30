$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Config = Join-Path $Root 'Caddyfile'
$Installer = Join-Path $Root 'install_caddy.ps1'
$CaddyExe = Join-Path $Root 'tools\caddy\caddy.exe'
$Url = 'http://127.0.0.1:8080'

if (-not (Test-Path $Config)) {
    throw "Caddyfile not found: $Config"
}
if (-not (Test-Path $Installer)) {
    throw "Caddy installer not found: $Installer"
}

# Installs the pinned local binary when it is missing or out of date.
& $Installer
if (-not (Test-Path $CaddyExe)) {
    throw "Caddy executable was not installed: $CaddyExe"
}

Write-Host "Validating Caddy configuration: $Config"
& $CaddyExe validate --config $Config --adapter caddyfile
if ($LASTEXITCODE -ne 0) {
    throw "Caddy configuration validation failed with exit code $LASTEXITCODE."
}

Write-Host "Starting Caddy at $Url"
Write-Host 'Routes /api/* to FastAPI (8765) and all other paths to Vite (5173).'
Write-Host 'Press Ctrl+C to stop Caddy.'
& $CaddyExe run --config $Config --adapter caddyfile
if ($LASTEXITCODE -ne 0) {
    throw "Caddy exited with code $LASTEXITCODE."
}
