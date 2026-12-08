[CmdletBinding()]
param([string] $DataDir, [Parameter(Mandatory)] [string] $BackupDir)

. (Join-Path $PSScriptRoot 'WeKnora.Runtime.ps1')
if (-not $DataDir) { $DataDir = $DefaultDataDir }
$DataDir = Get-AbsolutePath $DataDir
$BackupDir = Get-AbsolutePath $BackupDir
Assert-SeparateDirectories $DataDir $BackupDir
if (-not (Test-Path -LiteralPath (Join-Path $DataDir 'weknora.db') -PathType Leaf)) { throw 'The instance database is missing.' }

$lock = Enter-InstanceLock $DataDir
try {
    if ($null -ne (Get-InstanceProcess (Get-InstanceState $DataDir))) {
        throw 'Stop the managed application before backing up its data.'
    }
    $index = @(Get-SnapshotIndex $DataDir)
    Publish-Snapshot $DataDir $BackupDir $index -IncludeManifest
    Get-Item -LiteralPath $BackupDir
} finally {
    $lock.Dispose()
}
