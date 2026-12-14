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
