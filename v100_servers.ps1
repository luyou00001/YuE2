# Shared reader for public/v100_servers.json. Scripts dot-source this file.

function Get-V100Servers {
    $path = Join-Path $PSScriptRoot "public\v100_servers.json"
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Missing server list: $path"
    }
    $rows = @(Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json)
    $list = New-Object System.Collections.Generic.List[object]
    foreach ($row in $rows) {
        $user = [string]$row.user
        if (-not $user) { $user = "ma-user" }
        $hostName = [string]$row.host
        $port = [string]$row.port
        if (-not $port) { continue }
        $list.Add([pscustomobject]@{
            Name = [string]$row.name
            Port = $port
            Key = [string]$row.key
            Remote = [string]$row.remote
            HostName = $hostName
            UserName = $user
            Target = ($user + "@" + $hostName)
            Role = [string]$row.role
        })
    }
    return ,$list.ToArray()
}
