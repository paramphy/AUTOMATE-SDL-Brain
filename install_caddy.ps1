$ErrorActionPreference = 'Stop'

$Version = '2.11.9'
$Root = $PSScriptRoot
$InstallDirectory = Join-Path $Root 'tools\caddy'
$CaddyExe = Join-Path $InstallDirectory 'caddy.exe'
$VersionFile = Join-Path $InstallDirectory 'version.txt'

# Hashes pin the official upstream Windows archives. SHA-512 values are
# published in the Scoop Caddy manifest; x64 also has a published SHA-256.
$Builds = @{
    X64 = @{
        Url = "https://github.com/caddyserver/caddy/releases/download/v$Version/caddy_$($Version)_windows_amd64.zip"
        Sha512 = '98753d5d42650383d00619ac70917a217141f9e92314185bf6c1b8b439cfcfdf8393da0ebb4675c8cb3b23d29a19aabe99dc5aca64fa1bfc3a1ba22509b06871'
        Sha256 = 'AD93112D335EE687100C4C9F11BCED16CA590377976B7FE7883882B9E797E472'
    }
    Arm64 = @{
        Url = "https://github.com/caddyserver/caddy/releases/download/v$Version/caddy_$($Version)_windows_arm64.zip"
        Sha512 = 'db5993910787c83ddb4b42b39c01d987b929f25bbf3b9a497090f2722ec96d140203c17ae8bbaceef2528195c31ebe8a52e043d25448e453b8e98153670eb9c8'
        Sha256 = $null
    }
}

$ArchitectureName = ''
try {
    $ArchitectureName = [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()
}
catch {
    # Compatibility fallback for older Windows PowerShell / .NET runtimes.
    $NativeArchitecture = $env:PROCESSOR_ARCHITEW6432
    if (-not $NativeArchitecture) {
        $NativeArchitecture = $env:PROCESSOR_ARCHITECTURE
    }
    if ($NativeArchitecture -match 'ARM64') {
        $ArchitectureName = 'Arm64'
    }
    elseif ($NativeArchitecture -match 'AMD64') {
        $ArchitectureName = 'X64'
    }
}

if ($ArchitectureName -eq 'X64') {
    $Build = $Builds.X64
}
elseif ($ArchitectureName -eq 'Arm64') {
    $Build = $Builds.Arm64
}
else {
    throw "Bundled Caddy supports Windows x64 and ARM64. Detected: $ArchitectureName."
}

if (Test-Path $CaddyExe) {
    $InstalledVersion = ''
    if (Test-Path $VersionFile) {
        $InstalledVersion = (Get-Content -Path $VersionFile -Raw).Trim()
    }
    if ($InstalledVersion -eq $Version) {
        Write-Host "Caddy v$Version is already available at $CaddyExe"
        return
    }

    # A manually copied executable is accepted only if its own version agrees.
    try {
        $VersionOutput = (& $CaddyExe version 2>&1 | Out-String)
        if ($LASTEXITCODE -eq 0 -and $VersionOutput -match [regex]::Escape("v$Version")) {
            Set-Content -Path $VersionFile -Value $Version -Encoding ascii
            Write-Host "Caddy v$Version is already available at $CaddyExe"
            return
        }
    }
    catch {
        # Replace an invalid or unrecognized local executable below.
    }
}

New-Item -ItemType Directory -Path $InstallDirectory -Force | Out-Null
# Remove the old temporary filename from earlier installer versions.
Remove-Item -Path (Join-Path $InstallDirectory 'caddy.exe.new') -Force -ErrorAction SilentlyContinue
$TemporaryDirectory = Join-Path ([System.IO.Path]::GetTempPath()) ("caddy-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $TemporaryDirectory -Force | Out-Null

try {
    $Archive = Join-Path $TemporaryDirectory 'caddy.zip'
    $ExtractDirectory = Join-Path $TemporaryDirectory 'extracted'

    Write-Host "Downloading official Caddy v$Version for Windows $ArchitectureName..."
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    }
    catch {
        # Newer PowerShell versions use modern TLS defaults.
    }
    Invoke-WebRequest -Uri $Build.Url -OutFile $Archive -UseBasicParsing

    $ActualSha512 = (Get-FileHash -Path $Archive -Algorithm SHA512).Hash.ToLowerInvariant()
    if ($ActualSha512 -ne $Build.Sha512) {
        throw "Caddy archive SHA-512 mismatch. Expected $($Build.Sha512), got $ActualSha512."
    }

    if ($Build.Sha256) {
        $ActualSha256 = (Get-FileHash -Path $Archive -Algorithm SHA256).Hash.ToUpperInvariant()
        if ($ActualSha256 -ne $Build.Sha256) {
            throw "Caddy archive SHA-256 mismatch. Expected $($Build.Sha256), got $ActualSha256."
        }
    }

    Expand-Archive -Path $Archive -DestinationPath $ExtractDirectory -Force
    $ExtractedExe = Join-Path $ExtractDirectory 'caddy.exe'
    if (-not (Test-Path $ExtractedExe)) {
        throw 'The verified Caddy archive did not contain caddy.exe at its root.'
    }

    $StagedExe = Join-Path $InstallDirectory 'caddy.new.exe'
    Copy-Item -Path $ExtractedExe -Destination $StagedExe -Force

    # Verify the executable version before replacing any existing copy.
    $StagedVersion = (& $StagedExe version 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0 -or $StagedVersion -notmatch [regex]::Escape("v$Version")) {
        Remove-Item -Path $StagedExe -Force -ErrorAction SilentlyContinue
        throw "Downloaded Caddy reported an unexpected version: $StagedVersion"
    }

    Move-Item -Path $StagedExe -Destination $CaddyExe -Force
    Set-Content -Path $VersionFile -Value $Version -Encoding ascii
    Write-Host "Installed Caddy v$Version at $CaddyExe"
}
finally {
    Remove-Item -Path $TemporaryDirectory -Recurse -Force -ErrorAction SilentlyContinue
}
