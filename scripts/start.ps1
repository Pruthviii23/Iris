# Open the Iris desktop app (starts the background runner if it isn't running).
$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path (Split-Path (Get-Command python).Source) "pythonw.exe"
if (-not (Test-Path $pythonw)) { $pythonw = (Get-Command python).Source }
Start-Process -FilePath $pythonw -ArgumentList "-m", "iris.desktop" -WorkingDirectory $root
