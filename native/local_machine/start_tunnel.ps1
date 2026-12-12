param(
    [Parameter(Mandatory=$true)][string]$VpsHost,
    [Parameter(Mandatory=$true)][string]$VpsUser,
    [Parameter(Mandatory=$true)][string[]]$AllowRoots,
    [Parameter(Mandatory=$true)][string]$Token,
    [int]$Port = 4720,
    [int]$SshPort = 22
)

$ErrorActionPreference = 'Stop'
$AgentScript = Join-Path $PSScriptRoot 'bridge_daemon.py'
$RootArgs = @()
foreach ($Root in $AllowRoots) {
    $RootArgs += '--allow-root'
    $RootArgs += $Root
}

$env:JOHN_LOCAL_BRIDGE_TOKEN = $Token
$AgentProc = Start-Process -FilePath 'python' -ArgumentList (@($AgentScript, '--port', $Port) + $RootArgs) -PassThru -WindowStyle Hidden

try {
    Write-Host "Local daemon started (PID $($AgentProc.Id)) on 127.0.0.1:$Port"
    Write-Host "Opening reverse SSH tunnel to ${VpsUser}@${VpsHost} (127.0.0.1:$Port)..."
    & ssh -N -p $SshPort -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -R "127.0.0.1:${Port}:127.0.0.1:${Port}" "${VpsUser}@${VpsHost}"
}
finally {
    if ($AgentProc -and -not $AgentProc.HasExited) {
        Stop-Process -Id $AgentProc.Id -Force -ErrorAction SilentlyContinue
    }
}
