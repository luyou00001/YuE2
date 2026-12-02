# Write node-<port> on all seven V100 servers. Run from the Windows repo.
# Server list: docs/v100_servers.md

$ErrorActionPreference = "Continue"
$UserHost = "ma-user@10.155.175.163"
$servers = @(
    @{ Name = "34456"; Key = "C:/Users/c00871154/.ssh/Saxphone.pem"; Port = "34456" },
    @{ Name = "34178"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "34178" },
    @{ Name = "39404"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "39404" },
    @{ Name = "38337"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "38337" },
    @{ Name = "33496"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "33496" },
    @{ Name = "36398"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "36398" },
    @{ Name = "31134"; Key = "C:/Users/c00871154/.ssh/hk-develop.pem"; Port = "31134" }
)
foreach ($server in $servers) {
    $id = "node-$($server.Name)"
    $cmd = "mkdir -p /cache/yue2_panel && printf '%s\n' $id > /cache/yue2_panel/machine_id && cat /cache/yue2_panel/machine_id"
    ssh -i $server.Key -p $server.Port -o StrictHostKeyChecking=no -o ConnectTimeout=8 $UserHost $cmd
    if ($LASTEXITCODE -eq 0) {
        Write-Host "$id is set on $($server.Name)" -ForegroundColor Green
    } else {
        Write-Host "Could not set $id on $($server.Name)" -ForegroundColor Red
    }
}
