# Sync YuE2 to every V100. Git runs once, then every server is pushed at the same time.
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
$View = $null

function Invoke-Ssh($Server, [string]$Command) {
    ssh -i $Server.Key -p $Server.Port -o StrictHostKeyChecking=no $Server.Target $Command
    if ($LASTEXITCODE -ne 0) { throw "SSH failed on $($Server.Name): $Command" }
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
Write-Host "-> (1/8) Picking the first server that accepts SSH..." -ForegroundColor Cyan
$View = Get-V100Host $Servers
Publish-V100Down $View
Write-RemoteSyncStatus "syncing" "ssh"
Invoke-Ssh $View "echo ok > /dev/null"
Write-Host "   SSH OK on $($View.Name)" -ForegroundColor Green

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
Write-Host "-> (4/8) Pushing $($PushServers.Count) servers at the same time..." -ForegroundColor Cyan
Write-RemoteSyncStatus "syncing" "push"
$pushJob = {
    param($Name, $Key, $Port, $Target, $UserName, $HostName, $RemoteDir, $ForcePush, $RepoDir)
    $ErrorActionPreference = "Continue"
    Set-Location $RepoDir
    $row = [pscustomobject]@{ Name = $Name; Ok = $false; Before = ""; Error = ""; StatusText = "" }
    $sshBase = @("-i", $Key, "-p", $Port, "-o", "StrictHostKeyChecking=no", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20")
    $init = "if [ ! -d '$RemoteDir/.git' ]; then mkdir -p '$RemoteDir' && git -C '$RemoteDir' init -q && git -C '$RemoteDir' symbolic-ref HEAD refs/heads/main && git -C '$RemoteDir' config receive.denyCurrentBranch updateInstead && echo created; else echo exists; fi"
    $initOut = & ssh @sshBase $Target $init 2>&1
    $initCode = $LASTEXITCODE
    if ($initCode -ne 0) {
        $row.Error = "SSH init failed"
        return $row
    }
    $headOut = & ssh @sshBase $Target "git -C '$RemoteDir' rev-parse --verify HEAD" 2>&1
    $headCode = $LASTEXITCODE
    if ($headCode -eq 0) { $row.Before = ("$headOut" -join "`n").Trim() }
    $env:GIT_SSH_COMMAND = "ssh -i `"$Key`" -o StrictHostKeyChecking=no -o BatchMode=yes -o ConnectTimeout=20"
    $url = "ssh://${UserName}@${HostName}:${Port}${RemoteDir}"
    if ($ForcePush) { $pushOut = & git push --force $url HEAD:main 2>&1 }
    else { $pushOut = & git push $url HEAD:main 2>&1 }
    $pushCode = $LASTEXITCODE
    if ($pushCode -ne 0) {
        $text = ("$pushOut" -join "`n").Trim()
        if ($text.Length -gt 400) { $text = $text.Substring($text.Length - 400) }
        $row.Error = "git push failed $text"
        return $row
    }
    $statusOut = & ssh @sshBase $Target "cd '$RemoteDir' && git status --short --branch" 2>&1
    $statusCode = $LASTEXITCODE
    if ($statusCode -ne 0) {
        $row.Error = "verify failed"
        return $row
    }
    $row.Ok = $true
    $row.StatusText = ("$statusOut" -join "`n").Trim()
    return $row
}
$jobs = @()
foreach ($server in $PushServers) {
    if (Test-V100Down $server) {
        Write-Host "-> Server $($server.Name) is off. Skipped." -ForegroundColor Yellow
        continue
    }
    $jobs += Start-Job -Name ("yue2-sync-" + $server.Port) -ScriptBlock $pushJob -ArgumentList @(
        $server.Name, $server.Key, $server.Port, $server.Target,
        $server.UserName, $server.HostName, $RemoteDir, [bool]$Force, $RepoDir)
}
if ($jobs.Count -gt 0) { Wait-Job -Job $jobs | Out-Null }
$after = (git rev-parse HEAD).Trim()
foreach ($server in $PushServers) {
    if (Test-V100Down $server) { continue }
    $job = $jobs | Where-Object { $_.Name -eq ("yue2-sync-" + $server.Port) } | Select-Object -First 1
    $received = @()
    if ($job) { $received = @(Receive-Job -Job $job -ErrorAction Continue) }
    $result = $received | Where-Object { $_ -and $_.PSObject.Properties.Name -contains "Ok" } | Select-Object -Last 1
    Write-Host "-> Server $($server.Name)" -ForegroundColor Cyan
    if (-not $result -or -not $result.Ok) {
        $msg = ""
        if ($result) { $msg = [string]$result.Error }
        if (-not $msg -and $job -and $job.ChildJobs -and $job.ChildJobs[0].JobStateInfo.Reason) {
            $msg = [string]$job.ChildJobs[0].JobStateInfo.Reason.Message
        }
        if (-not $msg) { $msg = "no result" }
        Write-Host "   $($server.Name) FAILED: $msg" -ForegroundColor Red
        if ($msg -eq "SSH init failed") {
            Write-Host "   $($server.Name) is down. The others still sync." -ForegroundColor Yellow
            continue
        }
        $failed += $server.Name
        continue
    }
    if ($result.StatusText) { Write-Host $result.StatusText }
    foreach ($line in @(Show-UpdatedFiles ([string]$result.Before) $after)) {
        $text = "$line".Trim()
        if ($text -and $changedFiles -notcontains $text) { $changedFiles += $text }
    }
    Write-Host "   $($server.Name) OK" -ForegroundColor Green
}
if ($jobs.Count -gt 0) { Remove-Job -Job $jobs -Force }

if ($failed.Count -gt 0) {
    Write-Host ("Some servers were not updated: " + ($failed -join ", ")) -ForegroundColor Yellow
    Write-Host "Those servers stay as they are. The panel stays open." -ForegroundColor Yellow
}
Write-Host "-> Restarting panels and the local tunnel..." -ForegroundColor Cyan
try {
    & (Join-Path $RepoDir "open_panel_tunnel.ps1") -RestartOnly
    Write-Host "   Panel tunnel restarted. http://127.0.0.1:8765" -ForegroundColor Green
} catch {
    Write-Host "   Panel tunnel restart failed: $($_.Exception.Message)" -ForegroundColor Yellow
}
Write-RemoteSyncStatus "synced" "done" $changedFiles
Write-Host "Done. Pushed to $($PushServers.Count) servers." -ForegroundColor Green
$global:LASTEXITCODE = 0
return
