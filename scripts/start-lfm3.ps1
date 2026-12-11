param(
    [string]$Server = "llama-server.exe",
    [string]$Model,
    [string]$Projector,
    [int]$Port = 9937
)
$ErrorActionPreference = "Stop"
if (!$Model -and !$Projector) {
    $hub = if ($env:HF_HUB_CACHE) { $env:HF_HUB_CACHE } elseif ($env:HF_HOME) {
        Join-Path $env:HF_HOME 'hub'
    } else { Join-Path $env:USERPROFILE '.cache/huggingface/hub' }
    $cache = Join-Path $hub 'models--LiquidAI--LFM3-Omni-2B-GGUF'
    $ref = (Get-Content -LiteralPath (Join-Path $cache 'refs/main') -Raw).Trim()
    $snapshot = Join-Path $cache "snapshots/$ref"
    $Model = Join-Path $snapshot 'LFM3-Omni-2B-Q8_0.gguf'
    $Projector = Join-Path $snapshot 'mmproj-LFM3-Omni-2B-Q8_0.gguf'
}
if (!$Model -or !$Projector -or !(Test-Path -LiteralPath $Model -PathType Leaf) -or !(Test-Path -LiteralPath $Projector -PathType Leaf)) {
    throw "Pass the installed LFM3 model and projector paths."
}
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "The selected local port is already in use."
}
$executable = (Get-Command $Server -ErrorAction Stop).Source
& $executable -m $Model --mmproj $Projector --host 127.0.0.1 --port $Port -c 32768 -np 1 -ngl 99
exit $LASTEXITCODE
