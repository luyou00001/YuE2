# Shared reader for public/v100_servers.json. Scripts dot-source this file.
# Emit one server per pipeline object. Do not return a wrapped array:
# Windows PowerShell 5.1 then treats every host as a single SSH target.

function Get-V100Servers {
    $path = Join-Path $PSScriptRoot "public\v100_servers.json"
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Missing server list: $path"
    }
    $parsed = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($row in $parsed) {
        $user = [string]$row.user
        if (-not $user) { $user = "ma-user" }
        $hostName = [string]$row.host
        $port = [string]$row.port
        if (-not $port) { continue }
        [pscustomobject]@{
            Name = [string]$row.name
            Port = $port
            Key = [string]$row.key
            Remote = [string]$row.remote
            HostName = $hostName
            UserName = $user
            Target = ($user + "@" + $hostName)
            Role = [string]$row.role
            Sync = -not ($row.sync -eq $false)
        }
    }
}

function Get-V100View($Servers) {
    foreach ($server in $Servers) {
        if ([string]$server.Role -eq "view") {
            return $server
        }
    }
    foreach ($server in $Servers) {
        return $server
    }
}

function Test-V100Ssh($Server) {
    & ssh -i $Server.Key -p $Server.Port -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=8 -o LogLevel=ERROR $Server.Target "echo ok" 2>$null | Out-Null
    return ($LASTEXITCODE -eq 0)
}

function Get-V100Host($Servers) {
    foreach ($server in @($Servers)) {
        if (Test-V100Ssh $server) {
            Write-Host "Host is $($server.Name) $($server.Port)." -ForegroundColor Green
            return $server
        }
        Write-Host "Host $($server.Name) $($server.Port) is down. Trying the next server." -ForegroundColor Yellow
    }
    throw "No server in public/v100_servers.json accepted SSH."
}
