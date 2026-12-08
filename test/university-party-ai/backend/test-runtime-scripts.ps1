[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../../../')).Path
$scripts = Join-Path $root 'project/university-party-ai/scripts'
$testRoot = Join-Path (Join-Path $root 'artifacts/university-party-ai') ('windows-script-test-' + [Guid]::NewGuid().ToString('N'))
$data = Join-Path $testRoot 'test data'
$backup = Join-Path $testRoot 'test backup'
$restored = Join-Path $testRoot 'test restore'
$invalid = Join-Path $testRoot 'invalid restore'
$statePath = Join-Path $data 'process.json'

function Assert-Failure($Operation, [string] $Pattern) {
    try { & $Operation | Out-Null } catch {
        if ($_.Exception.Message -like $Pattern) { return }
        throw
    }
    throw "Expected matching failure: $Pattern"
}

foreach ($dir in @($data, (Join-Path $data 'sources'), (Join-Path $data 'ledger'))) {
    [void][IO.Directory]::CreateDirectory($dir)
}
[IO.File]::WriteAllText((Join-Path $data 'weknora.db'), 'database fixture')
[IO.File]::WriteAllText((Join-Path $data 'weknora.db-wal'), 'wal fixture')
[IO.File]::WriteAllText((Join-Path $data '.env.lite'), 'TEST=fixture')
[IO.File]::WriteAllText((Join-Path $data 'sources/original.txt'), 'local original')
[IO.File]::WriteAllText((Join-Path $data 'ledger/versions.txt'), 'version fixture')

$ownProcess = Get-Process -Id $PID
$state = @{
    ProcessId = $PID
    StartTicks = $ownProcess.StartTime.ToUniversalTime().Ticks.ToString()
    Executable = $ownProcess.Path
    Port = 8080
}
$state | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding UTF8
Assert-Failure { & "$scripts/Backup-WeKnora.ps1" -DataDir $data -BackupDir $backup } '*Stop the managed application*'

$state.Executable = Join-Path $testRoot 'other.exe'
$state | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding UTF8
Assert-Failure { & "$scripts/Stop-WeKnora.ps1" -DataDir $data } '*identity could not be verified*'

$state.StartTicks = '1'
$state | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding UTF8
& "$scripts/Stop-WeKnora.ps1" -DataDir $data
& "$scripts/Stop-WeKnora.ps1" -DataDir $data

& "$scripts/Backup-WeKnora.ps1" -DataDir $data -BackupDir $backup | Out-Null
& "$scripts/Restore-WeKnora.ps1" -DataDir $restored -BackupDir $backup | Out-Null
foreach ($relative in @('weknora.db', 'weknora.db-wal', '.env.lite', 'sources/original.txt', 'ledger/versions.txt')) {
    if ((Get-FileHash -LiteralPath (Join-Path $data $relative)).Hash -ne
        (Get-FileHash -LiteralPath (Join-Path $restored $relative)).Hash) {
        throw "Restore changed $relative"
    }
}

Assert-Failure { & "$scripts/Restore-WeKnora.ps1" -DataDir $restored -BackupDir $backup } '*destination must be a new directory*'
[IO.File]::AppendAllText((Join-Path $backup 'sources/original.txt'), 'corruption fixture')
Assert-Failure { & "$scripts/Restore-WeKnora.ps1" -DataDir $invalid -BackupDir $backup } '*checksum differs*'
if (Test-Path -LiteralPath $invalid) { throw 'Rejected restore left a destination.' }
"PASS: process identity, active backup guard, repeated stop, snapshot round-trip, overwrite and corruption guards."