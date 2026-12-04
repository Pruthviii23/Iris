# Stop Iris from starting at sign-in.
$link = Join-Path ([Environment]::GetFolderPath("Startup")) "Iris.lnk"
if (Test-Path $link) { Remove-Item $link; Write-Host "Removed $link" } else { Write-Host "Autostart was not installed." }
