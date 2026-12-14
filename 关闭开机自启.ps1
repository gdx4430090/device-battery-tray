# Disable auto-start: remove the tray shortcut from the Startup folder
$lnk = 'C:\Users\gaodx\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup\DeviceBatteryTray.lnk'
if (Test-Path $lnk) {
    Remove-Item $lnk -Force
    Write-Host 'Auto-start disabled.'
} else {
    Write-Host 'No auto-start entry found.'
}
