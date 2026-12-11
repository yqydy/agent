[CmdletBinding()]
param(
    [ValidateRange(1, 65535)] [int] $Port = 8090,
    [string] $DataDir = '',
    [switch] $NoBrowser,
    [switch] $SkipWebSearch
)

$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
if (-not $DataDir) { $DataDir = Join-Path $env:LOCALAPPDATA 'UniversityPartyAI' }
[void][IO.Directory]::CreateDirectory($DataDir)

$venvPy = Join-Path $project 'runtime\venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPy -PathType Leaf)) {
    throw "未找到 Python 虚拟环境，请先运行 .\scripts\Setup-Env.ps1"
}
if (-not (Test-Path -LiteralPath (Join-Path $project 'frontend\dist\index.html') -PathType Leaf)) {
    throw "未找到前端构建产物，请先在 frontend 目录运行 npm run build"
}

if (-not $SkipWebSearch) {
    $wsHealthy = $false
    try {
        $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8317/health' -TimeoutSec 2 -UseBasicParsing
        if ($r.StatusCode -eq 200) { $wsHealthy = $true }
    } catch {}
    if (-not $wsHealthy) {
        $wsStart = Join-Path $project 'runtime\open-websearch-plugin-1.0.0\start.ps1'
        $wsToolkit = Join-Path $project 'runtime\open-websearch-toolkit-1.0.0\server'
        if ((Test-Path -LiteralPath $wsStart -PathType Leaf) -and (Test-Path -LiteralPath $wsToolkit -PathType Container)) {
            Write-Output "正在后台拉起 open-websearch 联网搜索服务..."
            Start-Process -FilePath 'powershell.exe' -ArgumentList @(
                '-NoProfile', '-ExecutionPolicy', 'Bypass',
                '-File', "`"$wsStart`"",
                '-ToolkitServer', "`"$wsToolkit`""
            ) -WindowStyle Minimized | Out-Null
        }
    }
}

$healthUrl = "http://127.0.0.1:$Port/api/health"
$alreadyUp = $false
try {
    $resp = Invoke-WebRequest -Uri $healthUrl -TimeoutSec 2 -UseBasicParsing
    if ($resp.StatusCode -eq 200 -and $resp.Content -match '"service"\s*:\s*"university-party-ai"') {
        $alreadyUp = $true
    } elseif ($resp.StatusCode -eq 200) {
        throw "端口 $Port 已被其他程序占用。"
    }
} catch {
    if ($_.Exception.Message -match '已被其他程序占用') { throw }
}

if (-not $alreadyUp) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
    try { $listener.Start() } catch { throw "回环端口 $Port 不可用。" } finally { $listener.Stop() }

    $logDir = Join-Path $DataDir 'logs'
    [void][IO.Directory]::CreateDirectory($logDir)
    $stdout = Join-Path $logDir 'app.out.log'
    $stderr = Join-Path $logDir 'app.err.log'

    $env:PARTY_AI_DATA_DIR = $DataDir
    $env:PARTY_AI_PORT = [string]$Port
    $backendDir = Join-Path $project 'backend'

    $proc = Start-Process -FilePath $venvPy -ArgumentList @(
        '-m', 'uvicorn', 'app.main:app',
        '--host', '127.0.0.1',
        '--port', [string]$Port
    ) -WorkingDirectory $backendDir -WindowStyle Hidden -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr

    $pidFile = Join-Path $DataDir 'app-process.json'
    @{
        ProcessId = $proc.Id
        Port = $Port
        StartedAt = [DateTime]::UtcNow.ToString('o')
    } | ConvertTo-Json | Set-Content -LiteralPath $pidFile -Encoding UTF8

    $ready = $false
    for ($i = 0; $i -lt 50; $i++) {
        Start-Sleep -Milliseconds 300
        if ($proc.HasExited) { break }
        try {
            $r = Invoke-WebRequest -Uri $healthUrl -TimeoutSec 2 -UseBasicParsing
            if ($r.StatusCode -eq 200 -and $r.Content -match '"service"\s*:\s*"university-party-ai"') {
                $ready = $true
                break
            }
        } catch {}
    }
    if (-not $ready) {
        if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
        throw "自研知识库服务启动失败，请查看日志：$stderr"
    }
}

$appUrl = "http://127.0.0.1:$Port/"
if (-not $NoBrowser) { Start-Process $appUrl }
Write-Output "高校党建知识库已启动：$appUrl"
