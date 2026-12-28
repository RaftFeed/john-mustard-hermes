# The only thing John's SSH key can start on this laptop (command= in the key file).
# Request: 'john-door-1 <base64 JSON>' as the SSH command, because Windows sshd now and then
# loses stdin. stdout: one JSON line, then one base64 line for file contents.
param([string]$State = 'C:\ProgramData\john-laptop')
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$utf8 = New-Object Text.UTF8Encoding($false)
$log = Join-Path $State 'log.jsonl'
$id = [guid]::NewGuid().ToString('N').Substring(0, 8)

function Write-Log($entry) {
    $entry = [ordered]@{ time = (Get-Date).ToString('yyyy-MM-ddTHH:mm:sszzz'); id = $id } + $entry
    # Several doors can write at the same moment, so wait for the file instead of failing.
    for ($try = 1; ; $try++) {
        try {
            if ((Test-Path -LiteralPath $log) -and (Get-Item -LiteralPath $log).Length -gt 5MB) {
                Move-Item -LiteralPath $log -Destination "$log.1" -Force
            }
            [IO.File]::AppendAllText($log, (ConvertTo-Json $entry -Compress) + "`n", $utf8)
            return
        } catch {
            if ($try -ge 100) { throw }
            Start-Sleep -Milliseconds (Get-Random -Minimum 20 -Maximum 80)
        }
    }
}

function Hide-Secret([string]$text) {
    $text = $text -replace '\b(gh[pousr]_|github_pat_|sk-|sk_|AIza|xox[abprs]-|hf_|npm_)[\w-]{12,}', '$1[disamarkan]'
    $text = $text -replace '(?i)\b((?:password|passwd|token|secret|api[_-]?key)["'']?\s*[:=]\s*["'']?)[^\s"'';]+', '$1[disamarkan]'
    if ($text.Length -gt 4000) { $text = $text.Substring(0, 4000) + '...' }
    $text
}

function Send-Reply($reply, [string]$data = '') {
    # Non-ASCII becomes \uXXXX, so the console code page cannot damage it.
    $json = [regex]::Replace((ConvertTo-Json $reply -Compress), '[^\x20-\x7e]',
        { param($m) '\u{0:x4}' -f [int][char]$m.Value })
    $out = [Console]::OpenStandardOutput()
    $bytes = [Text.Encoding]::ASCII.GetBytes("$json`n$data`n")
    $out.Write($bytes, 0, $bytes.Length)
    $out.Flush()
}

function Start-Limited([string]$file, [string]$arguments, [int]$timeout, [string]$inputFile) {
    $out = Join-Path $env:TEMP "john-$id.out"
    $err = Join-Path $env:TEMP "john-$id.err"
    $start = @{ FilePath = $file; ArgumentList = $arguments; NoNewWindow = $true; PassThru = $true
        RedirectStandardOutput = $out; RedirectStandardError = $err }
    if ($inputFile) { $start.RedirectStandardInput = $inputFile }
    try {
        $process = Start-Process @start
        $null = $process.Handle  # Without this, ExitCode stays empty.
        $finished = $process.WaitForExit($timeout * 1000)
        if ($finished) { $process.WaitForExit() } else { & taskkill.exe /PID $process.Id /T /F 2>&1 | Out-Null; Start-Sleep -Milliseconds 300 }
        $text = foreach ($path in $out, $err) {
            $stream = New-Object IO.FileStream($path, 'Open', 'Read', 'ReadWrite,Delete')
            try {
                # The end of a long output is the useful part.
                if ($stream.Length -gt 2MB) { $null = $stream.Seek(-2MB, 'End') }
                (New-Object IO.StreamReader($stream, $utf8)).ReadToEnd()
            } finally { $stream.Dispose() }
        }
        @{ exit = $(if ($finished) { $process.ExitCode } else { 124 }); out = $text[0]; err = $text[1] }
    } finally { Remove-Item -LiteralPath $out, $err -Force -ErrorAction SilentlyContinue }
}

function Save-Version([string]$path) {
    $folder = Join-Path $State 'versions'
    $null = New-Item -ItemType Directory -Force -Path $folder
    Copy-Item -LiteralPath $path -Destination (Join-Path $folder ((Get-Date -Format 'yyyyMMdd-HHmmss-') + "$id-" + (Split-Path $path -Leaf)))
    Get-ChildItem -LiteralPath $folder -File | Sort-Object Name -Descending | Select-Object -Skip 50 | Remove-Item -Force
}

