# Kept so older shortcuts still work. Git runs once inside sync_to_linux.ps1,
# which then pushes to all seven servers. See docs/v100_servers.md.

param(
    [switch]$Force,
    [switch]$Commit,
    [switch]$Confirm
)

$argsList = @()
if ($Force) { $argsList += "-Force" }
if ($Commit) { $argsList += "-Commit" }
if ($Confirm) { $argsList += "-Confirm" }
& (Join-Path $PSScriptRoot "sync_to_linux.ps1") @argsList
exit $LASTEXITCODE
