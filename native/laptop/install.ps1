# Dijalankan sekali oleh Lord Rafid sebagai administrator. -Undo mengembalikan berkas kunci semula.
param([switch]$Undo, [string]$From = '100.80.90.77')
$ErrorActionPreference = 'Stop'
$target = 'C:\ProgramData\john-laptop'
$keys = 'C:\ProgramData\ssh\administrators_authorized_keys'
$backup = "$keys.sebelum-john-laptop"
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole('Administrators')
if (-not $admin) {
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -From $From$(if ($Undo) { ' -Undo' })"
    exit
}
try {
    if ($Undo) {
        [IO.File]::WriteAllBytes($keys, [IO.File]::ReadAllBytes($backup))
        Write-Host 'Kunci dikembalikan seperti semula.' -ForegroundColor Green
        return
    }
    $null = New-Item -ItemType Directory -Force -Path $target
    # Readable for the owner, writable only for administrators.
    & icacls.exe $target /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "${env:USERNAME}:(OI)(CI)RX" | Out-Null
    if ($LASTEXITCODE) { throw 'Izin folder gagal dipasang.' }
    foreach ($name in 'door.ps1', 'off.ps1', 'on.ps1') { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $target -Force }

    $lines = [IO.File]::ReadAllLines($keys)
    $found = @($lines | Where-Object { $_ -match 'ssh-ed25519\s+\S+' -and $_ -notmatch '^\s*#' })
    if ($found.Count -ne 1) { throw "Harus ada tepat satu kunci ed25519, ditemukan $($found.Count). Tidak ada yang diubah." }
    if (-not (Test-Path -LiteralPath $backup)) { [IO.File]::WriteAllBytes($backup, [IO.File]::ReadAllBytes($keys)) }
    $key = [regex]::Match($found[0], 'ssh-ed25519\s+\S+.*$').Value
    $door = 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File C:/ProgramData/john-laptop/door.ps1'
    $line = "restrict,from=`"$From`",command=`"$door`" $key"
    # WriteAllText keeps the file's permissions; sshd refuses a file others can write.
    [IO.File]::WriteAllText($keys, (($lines | ForEach-Object { if ($_ -eq $found[0]) { $line } else { $_ } }) -join "`n") + "`n")

    $shell = New-Object -ComObject WScript.Shell
    foreach ($item in @(@('Putuskan John.lnk', 'off.ps1'), @('Sambungkan John.lnk', 'on.ps1'))) {
        $link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) $item[0]))
        $link.TargetPath = 'powershell.exe'
        $link.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$target\$($item[1])`""
        $link.Save()
    }
    Write-Host 'Terpasang. Dua tombol ada di Desktop: Putuskan John dan Sambungkan John.' -ForegroundColor Green
} catch {
    Write-Host "GAGAL: $_" -ForegroundColor Red
} finally { Read-Host 'Tekan Enter untuk menutup' }
