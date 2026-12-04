# Start Iris quietly at sign-in (adds a shortcut to your Startup folder).
# Undo with scripts\uninstall-autostart.ps1, or delete the shortcut from
# shell:startup, or turn it off under Settings > Apps > Startup.
$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path (Split-Path (Get-Command python).Source) "pythonw.exe"
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found next to python.exe" }

$startup = [Environment]::GetFolderPath("Startup")
$link = Join-Path $startup "Iris.lnk"
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($link)
$s.TargetPath = $pythonw
$s.Arguments = "-m iris --no-browser"
$s.WorkingDirectory = $root
$s.Description = "Iris: local PC monitor"
$s.WindowStyle = 7
$s.Save()
Write-Host "Iris will start at sign-in: $link"
