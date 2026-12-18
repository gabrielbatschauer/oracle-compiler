# Builds dist\oracle-compiler\ (PyInstaller --onedir) and dist\OracleCompiler-Setup.exe (Inno Setup).
# Run inside the activated .venv:  .\build.ps1
$ErrorActionPreference = 'Stop'
python test_core.py
python test_settings.py
pyinstaller --noconfirm --onedir --windowed --name oracle-compiler --icon icon.ico --add-data "icon.ico;." --splash splash.png oracle_compiler.py
$iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
& $iscc installer\oracle-compiler.iss
