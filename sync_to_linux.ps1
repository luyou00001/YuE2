# Sync YuE2 to every V100. Git runs once, then each server is pushed.
#
# Usage:
#   .\sync_to_linux.ps1
#   .\sync_to_linux.ps1 -Commit
#   .\sync_to_linux.ps1 -Commit -Confirm
#   .\sync_to_linux.ps1 -Force
#
# Server list: public/v100_servers.json

param(
    [switch]$Force,
    [switch]$Commit,
    [switch]$Confirm
)

$ErrorActionPreference = "Stop"

$RepoDir = $PSScriptRoot
. (Join-Path $RepoDir "v100_servers.ps1")
$RemoteDir = "/home/ma-user/work/YuE2"
$Servers = @(Get-V100Servers)
$View = Get-V100View $Servers

function Invoke-Ssh($Server, [string]$Command) {
    ssh -i $Server.Key -p $Server.Port -o StrictHostKeyChecking=no $Server.Target $Command
    if ($LASTEXITCODE -ne 0) { throw "SSH failed on $($Server.Name): $Command" }
}

function Get-RemoteHead($Server) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $output = ssh -i $Server.Key -p $Server.Port -o StrictHostKeyChecking=no $Server.Target "git -C '$RemoteDir' rev-parse --verify HEAD"
    $code = $LASTEXITCODE
    $ErrorActionPreference = $previous
    if ($code -ne 0) { return "" }
    return ("$output").Trim()
}

function Write-RemoteSyncStatus([string]$State, [string]$Step, [string[]]$Files) {
    $head = "unknown"
    try { $head = (git rev-parse --short HEAD).Trim() } catch { $head = "unknown" }
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $parts = @()
    if ($Files) {
        foreach ($file in $Files) {
            $text = "$file".Trim()
            if (-not $text) { continue }
            $text = $text.Replace('\','\\').Replace('"','\"')
            $parts += '"' + $text + '"'
        }
    }
    $fileJson = '[' + ($parts -join ',') + ']'
    $payload = '{"state":"' + $State + '","step":"' + $Step + '","sha":"' + $head + '","time":"' + $stamp + '","files":' + $fileJson + '}'
    $b64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($payload))
    ssh -i $View.Key -p $View.Port -o StrictHostKeyChecking=no $View.Target "mkdir -p /cache/yue2_panel && printf '%s' '$b64' | base64 -d > /cache/yue2_panel/sync_status.json"
}

function Show-UpdatedFiles([string]$Before, [string]$After) {
    $emptyTree = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    if ($Before) { $fromLabel = $Before.Substring(0, [Math]::Min(7, $Before.Length)) } else { $fromLabel = "none" }
    $toLabel = $After.Substring(0, [Math]::Min(7, $After.Length))
    Write-Host "-> Server update: $fromLabel -> $toLabel" -ForegroundColor Cyan
    if ($Before -eq $After) {
        Write-Host "   No files changed in this sync." -ForegroundColor Yellow
        return @()
    }
    if ($Before) { $base = $Before } else { $base = $emptyTree }
    $changed = @(git --no-pager diff --name-status --find-renames $base $After)
    if ($LASTEXITCODE -ne 0) {
        Write-Host "   Could not compare with the previous server commit. Listing the latest commit:" -ForegroundColor Yellow
        $changed = @(git --no-pager show --name-status --pretty=format: -1 $After)
    }
    $changed = @($changed | Where-Object { $_ -and $_.ToString().Trim() })
    if ($changed.Count -eq 0) {
        Write-Host "   No files changed in this sync." -ForegroundColor Yellow
        return @()
    }
    Write-Host "   Files changed in this sync ($($changed.Count)):" -ForegroundColor Green
    $changed | ForEach-Object { Write-Host "   $_" }
    return ,$changed
}

Set-Location $RepoDir
Write-Host "-> (1/8) SSH check on $($View.Name)..." -ForegroundColor Cyan
Write-RemoteSyncStatus "syncing" "ssh"
Invoke-Ssh $View "echo ok > /dev/null"
Write-Host "   SSH OK" -ForegroundColor Green

