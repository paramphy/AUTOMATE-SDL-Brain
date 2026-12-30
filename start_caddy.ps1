$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Config = Join-Path $Root 'Caddyfile'
$Url = 'http://127.0.0.1:8080'

$CaddyCommand = Get-Command caddy -ErrorAction SilentlyContinue
if (-not $CaddyCommand) {
    throw 'Caddy was not found on PATH. Install Caddy first; see the Caddy installation section in README.md.'
}
if (-not (Test-Path $Config)) {
    throw "Caddyfile not found: $Config"
}

$CaddyExe = $CaddyCommand.Source
if (-not $CaddyExe) { $CaddyExe = $CaddyCommand.Name }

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
