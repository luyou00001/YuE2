# Stop the local 8765 tunnel and the panel process on all seven V100
# servers. Does not stop transcription or semantic extraction.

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

$servers = @(
    @{ Name = "34456"; Key = "C:/Users/c00871154/.ssh/Saxphone.pem"; Port = "34456" },
    @{ Name = "34178"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "34178" },
    @{ Name = "39404"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "39404" },
    @{ Name = "38337"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "38337" },
    @{ Name = "33496"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "33496" },
    @{ Name = "36398"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "36398" },
    @{ Name = "31134"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "31134" }
)
$kill = 'ps -eo pid,args | awk ''/v100_panel.py/ && !/awk/ {print $1}'' | xargs -r kill'
foreach ($server in $servers) {
    ssh -i $server.Key -p $server.Port -o StrictHostKeyChecking=no -o ConnectTimeout=8 "ma-user@10.155.175.163" $kill
    if ($LASTEXITCODE -eq 0) {
        Write-Host "Stopped panel on $($server.Name)"
    } else {
        Write-Host "Could not stop panel on $($server.Name)"
    }
}
Write-Host "Done. Start again with .\open_panel_tunnel.ps1"
