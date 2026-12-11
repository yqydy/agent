[CmdletBinding()]
param(
    [string] $DataDir = ''
)

$ErrorActionPreference = 'Stop'
if (-not $DataDir) { $DataDir = Join-Path $env:LOCALAPPDATA 'UniversityPartyAI' }
$pidFile = Join-Path $DataDir 'app-process.json'

if (Test-Path -LiteralPath $pidFile -PathType Leaf) {
    $info = Get-Content -LiteralPath $pidFile -Raw | ConvertFrom-Json
    if ($info.ProcessId) {
        $proc = Get-Process -Id ([int]$info.ProcessId) -ErrorAction SilentlyContinue
        if ($proc) {
            Stop-Process -Id $proc.Id -Force
            Write-Output "已停止服务进程 PID $($proc.Id)"
        }
    }
    Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
} else {
    Write-Output "未找到运行记录文件：$pidFile"
}
