$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONUTF8 = '1'
& "$PSScriptRoot\.venv\Scripts\python.exe" -X utf8 -m PyInstaller --noconfirm --onefile --windowed --name DamaiHelper --distpath dist --workpath build --specpath build server.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
foreach ($name in @('index.html', 'rehearsal.py', 'reservation.py', 'purchase.py', 'damai_app_v2.py', 'calibrate.py')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination (Join-Path $PSScriptRoot 'dist') -Force
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'config.example.jsonc') -Destination (Join-Path $PSScriptRoot 'dist\config.jsonc')
