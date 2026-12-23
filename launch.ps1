# Launch Iris: the app starts the core and the voice listener itself, restarts them if they stop,
# and (on first run) registers itself to start with Windows. Everything else is in the tray icon menu.
#   powershell -File launch.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$electron = Join-Path $root 'overlay\node_modules\electron\dist\electron.exe'
if (-not (Test-Path $electron)) {
    Push-Location (Join-Path $root 'overlay')
    npm install --no-audit --no-fund
    node node_modules/electron/install.js
    Pop-Location
}
if (-not (Test-Path (Join-Path $root 'data\config.json'))) {
    Push-Location $root; python -m iris brief | Out-Null; Pop-Location   # writes default config
}
Start-Process -FilePath $electron -ArgumentList ('"' + (Join-Path $root 'overlay') + '"') -WorkingDirectory (Join-Path $root 'overlay')
Write-Host 'Iris is running. Say "Iris, ..." or click the orb to chat.'
Write-Host 'Ctrl+Alt+Space = chat | Ctrl+Alt+M = mic on/off | Ctrl+Alt+H = hide orb | Ctrl+Alt+Backspace = emergency stop'
Write-Host 'Quit or turn off "Start with Windows" from the tray icon menu.'
