# Сборка одного исполняемого файла ML Launcher.
# Запуск: powershell -ExecutionPolicy Bypass -File .\build.ps1
$ErrorActionPreference = "Stop"

Set-Location -Path $PSScriptRoot

Write-Host "[1/3] Проверка Python и зависимостей..."
python --version
python -m pip install --upgrade --quiet pyinstaller

Write-Host "[2/3] Тесты..."
$env:PYTHONIOENCODING = "utf-8"
python -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { throw "Тесты не прошли, сборка остановлена" }

Write-Host "[3/3] Сборка MLLauncher.exe..."
python scripts/make_version_info.py
if ($LASTEXITCODE -ne 0) { throw "Не удалось создать version_info.txt" }
python -m PyInstaller --noconfirm --clean --onefile --console `
    --name MLLauncher `
    --icon "launcher/static/icon.ico" `
    --version-file "build/version_info.txt" `
    --add-data "launcher/static;launcher/static" `
    --add-data "launcher/locales;launcher/locales" `
    run.py

if ($LASTEXITCODE -ne 0) { throw "PyInstaller завершился с ошибкой" }

$exe = Join-Path $PSScriptRoot "dist\MLLauncher.exe"
if (-not (Test-Path $exe)) { throw "Не найден $exe" }
Write-Host "Готово: $exe"
Write-Host "Запуск: `"$exe`" --root `"D:\MLData`""
