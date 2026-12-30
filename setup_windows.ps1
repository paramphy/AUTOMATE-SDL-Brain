$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Venv = Join-Path $Root '.venv'
$Python = Join-Path $Venv 'Scripts\python.exe'
$Frontend = Join-Path $Root 'frontend'

function Invoke-CheckedNative {
    param(
        [Parameter(Mandatory = $true)][string]$Description,
        [Parameter(Mandatory = $true)][scriptblock]$Command
    )
    Write-Host $Description
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "$Description failed with exit code $LASTEXITCODE."
    }
}

Write-Host 'Checking local development tools...'
try { $NodeVersion = (node --version).Trim() } catch { throw 'Node.js 20 or newer is required. Install the current LTS release from https://nodejs.org/ and rerun this script.' }
$NodeMajor = [int]($NodeVersion.TrimStart('v').Split('.')[0])
if ($NodeMajor -lt 20) { throw "Node.js 20 or newer is required. Found $NodeVersion." }
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw 'npm was not found. Reinstall Node.js with npm enabled.' }
if (-not (Get-Command py -ErrorAction SilentlyContinue)) { throw 'The Windows Python launcher (py) was not found. Install Python 3.12 with the launcher enabled.' }

Write-Host 'Creating standalone active-learning Python environment (Python 3.12)...'
if (-not (Test-Path $Python)) {
    Invoke-CheckedNative 'Create Python 3.12 virtual environment' { py -3.12 -m venv $Venv }
}
if (-not (Test-Path $Python)) {
    throw 'Could not create .venv. Install Python 3.12 and the Python launcher first.'
}

Invoke-CheckedNative 'Upgrade pip tooling' { & $Python -m pip install --upgrade pip setuptools wheel }
Invoke-CheckedNative 'Install CPU PyTorch' { & $Python -m pip install torch --index-url https://download.pytorch.org/whl/cpu }
Invoke-CheckedNative 'Install Python requirements' { & $Python -m pip install -r (Join-Path $Root 'requirements.txt') }
Invoke-CheckedNative 'Check Python dependencies' { & $Python -m pip check }

Write-Host 'Installing React + TypeScript dashboard dependencies...'
Push-Location $Frontend
try {
    Invoke-CheckedNative 'Install frontend npm dependencies' { npm install }
    Invoke-CheckedNative 'Build React dashboard' { npm run build }
}
finally {
    Pop-Location
}

Write-Host ''
Write-Host 'Setup complete. Next:'
Write-Host '  1. Edit config.yaml to match your CSV columns.'
Write-Host '  2. Launch dashboard: .\start_dashboard.ps1'
Write-Host '  3. Enter the full candidate CSV path on the Candidate Pool or Overview page.'
Write-Host '  4. Start the worker from the dashboard.'
Write-Host '  5. Development: use .\start_dev.ps1, or run start_backend.ps1 and start_frontend.ps1 separately.'
Write-Host '  5. Development mode: use .\start_dev.ps1 (or start_backend.ps1 and start_frontend.ps1 separately).'
