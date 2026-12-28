# Tombol mati: putuskan John dari laptop ini. Hanya on.ps1 di laptop yang bisa membukanya lagi.
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole('Administrators')
if (-not $admin) { Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""; exit }
# Block every port from the VPS, not only SSH: Remote Desktop and file sharing also listen there.
$from = @((Get-NetFirewallRule -Name JohnSSHAllow | Get-NetFirewallAddressFilter).RemoteAddress)
$six = & "$env:ProgramFiles\Tailscale\tailscale.exe" ip -6 $from[0] 2>$null
if ($six) { $from += "$six".Trim() }
Remove-NetFirewallRule -Name JohnBlockAll -ErrorAction SilentlyContinue
$null = New-NetFirewallRule -Name JohnBlockAll -DisplayName 'John diputus: blokir semua dari VPS' -Direction Inbound -Action Block -RemoteAddress $from
Disable-NetFirewallRule -Name JohnSSHAllow
Set-Service sshd -StartupType Disabled
Stop-Service sshd -Force
# Sessions that are already open outlive the service, so end them with everything they started.
Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'sshd*.exe' -or $_.CommandLine -like '*john-laptop*door.ps1*' } |
    ForEach-Object { & taskkill.exe /PID $_.ProcessId /T /F 2>&1 | Out-Null }
$left = @(Get-Process sshd* -ErrorAction SilentlyContinue).Count
$blocked = Get-NetFirewallRule -Name JohnBlockAll -ErrorAction SilentlyContinue
if ((Get-Service sshd).Status -eq 'Stopped' -and -not $left -and $blocked) { Write-Host 'John sudah diputus dari laptop ini.' -ForegroundColor Green }
else { Write-Host 'GAGAL memutus John. Matikan Tailscale atau Wi-Fi sekarang.' -ForegroundColor Red }
Read-Host 'Tekan Enter untuk menutup'
