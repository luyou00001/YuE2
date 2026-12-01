# Write this server's panel id on the second V100. Run from the Windows repo.

$ErrorActionPreference = "Stop"
$SshKey = "C:/Users/c00871154/.ssh/hk-develop.pem"
$SshPort = "34178"
$SshUserHost = "ma-user@10.155.175.163"
ssh -i $SshKey -p $SshPort -o StrictHostKeyChecking=no $SshUserHost "mkdir -p /cache/yue2_panel && printf '%s\n' node-34178 > /cache/yue2_panel/machine_id && cat /cache/yue2_panel/machine_id"
if ($LASTEXITCODE -ne 0) { throw "could not set machine id on port 34178" }
Write-Host "node-34178 is set on the second server."
