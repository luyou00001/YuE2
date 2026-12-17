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
    # A generic List.Add piped to Out-Null throws "Argument types do not match"
    # on Windows PowerShell 5.1. A plain array does not.
    $script:V100Down = @()
    $chosen = $null
    foreach ($server in @($Servers)) {
        if (Test-V100Ssh $server) {
            if (-not $chosen) {
                $chosen = $server
                Write-Host "Host is $($server.Name) $($server.Port)." -ForegroundColor Green
            }
        } else {
            $script:V100Down += $server
            Write-Host "$($server.Name) $($server.Port) is off. Skipping it." -ForegroundColor Yellow
        }
    }
    if (-not $chosen) {
        throw "No server in public/v100_servers.json accepted SSH."
    }
    return $chosen
}

function Publish-V100Down($HostServer) {
    if (-not $HostServer) { return }
    $ids = @()
    foreach ($server in @($script:V100Down)) {
        if (-not $server -or -not $server.Port) { continue }
        $ids += ('"node-' + $server.Port + '"')
    }
    $json = "[" + ($ids -join ",") + "]"
    $b64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($json))
    & ssh -i $HostServer.Key -p $HostServer.Port -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=8 -o LogLevel=ERROR $HostServer.Target "mkdir -p /cache/yue2_panel && printf '%s' '$b64' | base64 -d > /cache/yue2_panel/down_hosts.json" 2>$null | Out-Null
}

function Test-V100Down($Server) {
    foreach ($item in @($script:V100Down)) {
        if ($item -and $item.Port -eq $Server.Port) { return $true }
    }
    return $false
}
