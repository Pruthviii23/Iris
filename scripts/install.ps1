# Install Iris as a desktop app for this user (no admin needed):
#   - "Iris" on the desktop and in the Start menu
#   - starts at sign-in, after a 30 second pause so the PC can settle first
# Undo everything with scripts\uninstall.ps1.
param([int]$Delay = 30)

$root = Split-Path -Parent $PSScriptRoot
$python = (Get-Command python).Source
$pythonw = Join-Path (Split-Path $python) "pythonw.exe"
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found next to $python" }
$icon = Join-Path $root "iris\assets\iris.ico"

function New-IrisShortcut([string]$path, [string]$arguments, [string]$description) {
    $shell = New-Object -ComObject WScript.Shell
    $s = $shell.CreateShortcut($path)
    $s.TargetPath = $pythonw
    $s.Arguments = $arguments
    $s.WorkingDirectory = $root
    $s.IconLocation = "$icon,0"
    $s.Description = $description
    $s.Save()
    Write-Host "  $path"
}

Write-Host "Iris shortcuts:"
New-IrisShortcut (Join-Path ([Environment]::GetFolderPath("Desktop")) "Iris.lnk") "-m iris.desktop" "Iris: your PC, at a glance"
New-IrisShortcut (Join-Path ([Environment]::GetFolderPath("Programs")) "Iris.lnk") "-m iris.desktop" "Iris: your PC, at a glance"
New-IrisShortcut (Join-Path ([Environment]::GetFolderPath("Startup")) "Iris.lnk") "-m iris.desktop --delay $Delay" "Starts Iris $Delay s after sign-in"
Write-Host "Iris will open $Delay seconds after you sign in."
