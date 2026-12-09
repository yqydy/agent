[CmdletBinding()]
param([Parameter(Mandatory)] [string] $SourceDir, [string] $PackageDir, [string] $Python = 'python')
$ErrorActionPreference = 'Stop'
if (-not $PackageDir) { $PackageDir = Join-Path (Split-Path $PSScriptRoot -Parent) 'runtime' }
if ((Get-Content -LiteralPath (Join-Path $SourceDir 'VERSION') -Raw).Trim() -ne '0.9.1') { throw 'Use the WeKnora v0.9.1 source.' }
$target = Join-Path $PackageDir 'docreader'
if (Test-Path -LiteralPath $target) { throw 'DocReader destination already exists.' }
[void][IO.Directory]::CreateDirectory($target)
Copy-Item -LiteralPath (Join-Path $SourceDir 'docreader') -Destination $target -Recurse
$main = Join-Path $target 'docreader/main.py'
$code = [IO.File]::ReadAllText($main)
$old = 'f"[::]:{CONFIG.grpc_port}"'
if (-not $code.Contains($old)) { throw 'Unexpected DocReader bind configuration.' }
[IO.File]::WriteAllText($main, $code.Replace($old, 'f"127.0.0.1:{CONFIG.grpc_port}"'), [Text.UTF8Encoding]::new($false))
& $Python -m venv (Join-Path $target 'venv')
if ($LASTEXITCODE -ne 0) { throw 'Python virtual environment creation failed.' }
$pythonExe = Join-Path $target 'venv/Scripts/python.exe'
& $pythonExe -m pip install -r (Join-Path (Split-Path $PSScriptRoot -Parent) 'config/docreader-requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'DocReader dependencies failed to install.' }
& $pythonExe -m pip install --no-deps 'textract==1.5.0'
if ($LASTEXITCODE -ne 0) { throw 'DocReader textract installation failed.' }
Push-Location $target
try { & $pythonExe -c 'import docreader.main'; if ($LASTEXITCODE -ne 0) { throw 'DocReader import failed.' } } finally { Pop-Location }
Write-Output "DocReader installed at $target"
