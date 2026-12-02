# Write node-<port> on every server in public/v100_servers.json.

$ErrorActionPreference = "Continue"
. (Join-Path $PSScriptRoot "v100_servers.ps1")
$servers = @(Get-V100Servers)
foreach ($server in $servers) {
    $id = "node-$($server.Port)"
    $cmd = "mkdir -p /cache/yue2_panel && printf '%s\n' $id > /cache/yue2_panel/machine_id && cat /cache/yue2_panel/machine_id"
    ssh -i $server.Key -p $server.Port -o StrictHostKeyChecking=no -o ConnectTimeout=8 $server.Target $cmd
    if ($LASTEXITCODE -eq 0) {
        Write-Host "$id is set on $($server.Name)" -ForegroundColor Green
    } else {
        Write-Host "Could not set $id on $($server.Name)" -ForegroundColor Red
    }
}
