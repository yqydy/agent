[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)] [string] $BackupDir,
    [string] $DataDir = ''
)

$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
if (-not $DataDir) { $DataDir = Join-Path $env:LOCALAPPDATA 'UniversityPartyAI' }
$dbPath = Join-Path $DataDir 'party-ai.sqlite'
if (-not (Test-Path -LiteralPath $dbPath -PathType Leaf)) {
    throw "找不到数据库文件：$dbPath"
}

[void][IO.Directory]::CreateDirectory($BackupDir)
$targetDb = Join-Path $BackupDir 'party-ai.sqlite'
$venvPy = Join-Path $project 'runtime\venv\Scripts\python.exe'
$pyCode = @"
import sqlite3
src = sqlite3.connect(r'$dbPath')
dst = sqlite3.connect(r'$targetDb')
with dst:
    src.backup(dst)
dst.close()
src.close()
print('SQLite backup OK:', r'$targetDb')
"@
$pyCode | & $venvPy -
if ($LASTEXITCODE -ne 0) { throw "数据库快照备份失败。" }

$uploads = Join-Path $DataDir 'uploads'
if (Test-Path -LiteralPath $uploads -PathType Container) {
    Copy-Item -LiteralPath $uploads -Destination (Join-Path $BackupDir 'uploads') -Recurse -Force
}
Write-Output "备份完成：$BackupDir"
