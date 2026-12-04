# One-step setup for Iris. Safe to run again at any time (it only fills in what's missing).
#
#   1. checks Python 3.11+
#   2. installs the Python packages Iris needs
#   3. checks Ollama and pulls the default model (optional: Iris works without it)
#   4. adds Iris to the desktop, the Start menu and sign-in (30 s after you sign in)
#   5. opens Iris
#
# Options: -SkipModel (don't download the model), -NoShortcuts, -NoStart, -Delay 60
param([switch]$SkipModel, [switch]$NoShortcuts, [switch]$NoStart, [int]$Delay = 30)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Step($n, $text) { Write-Host ""; Write-Host "[$n/5] $text" -ForegroundColor Cyan }
function Ok($text) { Write-Host "      $text" -ForegroundColor Green }
function Note($text) { Write-Host "      $text" -ForegroundColor Yellow }

# ---- 1. Python ------------------------------------------------------------
Step 1 "Python"
$python = Get-Command python -ErrorAction SilentlyContinue
if ($python -and $python.Source -like "*WindowsApps*") { $python = $null }  # the Store stub, not real Python
if (-not $python) {
    Note "Python isn't installed. Install Python 3.11 or newer, then run setup again:"
    Note "  winget install Python.Python.3.12     (or https://www.python.org/downloads/, tick 'Add to PATH')"
    exit 1
}
$ver = & python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ([version]$ver -lt [version]"3.11") {
    Note "Python $ver found; Iris needs 3.11 or newer. Install a newer Python, then run setup again."
    exit 1
}
Ok "Python $ver"

# ---- 2. packages ----------------------------------------------------------
Step 2 "Python packages"
& python -m pip install --disable-pip-version-check -q -r requirements.txt
if ($LASTEXITCODE -ne 0) { Note "pip failed; see the messages above."; exit 1 }
Ok "installed (fastapi, uvicorn, psutil, httpx, pywebview, pillow, nvidia-ml-py)"

# ---- 3. the local model ---------------------------------------------------
Step 3 "Local model (Ollama, optional)"
$model = (& python -c "from iris import config; print(config.load()['llm']['model'])").Trim()
$ollama = Get-Command ollama -ErrorAction SilentlyContinue
if (-not $ollama) {
    Note "Ollama isn't installed. Iris works without it; the recap, notes, brief and sorting need it."
    Note "To add it later: winget install Ollama.Ollama, then run setup again."
} elseif ($SkipModel) {
    Note "skipped (-SkipModel)"
} else {
    $have = (& ollama list 2>$null) -join "`n"
    if ($have -match [regex]::Escape(($model -replace ':latest$', ''))) {
        Ok "$model is ready"
    } else {
        Write-Host "      downloading $model (about 2 GB, one time)..."
        & ollama pull $model
        if ($LASTEXITCODE -eq 0) { Ok "$model is ready" } else { Note "couldn't pull $model; Iris will run without it." }
    }
}

# ---- 4. shortcuts and sign-in --------------------------------------------
Step 4 "Desktop, Start menu and sign-in"
if ($NoShortcuts) { Note "skipped (-NoShortcuts)" }
else { & (Join-Path $PSScriptRoot "install.ps1") -Delay $Delay | ForEach-Object { "      $_" } }

# ---- 5. open --------------------------------------------------------------
Step 5 "Open Iris"
if ($NoStart) { Note "skipped (-NoStart)" }
else {
    & (Join-Path $PSScriptRoot "start.ps1")
    Ok "Iris is opening. From now on it starts by itself $Delay seconds after you sign in."
}
Write-Host ""
Write-Host "Done. Your data stays in $root\data and never leaves this PC." -ForegroundColor Green
