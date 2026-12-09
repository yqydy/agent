[CmdletBinding()]
param([string] $PackageDir, [string] $DataDir)
$ErrorActionPreference = 'Stop'
if (-not $PackageDir) { $PackageDir = Join-Path (Split-Path $PSScriptRoot -Parent) 'runtime' }
if (-not $DataDir) { $DataDir = Join-Path $env:LOCALAPPDATA 'UniversityPartyAI' }
$readerDir = Join-Path $PackageDir 'docreader'
$python = [IO.Path]::GetFullPath((Join-Path $readerDir 'venv/Scripts/python.exe'))
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'DocReader is not installed. Run Setup-DocReader.ps1 first.' }
$listener = @(Get-NetTCPConnection -LocalPort 50051 -State Listen -ErrorAction SilentlyContinue)
if ($listener.Count -gt 0) {
    if ($listener.Count -ne 1 -or $listener[0].LocalAddress -ne '127.0.0.1') { throw 'DocReader port 50051 is already in use.' }
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener[0].OwningProcess)"
    $parent = if ($process) { Get-CimInstance Win32_Process -Filter "ProcessId=$($process.ParentProcessId)" }
    if (-not $process -or $process.CommandLine -notmatch 'docreader\.main' -or -not $parent -or $parent.ExecutablePath -ine $python) { throw 'DocReader port 50051 is occupied by another process.' }
    return
}
$logDir = Join-Path $DataDir 'logs'
[void][IO.Directory]::CreateDirectory($logDir)
$process = Start-Process -FilePath $python -ArgumentList '-m','docreader.main' -WorkingDirectory $readerDir -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logDir 'docreader.out.log') -RedirectStandardError (Join-Path $logDir 'docreader.err.log')
for ($i = 0; $i -lt 100; $i++) {
    Start-Sleep -Milliseconds 200
    if ($process.HasExited) { throw "DocReader exited during startup. See $logDir/docreader.err.log" }
    $test = [Net.Sockets.TcpClient]::new()
    try { $test.Connect('127.0.0.1', 50051); return } catch {} finally { $test.Dispose() }
}
throw "DocReader startup timed out. See $logDir/docreader.err.log"
