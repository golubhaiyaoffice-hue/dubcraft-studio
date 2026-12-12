param([Parameter(Mandatory)][string]$Destination)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$destinationPath = [IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath $destinationPath) { throw 'Choose a new package directory.' }
$exe = @('target/release/DubCraft.exe','target/release/filmcraft.exe',
         'target/debug/DubCraft.exe','target/debug/filmcraft.exe') | ForEach-Object {
    Get-Item -LiteralPath (Join-Path $repo $_) -ErrorAction SilentlyContinue
} | Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
if (!$exe) { throw 'Run cargo build --release -p filmcraft first.' }

New-Item -ItemType Directory -Path $destinationPath | Out-Null
Copy-Item -LiteralPath $exe.FullName -Destination (Join-Path $destinationPath "DubCraft.exe")
foreach ($name in 'LICENSE-MIT','LICENSE-APACHE','NOTICE','ATTRIBUTION.md') {
    Copy-Item -LiteralPath (Join-Path $repo $name) -Destination $destinationPath
}
$files = git -C $repo ls-files -- backend/forge backend/configs backend/requirements.txt scripts/backend.py
if ($LASTEXITCODE -ne 0) { throw 'Could not enumerate tracked backend files.' }
foreach ($name in $files) {
    $target = Join-Path $destinationPath $name
    New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo $name) -Destination $target
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'setup-dubforge-alpha.ps1') -Destination $destinationPath
Copy-Item -LiteralPath (Join-Path $repo 'docs/dubforge/INSTALL-v0.1.0-alpha.2.md') -Destination (Join-Path $destinationPath 'INSTALL.md')
Copy-Item -LiteralPath (Join-Path $repo 'docs/dubforge/RELEASE-NOTES-v0.1.0-alpha.2.md') -Destination (Join-Path $destinationPath 'RELEASE-NOTES.md')
$docs = Join-Path $destinationPath 'docs/dubforge'
$handover = Join-Path $docs 'handover'
New-Item -ItemType Directory -Path $handover -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $repo 'docs/dubforge/WINDOWS-ALPHA.md') -Destination $docs
Copy-Item -LiteralPath (Join-Path $repo 'docs/dubforge/MODEL-ADAPTERS.md') -Destination $docs
Copy-Item -LiteralPath (Join-Path $repo 'docs/dubforge/handover/03-MODEL-AND-HARDWARE-ARCHITECTURE.md') -Destination $handover
Set-Content -LiteralPath (Join-Path $destinationPath 'dubforge-alpha.txt') -Value 'DubCraft Studio Windows alpha'
Write-Output $destinationPath
