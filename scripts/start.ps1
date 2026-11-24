$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$pythonExe = Join-Path (Get-Location) '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) { throw '请先按README创建.venv并安装依赖' }
& $pythonExe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
