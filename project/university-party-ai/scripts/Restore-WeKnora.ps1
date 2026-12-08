[CmdletBinding()]
param([Parameter(Mandatory)] [string] $BackupDir, [Parameter(Mandatory)] [string] $DataDir)

. (Join-Path $PSScriptRoot 'WeKnora.Runtime.ps1')
$BackupDir = Get-AbsolutePath $BackupDir
$DataDir = Get-AbsolutePath $DataDir
Assert-SeparateDirectories $BackupDir $DataDir
$manifest = Get-Content -LiteralPath (Join-Path $BackupDir 'manifest.json') -Raw | ConvertFrom-Json
if ($manifest.Version -ne 1 -or 'weknora.db' -notin $manifest.Files.Path) { throw 'Invalid snapshot manifest.' }

$index = @(Get-SnapshotIndex $BackupDir)
Assert-SnapshotIndex $manifest.Files $index
Publish-Snapshot $BackupDir $DataDir $index
Get-Item -LiteralPath $DataDir
