# Start Iris in the background (no console window) and open the dashboard.
# If it's already running, this just opens the dashboard.
$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path (Split-Path (Get-Command python).Source) "pythonw.exe"
if (-not (Test-Path $pythonw)) { $pythonw = (Get-Command python).Source }
Start-Process -FilePath $pythonw -ArgumentList "-m", "iris" -WorkingDirectory $root -WindowStyle Hidden
