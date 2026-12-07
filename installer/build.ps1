# build.ps1 - builds the Windows installer (run on Windows, from any folder)
#   powershell -ExecutionPolicy Bypass -File installer\build.ps1 -Version 1.0.0
# Needs: Python 3.12 (64-bit) and Inno Setup 6 (https://jrsoftware.org/isdl.php)
# Result: dist\PriceChangeExplainer-Setup-<version>.exe

param([string]$Version = "1.0.0")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Version = $Version.TrimStart("v")

Write-Host "1/5 Installing the Python packages and PyInstaller"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt "pyinstaller>=6.10"

Write-Host "2/5 Running the tests (they use the sample data and a stand-in model, no AI cost)"
python -m pytest tests -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed; installer not built." }

Write-Host "3/5 Bundling Python, the libraries and the app (PyInstaller)"
python -m PyInstaller --noconfirm --clean installer\PriceChangeExplainer.spec --distpath dist --workpath build
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

Write-Host "4/5 Checking that no key, .env or real company data is inside"
$bundle = "dist\PriceChangeExplainer"
if (Get-ChildItem $bundle -Recurse -Force -Filter ".env") { throw ".env found in the bundle" }
$keyHit = Get-ChildItem $bundle -Recurse -File -Include *.py,*.txt,*.json,*.md,*.toml,*.csv |
          Select-String -Pattern "sk-[A-Za-z0-9_-]{20,}" -List
if ($keyHit) { throw "Something that looks like an API key is in the bundle: $($keyHit.Path)" }
$priceLists = (Get-ChildItem "$bundle\_internal\sample_data\company_files\price_lists" -Filter *.xlsx).Count
$oldBoms = (Get-ChildItem "$bundle\_internal\sample_data\company_files\Old Product Bom" -Filter *.xlsx).Count
if ($oldBoms -gt 3) { throw "More than 3 products in the sample data" }
Write-Host "   ok: no .env, no key, sample has $oldBoms products and $priceLists price lists"

Write-Host "5/5 Making the installer (Inno Setup)"
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found. Install it from https://jrsoftware.org/isdl.php" }
& $iscc "/DAppVersion=$Version" installer\PriceChangeExplainer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed." }

Write-Host ""
Write-Host "Done: dist\PriceChangeExplainer-Setup-$Version.exe"
Write-Host "Test it on a clean Windows machine (no Python) before attaching it to a GitHub Release."
