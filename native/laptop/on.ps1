# Buka lagi akses John setelah off.ps1.
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole('Administrators')
if (-not $admin) { Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""; exit }
Set-Service sshd -StartupType Automatic
Start-Service sshd
Enable-NetFirewallRule -Name JohnSSHAllow
Remove-NetFirewallRule -Name JohnBlockAll -ErrorAction SilentlyContinue
Write-Host "Akses John menyala lagi (sshd: $((Get-Service sshd).Status))." -ForegroundColor Green
Read-Host 'Tekan Enter untuk menutup'
