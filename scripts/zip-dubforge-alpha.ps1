param([Parameter(Mandatory)][string]$Source, [Parameter(Mandatory)][string]$Destination)

$ErrorActionPreference = 'Stop'
$sourcePath = (Resolve-Path -LiteralPath $Source).Path
$destinationPath = [IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath $destinationPath) { throw 'Choose a new archive path.' }

# Fixed entry timestamps keep the archive byte-stable for identical package content.
$stamp = [datetime]'2026-12-12T00:00:00Z'
Get-ChildItem -LiteralPath $sourcePath -Recurse -File | ForEach-Object {
    $_.LastWriteTimeUtc = $stamp
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory(
    $sourcePath, $destinationPath, [IO.Compression.CompressionLevel]::Optimal, $false)
Write-Output $destinationPath
