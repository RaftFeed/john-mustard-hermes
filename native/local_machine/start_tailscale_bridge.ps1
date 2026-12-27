param(
    [Parameter(Mandatory=$true)][string[]]$AllowRoots,
    [Parameter(Mandatory=$true)][string]$Token,
    [string]$BindHost = '',
    [int]$Port = 4720,
    [string]$StateDir = "$HOME\.agents\cache\john-laptop",
    [string]$BrainPython = "$HOME\.agents\cache\brain-runtime\Scripts\python.exe",
    [string]$BrainScript = "$HOME\.agents\skills\brain\scripts\brain.py"
)

$ErrorActionPreference = 'Stop'
if (-not $BindHost) {
    $tsIp = (& tailscale ip -4 2>$null | Select-Object -First 1)
    if (-not $tsIp) {
        throw "Tailscale IPv4 tidak ditemukan. Pastikan Tailscale aktif atau isi -BindHost."
    }
    $BindHost = $tsIp.Trim()
}

$AgentScript = Join-Path $PSScriptRoot 'bridge_daemon.py'
$ArgsList = @($AgentScript, '--host', $BindHost, '--port', $Port, '--state-dir', $StateDir)
foreach ($Root in $AllowRoots) {
    $ArgsList += '--allow-root'
    $ArgsList += $Root
}
if ((Test-Path $BrainPython) -and (Test-Path $BrainScript)) {
    $ArgsList += @('--brain-python', $BrainPython, '--brain-script', $BrainScript)
}

$env:JOHN_LOCAL_BRIDGE_TOKEN = $Token
Write-Host "Starting John Tailscale bridge on http://${BindHost}:${Port} (state: $StateDir)..."
Write-Host "Kill switch: New-Item '$StateDir\remote.disabled' -ItemType File -Force"
& python @ArgsList
