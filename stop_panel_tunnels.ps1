# Stop the local 8765 tunnel and the panel process on every server in
# public/v100_servers.json. Does not stop transcription or semantic extraction.

$ErrorActionPreference = "Continue"
$RepoDir = $PSScriptRoot
Set-Location $RepoDir

$ports = 8765, 8766
$ids = Get-NetTCPConnection -LocalPort $ports -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique
if ($ids) {
    foreach ($procId in $ids) {
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        Write-Host "Stopped local pid $procId"
    }
} else {
    Write-Host "No local listener on 8765 or 8766."
}

. (Join-Path $RepoDir "v100_servers.ps1")
$servers = @(Get-V100Servers)
$kill = 'ps -eo pid,args | awk ''/v100_panel.py/ && !/awk/ {print $1}'' | xargs -r kill'
foreach ($server in $servers) {
    ssh -i $server.Key -p $server.Port -o StrictHostKeyChecking=no -o ConnectTimeout=8 $server.Target $kill
    if ($LASTEXITCODE -eq 0) {
        Write-Host "Stopped panel on $($server.Name)"
    } else {
        Write-Host "Could not stop panel on $($server.Name)"
    }
}
Write-Host "Done. Start again with .\open_panel_tunnel.ps1"
