# Check every V100 over SSH. Does not use the panel or OBS, so it works when they are silent.
#
# For each server in public/v100_servers.json:
#   1. can SSH connect (and why not),
#   2. copy public/v100_diag.py to /tmp and run it: boot time, /cache contents, GPU,
#      processes, progress, logs, OBS probe.
# Nothing on the server is changed except /tmp/v100_diag_check.py.
#
# Usage:
#   .\check_v100_servers.ps1          short report
#   .\check_v100_servers.ps1 -Full    long report (more log lines, more stacks)
#
# Output: a summary on screen and the full text in public\v100_check.txt (UTF-8).
# Paste that file back, for example into public\log.txt.
#
# This file stays ASCII: Windows PowerShell 5.1 reads a .ps1 without BOM as ANSI.
# Remote commands stay on one line: a CRLF checkout would put \r inside a multiline string.

param(
    [switch]$Full,
    [string]$Out = ""
)

$ErrorActionPreference = "Continue"
$RepoDir = $PSScriptRoot
Set-Location $RepoDir
. (Join-Path $RepoDir "v100_servers.ps1")

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

if (-not $Out) { $Out = Join-Path $RepoDir "public\v100_check.txt" }
$servers = @(Get-V100Servers)
$script = Join-Path $RepoDir "public\v100_diag.py"
if (-not (Test-Path -LiteralPath $script)) { throw "Missing $script" }
$remoteScript = "/tmp/v100_diag_check.py"
$flag = ""
if ($Full) { $flag = " --full" }
$sshOpts = @("-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=8",
             "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3", "-o", "LogLevel=ERROR")

$mode = "short"
if ($Full) { $mode = "full" }
$report = New-Object System.Text.StringBuilder
[void]$report.AppendLine("YuE2 V100 SSH check  " + (Get-Date -Format "yyyy-MM-dd HH:mm:ss") + "  " + $mode)
$rows = New-Object System.Collections.Generic.List[object]

foreach ($server in $servers) {
    $label = "$($server.Name) $($server.Port)"
    Write-Host "[$label] connecting..." -ForegroundColor Cyan

    $probe = (& ssh -i $server.Key -p $server.Port @sshOpts $server.Target "echo connected" 2>&1 | Out-String).Trim()
    $probeCode = $LASTEXITCODE
    if ($probeCode -ne 0 -or $probe -notmatch "connected") {
        $reason = ($probe -replace "\s+", " ").Trim()
        if (-not $reason) { $reason = "ssh exit code $probeCode, no message" }
        $kind = "FAILED"
        if ($reason -match "timed out|Timeout") { $kind = "TIMEOUT" }
        elseif ($reason -match "refused") { $kind = "REFUSED" }
        elseif ($reason -match "Permission denied") { $kind = "KEY REJECTED" }
        elseif ($reason -match "No route|unreachable") { $kind = "NO ROUTE" }
        Write-Host "[$label] $kind : $reason" -ForegroundColor Red
        [void]$report.AppendLine("")
        [void]$report.AppendLine("################ $label")
        [void]$report.AppendLine("SSH $kind : $reason")
        $rows.Add([pscustomobject]@{ Server = $label; Ssh = $kind; Note = $reason })
        continue
    }

    $copyText = (& scp -i $server.Key -P $server.Port @sshOpts $script "$($server.Target):$remoteScript" 2>&1 | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[$label] scp failed: $copyText" -ForegroundColor Red
        [void]$report.AppendLine("")
        [void]$report.AppendLine("################ $label")
        [void]$report.AppendLine("SSH ok, but copying v100_diag.py failed: $copyText")
        $rows.Add([pscustomobject]@{ Server = $label; Ssh = "ok"; Note = "scp failed: $copyText" })
        continue
    }

    Write-Host "[$label] running diagnostics..." -ForegroundColor Cyan
    $text = (& ssh -i $server.Key -p $server.Port @sshOpts $server.Target "timeout 150 python $remoteScript$flag" 2>&1 | Out-String)
    $runCode = $LASTEXITCODE
    [void]$report.AppendLine("")
    [void]$report.AppendLine("################ $label   (ssh ok, python exit $runCode)")
    [void]$report.AppendLine($text)

    $head = ""
    $match = [regex]::Match($text, "(?s)(.*?)\r?\n\r?\n=====")
    if ($match.Success) { $head = $match.Groups[1].Value.Trim() }
    if ($head) {
        Write-Host $head -ForegroundColor Gray
    } else {
        Write-Host "[$label] no summary in output (python exit $runCode)" -ForegroundColor Yellow
    }
    $rows.Add([pscustomobject]@{ Server = $label; Ssh = "ok"; Note = "python exit $runCode" })
}

$dir = Split-Path -Parent $Out
if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
[System.IO.File]::WriteAllText($Out, $report.ToString(), (New-Object System.Text.UTF8Encoding($false)))

Write-Host ""
$rows | Format-Table -AutoSize | Out-String | Write-Host
Write-Host "Full report: $Out" -ForegroundColor Green
