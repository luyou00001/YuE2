# Restart the panel on both V100 servers, open the local tunnel to the
# first server, then keep one status line for both panel GET checks.
# Ctrl+C stops this window and the local tunnel. Remote panels keep running.
# Transcription is not stopped.

$ErrorActionPreference = "Continue"
$RepoDir = $PSScriptRoot
Set-Location $RepoDir

$servers = @(
    @{ Name = "34456"; Key = "C:/Users/c00871154/.ssh/Saxphone.pem"; Port = "34456" },
    @{ Name = "34178"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "34178" }
)
$start = @'
ps -eo pid,args | awk '/v100_panel.py/ && !/awk/ {print $1}' | xargs -r kill
cd /home/ma-user/work/YuE2
mkdir -p /cache/yue2_panel
nohup env PYTHONPATH=src python public/v100_panel.py >> /cache/yue2_panel/panel.log 2>&1 &
'@
foreach ($server in $servers) {
    Write-Host "Restarting panel on $($server.Name)..."
    ssh -i $server.Key -p $server.Port -o StrictHostKeyChecking=no -o ConnectTimeout=8 "ma-user@10.155.175.163" $start
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Panel restart failed on $($server.Name)"
    }
}

$listen = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique
if ($listen) {
    $tunnelPid = $listen | Select-Object -First 1
    Write-Host "127.0.0.1:8765 is already open, pid $tunnelPid"
} else {
    $proc = Start-Process -FilePath ssh -WindowStyle Hidden -PassThru -ArgumentList @(
        "-i", "C:/Users/c00871154/.ssh/Saxphone.pem",
        "-p", "34456",
        "-N",
        "-o", "ExitOnForwardFailure=yes",
        "-o", "StrictHostKeyChecking=no",
        "-L", "8765:127.0.0.1:8765",
        "ma-user@10.155.175.163"
    )
    Start-Sleep -Seconds 1
    if ($proc.HasExited) {
        throw "SSH tunnel exited immediately."
    }
    $tunnelPid = $proc.Id
    Write-Host "Tunnel pid $tunnelPid. Open http://127.0.0.1:8765"
}

$probe = @'
code=$(curl -fsS -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8765/ || true)
if [ -z "$code" ]; then code=fail; fi
printf '%s' "$code"
'@
Write-Host "Checking both panels. Ctrl+C leaves the remote panels running."
try {
    while ($true) {
        $parts = @()
        foreach ($server in $servers) {
            $code = ssh -i $server.Key -p $server.Port -o StrictHostKeyChecking=no -o ConnectTimeout=8 "ma-user@10.155.175.163" $probe
            if (-not $code) { $code = "fail" }
            $parts += "$($server.Name) GET $code"
        }
        $stamp = Get-Date -Format "HH:mm:ss"
        $line = "[$stamp] " + ($parts -join " | ")
        if ($line.Length -lt 78) { $line = $line.PadRight(78) }
        Write-Host "`r$line" -NoNewline
        Start-Sleep -Seconds 3
    }
} finally {
    Write-Host ""
    Write-Host "Status loop stopped. Remote panels are still running."
}
