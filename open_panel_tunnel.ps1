# Restart the panel on every server in public/v100_servers.json, open the
# local tunnel to the view server, then keep one colored status line per server.
# Ctrl+C stops this window only. The local tunnel and remote panels keep running.
# Transcription is not stopped.
#
# -RestartOnly does the restart and the tunnel, then returns. sync_to_linux.ps1
# uses that so a sync does not sit in this status loop.
#
# Remote commands stay on one line. A Windows checkout of this file uses CRLF,
# and a multiline bash string would then contain \r (cd: YuE2\r).

param(
    [switch]$RestartOnly
)

$ErrorActionPreference = "Continue"
$RepoDir = $PSScriptRoot
Set-Location $RepoDir

. (Join-Path $RepoDir "v100_servers.ps1")
$servers = @(Get-V100Servers)
$view = Get-V100Host $servers
Publish-V100Down $view
$sshOpts = @("-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=8", "-o", "LogLevel=ERROR")
# __ID__ becomes node-<port>. The panel reads its name from /cache/yue2_panel/machine_id.
# Without that file a wiped /cache makes the panel call itself "local", and the view
# panel then never sees its status or diagnostics.
$startTemplate = 'ps -ww -eo pid,args | awk ''/v100_panel.py/ && !/awk/ {print $1}'' | xargs -r kill >/dev/null 2>&1 || true; if command -v fuser >/dev/null 2>&1; then fuser -k 8765/tcp >/dev/null 2>&1 || true; else ss -lptnH sport = :8765 | grep -o ''pid=[0-9]*'' | cut -d= -f2 | xargs -r kill >/dev/null 2>&1 || true; fi; sleep 1; cd /home/ma-user/work/YuE2 && mkdir -p /cache/yue2_panel && printf ''%s\n'' __ID__ > /cache/yue2_panel/machine_id && { nohup env PYTHONPATH=src python public/v100_panel.py >> /cache/yue2_panel/panel.log 2>&1 < /dev/null & }; echo started'
$probe = 'code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 3 http://127.0.0.1:8765/ || true); if [ -z "$code" ]; then code=fail; fi; printf %s "$code"'

$script:StatusLines = 0

function Enable-VirtualTerminal {
    try {
        $sig = @'
using System;
using System.Runtime.InteropServices;
public class VtMode {
  [DllImport("kernel32.dll", SetLastError=true)]
  public static extern IntPtr GetStdHandle(int nStdHandle);
  [DllImport("kernel32.dll", SetLastError=true)]
  public static extern bool GetConsoleMode(IntPtr h, out uint mode);
  [DllImport("kernel32.dll", SetLastError=true)]
  public static extern bool SetConsoleMode(IntPtr h, uint mode);
}
'@
        Add-Type -TypeDefinition $sig -ErrorAction Stop
    } catch {}
    try {
        $handle = [VtMode]::GetStdHandle(-11)
        $mode = [uint32]0
        if ([VtMode]::GetConsoleMode($handle, [ref]$mode)) {
            [VtMode]::SetConsoleMode($handle, ($mode -bor 4)) | Out-Null
        }
    } catch {}
}

function Write-StatusBlock($Rows) {
    $esc = [char]27
    if ($script:StatusLines -gt 0) {
        Write-Host ($esc + "[" + $script:StatusLines + "A") -NoNewline
    }
    $stamp = Get-Date -Format "HH:mm:ss"
    $count = 0
    foreach ($row in $Rows) {
        $color = "Red"
        if ($row.Code -eq "200") { $color = "Green" }
        Write-Host "[$stamp] " -NoNewline -ForegroundColor DarkGray
        Write-Host "$($row.Name) GET $($row.Code)" -NoNewline -ForegroundColor $color
        Write-Host ($esc + "[K")
        $count += 1
    }
    $script:StatusLines = $count
}

Write-Host "Restarting panels on every synced server at the same time..." -ForegroundColor Cyan
$restartJob = {
    param($Name, $Key, $Port, $Target, $Start, $OptBatch, $OptStrict, $OptTimeout, $OptLog)
    $restartOut = & ssh -i $Key -p $Port -o $OptBatch -o $OptStrict -o $OptTimeout -o $OptLog $Target $Start 2>&1
    $code = $LASTEXITCODE
    [pscustomobject]@{ Name = $Name; Code = $code }
}
$restartJobs = @()
foreach ($server in $servers) {
    if (Test-V100Down $server) {
        Write-Host "Skipping $($server.Name). It is off." -ForegroundColor Yellow
        continue
    }
    if ((-not $server.Sync) -and ($server.Port -ne $view.Port)) {
        Write-Host "Skipping panel restart on $($server.Name)" -ForegroundColor Yellow
        continue
    }
    $start = $startTemplate.Replace("__ID__", "node-$($server.Port)")
    $restartJobs += Start-Job -Name ("yue2-panel-" + $server.Port) -ScriptBlock $restartJob -ArgumentList @(
        $server.Name, $server.Key, $server.Port, $server.Target, $start,
        "BatchMode=yes", "StrictHostKeyChecking=no", "ConnectTimeout=8", "LogLevel=ERROR")
}
if ($restartJobs.Count -gt 0) { Wait-Job -Job $restartJobs | Out-Null }
foreach ($server in $servers) {
    if (Test-V100Down $server) { continue }
    if ((-not $server.Sync) -and ($server.Port -ne $view.Port)) { continue }
    $job = $restartJobs | Where-Object { $_.Name -eq ("yue2-panel-" + $server.Port) } | Select-Object -First 1
    $received = @()
    if ($job) { $received = @(Receive-Job -Job $job -ErrorAction Continue) }
    $result = $received | Where-Object { $_ -and $_.PSObject.Properties.Name -contains "Code" } | Select-Object -Last 1
    $code = 1
    if ($result) { $code = [int]$result.Code }
    if ($code -ne 0) {
        Write-Host "Panel restart failed on $($server.Name)" -ForegroundColor Red
    } else {
        Write-Host "Panel started on $($server.Name) as node-$($server.Port)" -ForegroundColor Green
    }
}
if ($restartJobs.Count -gt 0) { Remove-Job -Job $restartJobs -Force }

