# Builds dist\NIKKE_RU_Online_Setup.exe (single-file Windows installer).
# Requirements: Python 3.10+, pip install pyinstaller pycryptodome
# Usage (from the repository root):  powershell -ExecutionPolicy Bypass -File online\build_exe.ps1
$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $repo

$required = @(
    "data\nikke_ru.jsonl.gz",
    "data\nikke_extra.jsonl.gz",
    "tools\nkdb.py",
    "online\install_ru_online.py",
    "online\proxy\sqlite3.dll",
    "online\version_info.txt"
)
foreach ($rel in $required) {
    if (-not (Test-Path -LiteralPath $rel -PathType Leaf)) {
        throw "Missing required file: $rel"
    }
}

python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --name "NIKKE_RU_Online_Setup" `
    --version-file "$repo\online\version_info.txt" `
    --paths "$repo\tools" `
    --hidden-import "nkdb" `
    --hidden-import "Crypto.Cipher.AES" `
    --add-data "$repo\data;data" `
    --add-data "$repo\tools;tools" `
    --add-data "$repo\online\proxy\sqlite3.dll;online\proxy" `
    --distpath "$repo\dist" `
    --workpath "$repo\online\build\pyinstaller" `
    --specpath "$repo\online\build" `
    "$repo\online\install_ru_online.py"

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

$exe = Join-Path $repo "dist\NIKKE_RU_Online_Setup.exe"
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $exe).Hash.ToLowerInvariant()
$size = (Get-Item -LiteralPath $exe).Length
Write-Output "Built: $exe"
Write-Output "Size: $size bytes"
Write-Output "SHA256: $hash"
$sums = Join-Path $repo "dist\SHA256SUMS.txt"
"$hash  NIKKE_RU_Online_Setup.exe" | Set-Content -LiteralPath $sums -Encoding ascii
Write-Output "Checksums: $sums"
