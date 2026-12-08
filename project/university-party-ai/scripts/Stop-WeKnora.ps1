[CmdletBinding()]
param([string] $DataDir)

. (Join-Path $PSScriptRoot 'WeKnora.Runtime.ps1')
if (-not $DataDir) { $DataDir = $DefaultDataDir }
$DataDir = Get-AbsolutePath $DataDir
if (-not (Test-Path -LiteralPath $DataDir -PathType Container)) { return }
$lock = Enter-InstanceLock $DataDir
try {
    $process = Get-InstanceProcess (Get-InstanceState $DataDir)
    if ($null -ne $process) {
        $process.Kill()
        $process.WaitForExit()
    }
    $statePath = Join-Path $DataDir 'process.json'
    if (Test-Path -LiteralPath $statePath) { Remove-Item -LiteralPath $statePath }
} finally {
    $lock.Dispose()
}