function Get-TunnelTarget($ProcId) {
    $cmd = ""
    try {
        $proc = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $ProcId) -ErrorAction Stop
        if ($proc) { $cmd = [string]$proc.CommandLine }
    } catch {
        $cmd = ""
    }
    if (-not $cmd) { return $null }
    foreach ($server in @($servers)) {
        if ($cmd.Contains("-p " + $server.Port)) { return $server }
    }
    return $null
}

$preferred = $null
foreach ($server in @($servers)) {
    if ([string]$server.Role -eq "view") { $preferred = $server; break }
}
$listen = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique
$panelUp = $false
if ($listen) {
    $localCode = ""
    try {
        $localCode = (& curl.exe -s -o NUL -w "%{http_code}" --max-time 3 http://127.0.0.1:8765/ 2>$null | Out-String).Trim()
    } catch {
        $localCode = ""
    }
    if ($localCode -eq "200") { $panelUp = $true }
}
if ($panelUp) {
    $tunnelPid = $listen | Select-Object -First 1
    $current = Get-TunnelTarget $tunnelPid
    $currentName = "unknown"
    if ($current) { $currentName = "$($current.Name) $($current.Port)" }
    $keep = $true
    if ($preferred -and (Test-V100Ssh $preferred)) {
        if ((-not $current) -or ($current.Port -ne $preferred.Port)) { $keep = $false }
    }
    if ($keep) {
        Write-Host "127.0.0.1:8765 is already open, pid $tunnelPid, host $currentName" -ForegroundColor Green
    } else {
        Stop-Process -Id $tunnelPid -Force -ErrorAction SilentlyContinue
        Write-Host "Closed tunnel to $currentName. View host $($preferred.Name) is up." -ForegroundColor Yellow
        Start-Sleep -Seconds 1
        $panelUp = $false
        $listen = $null
    }
}
if (-not $panelUp) {
    if ($listen) {
        foreach ($procId in $listen) {
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
            Write-Host "Stopped dead local tunnel pid $procId" -ForegroundColor Yellow
        }
        Start-Sleep -Seconds 1
    }
    $opened = $null
    foreach ($server in $servers) {
        if (-not (Test-V100Ssh $server)) {
            Write-Host "Tunnel skip $($server.Name). SSH failed." -ForegroundColor Yellow
            continue
        }
        $proc = Start-Process -FilePath ssh -WindowStyle Hidden -PassThru -ArgumentList @(
            "-i", $server.Key,
            "-p", $server.Port,
            "-N",
            "-o", "ExitOnForwardFailure=yes",
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=no",
            "-o", "ConnectTimeout=8",
            "-L", "8765:127.0.0.1:8765",
            $server.Target
        )
        Start-Sleep -Seconds 1
        if ($proc.HasExited) {
            Write-Host "Tunnel to $($server.Name) exited. Trying the next server." -ForegroundColor Yellow
            continue
        }
        $opened = $server
        Write-Host "Tunnel pid $($proc.Id) to $($server.Name) $($server.Port). Open http://127.0.0.1:8765" -ForegroundColor Green
        break
    }
    if (-not $opened) {
        throw "SSH tunnel exited immediately."
    }
}

if ($RestartOnly) {
    Write-Host "Panels restarted. Tunnel is up. Status loop was not started." -ForegroundColor Green
    return
}

Write-Host "One line per server. Ctrl+C leaves the tunnel and remote panels running." -ForegroundColor Cyan
Enable-VirtualTerminal
Start-Sleep -Seconds 2
try {
    while ($true) {
        $rows = @()
        foreach ($server in $servers) {
            if (-not $server.Sync) { continue }
            $code = "fail"
            try {
                $raw = & ssh -i $server.Key -p $server.Port @sshOpts $server.Target $probe 2>$null | Out-String
                $text = "$raw".Trim()
                if ($text -match '([0-9]{3})\s*$') { $code = $Matches[1] }
            } catch {
                $code = "fail"
            }
            $rows += [pscustomobject]@{ Name = "$($server.Name) $($server.Port)"; Code = $code }
        }
        Write-StatusBlock $rows
        Start-Sleep -Seconds 3
    }
} finally {
    $script:StatusLines = 0
    Write-Host "Status loop stopped. Tunnel and remote panels are still running." -ForegroundColor Yellow
}
