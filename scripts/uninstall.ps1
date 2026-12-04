# Remove Iris' shortcuts and sign-in start. Your data in .\data is left alone.
foreach ($folder in "Desktop", "Programs", "Startup") {
    $link = Join-Path ([Environment]::GetFolderPath($folder)) "Iris.lnk"
    if (Test-Path $link) { Remove-Item $link; Write-Host "Removed $link" }
}
