# Tombol mati: putuskan John dari laptop ini. Hanya on.ps1 di laptop yang bisa membukanya lagi.
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole('Administrators')
if (-not $admin) { Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""; exit }
Disable-NetFirewallRule -Name JohnSSHAllow
Set-Service sshd -StartupType Disabled
Stop-Service sshd -Force
# Sessions that are already open outlive the service, so end them with everything they started.
Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'sshd*.exe' -or $_.CommandLine -like '*john-laptop*door.ps1*' } |
    ForEach-Object { & taskkill.exe /PID $_.ProcessId /T /F 2>&1 | Out-Null }
$left = @(Get-Process sshd* -ErrorAction SilentlyContinue).Count
if ((Get-Service sshd).Status -eq 'Stopped' -and -not $left) { Write-Host 'John sudah diputus dari laptop ini.' -ForegroundColor Green }
else { Write-Host 'GAGAL memutus John. Matikan Tailscale atau Wi-Fi sekarang.' -ForegroundColor Red }
Read-Host 'Tekan Enter untuk menutup'
