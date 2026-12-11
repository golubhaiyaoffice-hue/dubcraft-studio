param([string]$Python = 'python.exe', [switch]$Install)

$ErrorActionPreference = 'Stop'
$package = $PSScriptRoot
if (!(Test-Path -LiteralPath (Join-Path $package 'dubforge-alpha.txt'))) {
    $package = Split-Path -Parent $PSScriptRoot
    if (!(Test-Path -LiteralPath (Join-Path $package 'Cargo.toml')) -or
        !(Test-Path -LiteralPath (Join-Path $package 'backend/requirements.txt'))) {
        throw 'Run setup from the source checkout or the extracted alpha directory.'
    }
}
& $Python -c 'import sys; raise SystemExit(sys.version_info < (3, 11))'
if ($LASTEXITCODE -ne 0) { throw 'Choose a Python 3.11 or newer interpreter.' }
foreach ($binary in 'ffmpeg.exe','ffprobe.exe') {
    if (!(Get-Command $binary -ErrorAction SilentlyContinue)) { Write-Warning "$binary is missing from PATH." }
}
if ($Install) {
    $local = Join-Path $package '.venv'
    if (!(Test-Path -LiteralPath (Join-Path $local 'Scripts/python.exe'))) {
        & $Python -m venv $local
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the local environment. Extract the package to a writable folder.' }
    }
    & (Join-Path $local 'Scripts/python.exe') -m pip install -r (Join-Path $package 'backend/requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Backend dependency installation failed.' }
}
Write-Output 'Run DubCraft.exe and open Settings to check local setup.'
