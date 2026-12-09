[CmdletBinding()]
param([Parameter(Mandatory)] [string] $BackupFile)
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$source = Join-Path $project 'data/agent-history.sqlite'
if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw 'Agent history database not found.' }
$target = [IO.Path]::GetFullPath($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BackupFile))
if (Test-Path -LiteralPath $target) { throw 'Use a new backup file.' }
[void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
$python = Join-Path $project 'runtime/docreader/venv/Scripts/python.exe'
& $python (Join-Path $project 'agent/backup_history.py') $source $target
if ($LASTEXITCODE -ne 0) { throw 'Agent history backup failed.' }
Get-Item -LiteralPath $target