Write-Host "-> (2/8) Pulling latest from origin once..." -ForegroundColor Cyan
Write-RemoteSyncStatus "syncing" "pull"
git pull
if ($LASTEXITCODE -ne 0) { throw "git pull failed" }
Write-Host "   pull OK" -ForegroundColor Green

Write-Host "-> (3/8) Checking uncommitted local changes..." -ForegroundColor Cyan
Write-RemoteSyncStatus "syncing" "dirty"
$Dirty = @(git status --porcelain)
if ($Dirty.Count -gt 0) {
    Write-Host "   Uncommitted changes (will NOT be synced unless -Commit):" -ForegroundColor Yellow
    $Dirty | ForEach-Object { Write-Host "     $_" }
    if ($Commit) {
        if ($Confirm) {
            $ans = Read-Host "   Commit all changes above? [y/N]"
            if ($ans -notmatch '^[yY]') { $Commit = $false }
        }
        if ($Commit) {
            git add -A
            if ($LASTEXITCODE -ne 0) { throw "git add failed" }
            git commit -m "sync to linux nodes $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
            if ($LASTEXITCODE -ne 0) { throw "git commit failed" }
            Write-Host "   Committed." -ForegroundColor Green
        }
    }
} else {
    Write-Host "   Working tree clean." -ForegroundColor Green
}

$failed = @()
$changedFiles = @()
$PushServers = @($Servers | Where-Object { $_.Sync })
foreach ($server in $Servers) {
    if (-not $server.Sync) {
        Write-Host "-> Server $($server.Name) skipped (sync off)" -ForegroundColor Yellow
    }
}
foreach ($server in $PushServers) {
    Write-Host "-> Server $($server.Name)" -ForegroundColor Cyan
    Write-RemoteSyncStatus "syncing" "repo"
    try {
        Invoke-Ssh $server "if [ ! -d '$RemoteDir/.git' ]; then mkdir -p '$RemoteDir' && git -C '$RemoteDir' init -q && git -C '$RemoteDir' symbolic-ref HEAD refs/heads/main && git -C '$RemoteDir' config receive.denyCurrentBranch updateInstead && echo created; else echo exists; fi"
        $url = "ssh://$($server.UserName)@$($server.HostName):$($server.Port)$RemoteDir"
        Write-RemoteSyncStatus "syncing" "remote"
        $env:GIT_SSH_COMMAND = "ssh -i `"$($server.Key)`" -o StrictHostKeyChecking=no"
        if (-not (git remote | Select-String "^$($server.Remote)$")) {
            git remote add $server.Remote $url
        } else {
            git remote set-url $server.Remote $url
        }
        $before = Get-RemoteHead $server
        Write-RemoteSyncStatus "syncing" "push"
        if ($Force) { git push $server.Remote HEAD:main --force } else { git push $server.Remote HEAD:main }
        if ($LASTEXITCODE -ne 0) { throw "git push failed" }
        Write-RemoteSyncStatus "syncing" "verify"
        Invoke-Ssh $server "cd '$RemoteDir' && git status --short --branch"
        $after = (git rev-parse HEAD).Trim()
        $changedFiles = @(Show-UpdatedFiles $before $after)
        Write-Host "   $($server.Name) OK" -ForegroundColor Green
    } catch {
        Write-Host "   $($server.Name) FAILED: $($_.Exception.Message)" -ForegroundColor Red
        $failed += $server.Name
    }
}

if ($failed.Count -gt 0) {
    Write-RemoteSyncStatus "syncing" "push"
    throw ("Push failed: " + ($failed -join ", "))
}
Write-RemoteSyncStatus "synced" "done" $changedFiles
Write-Host "Done. Pushed to $($PushServers.Count) servers." -ForegroundColor Green
Write-Host "-> Restarting panels and the local tunnel..." -ForegroundColor Cyan
try {
    & (Join-Path $RepoDir "open_panel_tunnel.ps1") -RestartOnly
    Write-Host "   Panel tunnel restarted. http://127.0.0.1:8765" -ForegroundColor Green
} catch {
    Write-Host "   Panel tunnel restart failed: $($_.Exception.Message)" -ForegroundColor Yellow
}
$global:LASTEXITCODE = 0
return
