# Restart the panel on both V100 servers, open the local tunnel to the
# first server, then keep one colored status line for both panel GET checks.
# Ctrl+C stops this window only. The local tunnel and remote panels keep running.
# Transcription is not stopped.
#
# Remote commands stay on one line. A Windows checkout of this file uses CRLF,
# and a multiline bash string would then contain \r (cd: YuE2\r).

$ErrorActionPreference = "Continue"
$RepoDir = $PSScriptRoot
Set-Location $RepoDir

$servers = @(
    @{ Name = "34456"; Key = "C:/Users/c00871154/.ssh/Saxphone.pem"; Port = "34456" },
    @{ Name = "34178"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "34178" }
)
$sshOpts = @("-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=8", "-o", "LogLevel=ERROR")
$start = 'ps -eo pid,args | awk ''/v100_panel.py/ && !/awk/ {print $1}'' | xargs -r kill >/dev/null 2>&1 || true; cd /home/ma-user/work/YuE2 && mkdir -p /cache/yue2_panel && { nohup env PYTHONPATH=src python public/v100_panel.py >> /cache/yue2_panel/panel.log 2>&1 < /dev/null & }; echo started'
$probe = 'code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 3 http://127.0.0.1:8765/ || true); if [ -z "$code" ]; then code=fail; fi; printf %s "$code"'

$script:QuietLine = $false

function End-QuietLine {
    if ($script:QuietLine) {
        Write-Host ""
        $script:QuietLine = $false
    }
}

function Write-StatusLine($Rows) {
    $stamp = Get-Date -Format "HH:mm:ss"
    $width = 72
    Write-Host ("`r" + (" " * $width)) -NoNewline
    Write-Host "`r[$stamp]" -NoNewline -ForegroundColor DarkGray
    $used = 10
    $first = $true
    foreach ($row in $Rows) {
        $sep = " | "
        if ($first) { $sep = " " }
        $first = $false
        $color = "Red"
        if ($row.Code -eq "200") { $color = "Green" }
        $bit = "$($row.Name) GET $($row.Code)"
        Write-Host $sep -NoNewline -ForegroundColor DarkGray
        Write-Host $bit -NoNewline -ForegroundColor $color
        $used += $sep.Length + $bit.Length
    }
    if ($used -lt $width) {
        Write-Host (" " * ($width - $used)) -NoNewline
    }
    $script:QuietLine = $true
}

foreach ($server in $servers) {
    End-QuietLine
    Write-Host "Restarting panel on $($server.Name)..." -ForegroundColor Cyan
    & ssh -i $server.Key -p $server.Port @sshOpts "ma-user@10.155.175.163" $start
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Panel restart failed on $($server.Name)" -ForegroundColor Red
    } else {
        Write-Host "Panel started on $($server.Name)" -ForegroundColor Green
    }
}

$listen = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique
if ($listen) {
    $tunnelPid = $listen | Select-Object -First 1
    Write-Host "127.0.0.1:8765 is already open, pid $tunnelPid" -ForegroundColor Green
} else {
    $proc = Start-Process -FilePath ssh -WindowStyle Hidden -PassThru -ArgumentList @(
        "-i", "C:/Users/c00871154/.ssh/Saxphone.pem",
        "-p", "34456",
        "-N",
        "-o", "ExitOnForwardFailure=yes",
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=no",
        "-L", "8765:127.0.0.1:8765",
        "ma-user@10.155.175.163"
    )
    Start-Sleep -Seconds 1
    if ($proc.HasExited) {
        throw "SSH tunnel exited immediately."
    }
    Write-Host "Tunnel pid $($proc.Id). Open http://127.0.0.1:8765" -ForegroundColor Green
}

Write-Host "Checking both panels on one line. Ctrl+C leaves the tunnel and remote panels running." -ForegroundColor Cyan
Start-Sleep -Seconds 2
try {
    while ($true) {
        $rows = @()
        foreach ($server in $servers) {
            $raw = & ssh -i $server.Key -p $server.Port @sshOpts "ma-user@10.155.175.163" $probe 2>$null | Out-String
            $code = $raw.Trim()
            if ($code -notmatch '^[0-9]{3}$') { $code = "fail" }
            $rows += @{ Name = $server.Name; Code = $code }
        }
        Write-StatusLine $rows
        Start-Sleep -Seconds 3
    }
} finally {
    End-QuietLine
    Write-Host "Status loop stopped. Tunnel and remote panels are still running." -ForegroundColor Yellow
}