try {
    if ($env:SSH_ORIGINAL_COMMAND -cnotmatch '^john-door-1 ([A-Za-z0-9+/=]+)$') {
        Write-Log @{ op = 'ditolak'; command = (Hide-Secret "$env:SSH_ORIGINAL_COMMAND") }
        Send-Reply @{ ok = $false; error = 'Akses langsung ditolak. Pakai perintah laptop di VPS.' }
        exit 1
    }
    $request = ConvertFrom-Json ([Text.Encoding]::ASCII.GetString([Convert]::FromBase64String($Matches[1])))
    $env:SSH_ORIGINAL_COMMAND = $null  # Commands started below do not need it.
    $op = [string]$request.op
    $path = [string]$request.path
    $watch = [Diagnostics.Stopwatch]::StartNew()
    # Written first, so a command that cuts the connection is still on record.
    if (-not $request.offset) {
        Write-Log @{ op = $op; path = $path; command = (Hide-Secret "$($request.command)$($request.query)") }
    }
    $data = ''
    switch ($op) {
        'status' {
            $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole('Administrators')
            $reply = @{ ok = $true; computer = $env:COMPUTERNAME; user = $env:USERNAME; admin = $admin }
        }
        'run' {
            $script = Join-Path $env:TEMP "john-$id.ps1"
            $folder = if ($path) { $path } else { $HOME }
            $body = "`$ProgressPreference = 'SilentlyContinue'`n[Console]::OutputEncoding = New-Object Text.UTF8Encoding(`$false)`n" +
                "Set-Location -LiteralPath '" + $folder.Replace("'", "''") + "' -ErrorAction Stop`n" +
                [string]$request.command + "`nif (`$LASTEXITCODE) { exit `$LASTEXITCODE }`n"
            try {
                [IO.File]::WriteAllText($script, $body, (New-Object Text.UTF8Encoding($true)))
                $limit = [Math]::Min([Math]::Max([int]$request.timeout, 1), 3600)
                $result = Start-Limited 'powershell.exe' "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$script`"" $limit
            } finally { Remove-Item -LiteralPath $script -Force -ErrorAction SilentlyContinue }
            $reply = @{ ok = $true } + $result
        }
        'recall' {
            $question = Join-Path $env:TEMP "john-$id.json"
            try {
                [IO.File]::WriteAllText($question, (ConvertTo-Json @{ path = $path; query = [string]$request.query } -Compress), $utf8)
                $env:PYTHONUTF8 = '1'
                $result = Start-Limited "$HOME\.agents\cache\brain-runtime\Scripts\python.exe" `
                    "`"$HOME\.agents\skills\brain\scripts\brain.py`" recall -" 60 $question
            } finally { Remove-Item -LiteralPath $question -Force -ErrorAction SilentlyContinue }
            $reply = @{ ok = $true } + $result
        }
        'read' {
            $stream = [IO.File]::Open($path, 'Open', 'Read', 'ReadWrite')
            try {
                $null = $stream.Seek([long]$request.offset, 'Begin')
                $buffer = New-Object byte[] 8MB
                $count = $stream.Read($buffer, 0, $buffer.Length)
                $data = [Convert]::ToBase64String($buffer, 0, $count)
                $reply = @{ ok = $true; size = $stream.Length; count = $count }
            } finally { $stream.Dispose() }
        }
        'fetch' {
            # The laptop downloads from the VPS: large input over stdin stalls in Windows sshd.
            $part = "$path.john-part"
            try {
                $client = New-Object Net.WebClient
                $client.Proxy = $null
                $client.DownloadFile([string]$request.url, $part)
                if ((Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash -ne $request.sha256) {
                    throw 'Berkas rusak saat dikirim; berkas lama tidak diubah.'
                }
                if (Test-Path -LiteralPath $path) { Save-Version $path }
                Move-Item -LiteralPath $part -Destination $path -Force
            } finally { Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue }
            $reply = @{ ok = $true }
        }
        default { throw "Operasi tidak dikenal: $op" }
    }
    if ($op -eq 'run' -or $op -eq 'recall') {
        Write-Log @{ op = "$op selesai"; exit = $reply.exit; seconds = [Math]::Round($watch.Elapsed.TotalSeconds, 1) }
    }
    Send-Reply $reply $data
} catch {
    try { Write-Log @{ op = 'gagal'; error = (Hide-Secret "$_") } } catch { }
    Send-Reply @{ ok = $false; error = "$_" }
    exit 1
}
