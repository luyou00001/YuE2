# Open the H200 panel at http://127.0.0.1:8765 on this computer.
#
# 1. Stops whatever listens on local ports 8765 and 8766 (for example the tunnel to the
#    V100 view server). Nothing on any server is stopped.
# 2. Opens an SSH tunnel: local 127.0.0.1:8765 -> port 8765 on the H200 (host, port and
#    user come from public\h200_server.json).
# 3. Opens the browser. Panel login: user sun, password sun123.
#
# If the H200 address or ssh port changed, pass -SshHost and -SshPort instead of editing files.
# The tunnel runs in this window. Close the window or press Ctrl+C to close it.
# To go back to the V100 panel, run .\open_panel_tunnel.ps1 again.
#
# This file stays ASCII: Windows PowerShell 5.1 reads a .ps1 without BOM as ANSI.

param(
    [int]$LocalPort = 8765,
    [string]$Key = "",
    [string]$SshHost = "",
    [string]$SshPort = ""
)

$ErrorActionPreference = "Continue"
$RepoDir = $PSScriptRoot
Set-Location $RepoDir

$infoPath = Join-Path $RepoDir "public\h200_server.json"
if (-not (Test-Path -LiteralPath $infoPath)) { throw "Missing $infoPath" }
$info = Get-Content -LiteralPath $infoPath -Raw -Encoding UTF8 | ConvertFrom-Json
$remoteHost = [string]$info.host
$remotePort = [string]$info.port
$remoteUser = [string]$info.user
if (-not $remoteUser) { $remoteUser = "sun" }
if ($SshHost) { $remoteHost = $SshHost }
if ($SshPort) { $remotePort = $SshPort }

$ports = @(8765, 8766)
if ($ports -notcontains $LocalPort) { $ports += $LocalPort }
$ids = Get-NetTCPConnection -LocalPort $ports -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique
if ($ids) {
    foreach ($procId in $ids) {
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        Write-Host "Stopped local pid $procId"
    }
    Start-Sleep -Seconds 1
} else {
    Write-Host "Nothing was listening on 8765 or 8766."
}

$sshArgs = @(
    "-N",
    "-p", $remotePort,
    "-o", "ExitOnForwardFailure=yes",
    "-o", "ServerAliveInterval=15",
    "-o", "ServerAliveCountMax=4",
    "-o", "StrictHostKeyChecking=no",
    "-L", ("{0}:127.0.0.1:8765" -f $LocalPort)
)
if ($Key) { $sshArgs += @("-i", $Key) }
$sshArgs += ($remoteUser + "@" + $remoteHost)

Write-Host ("Tunnel: 127.0.0.1:{0} -> {1} port 8765 (ssh port {2}, user {3})" -f $LocalPort, $remoteHost, $remotePort, $remoteUser) -ForegroundColor Cyan
Write-Host ("Open http://127.0.0.1:{0}/   login sun / sun123" -f $LocalPort) -ForegroundColor Green
Write-Host "Keep this window open. Ctrl+C closes the tunnel." -ForegroundColor Cyan

$url = "http://127.0.0.1:{0}/" -f $LocalPort
Start-Job -ScriptBlock { param($u) Start-Sleep -Seconds 5; Start-Process $u } -ArgumentList $url | Out-Null

& ssh @sshArgs
Write-Host "Tunnel closed (ssh exit code $LASTEXITCODE)." -ForegroundColor Yellow
