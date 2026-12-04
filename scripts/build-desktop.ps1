param(
    [string]$DistPath = "dist",
    [string]$WorkPath = "build"
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    uv run --extra cli --with pywebview==6.2.1 --with pyinstaller==6.22.3 python -m PyInstaller --noconfirm --windowed --onedir --name MiHealthStudio --distpath $DistPath --workpath $WorkPath --collect-data mi_fitness --collect-all webview --hidden-import qrcode.image.svg src/mi_fitness/studio_desktop.py
    if ($LASTEXITCODE) { throw "Desktop package build failed: $LASTEXITCODE" }
} finally {
    Pop-Location
}
