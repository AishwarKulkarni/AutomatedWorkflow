param([switch]$SkipTests)
$ErrorActionPreference = "Stop"
$workspace = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $workspace
$interpreter = Join-Path $workspace 'venv\Scripts\python.exe'
if (-not $SkipTests) {
    & $interpreter -m pytest -q
    if ($LASTEXITCODE) { throw 'Offline checks failed.' }
}
& $interpreter -m PyInstaller --noconfirm Notch.spec
if ($LASTEXITCODE) { throw 'Packaging failed.' }
& $interpreter scripts\verify_package.py dist\Notch
if ($LASTEXITCODE) { throw 'Package verification failed.' }
$check = Start-Process -FilePath (Join-Path $workspace 'dist\Notch\Notch.exe') -ArgumentList '--self-check' -WindowStyle Hidden -PassThru -Wait
if ($check.ExitCode) { throw 'Packaged self-check failed.' }
& $interpreter scripts\check_worker.py dist\Notch
if ($LASTEXITCODE) { throw 'Packaged worker check failed.' }
& $interpreter scripts\build_installer.py
if ($LASTEXITCODE) { throw 'Installer build failed.' }
Compress-Archive -Path dist\Notch -DestinationPath dist\Notch-Windows-x64.zip -Force
Get-FileHash dist\Notch-Windows-x64.zip -Algorithm SHA256
