# Stop the local panel tunnels on ports 8765 and 8766.
# Does not stop transcription on the servers.

$ErrorActionPreference = "Continue"
$ports = 8765, 8766
$ids = Get-NetTCPConnection -LocalPort $ports -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique
if (-not $ids) {
    Write-Host "No listener on 8765 or 8766."
    exit 0
}
foreach ($procId in $ids) {
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped pid $procId"
}
Write-Host "Ports closed. Start again with .\open_panel_tunnel.ps1"
