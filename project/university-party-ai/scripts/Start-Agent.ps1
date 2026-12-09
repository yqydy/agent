$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$null = & (Join-Path $PSScriptRoot 'Start-WeKnora.ps1') -NoBrowser
Copy-Item -LiteralPath (Join-Path $project 'agent/agent-bridge.html'), (Join-Path $project 'agent/agent-bridge.js') -Destination (Join-Path $project 'runtime/web') -Force
$python = Join-Path $project 'runtime/docreader/venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Python runtime missing. Set up the DocReader environment first.' }
if (-not (Test-Path -LiteralPath (Join-Path $project 'frontend/dist/index.html') -PathType Leaf)) { throw 'Frontend build missing. Run npm ci and npm run build in frontend.' }
$url = 'http://127.0.0.1:8090/'
try { $existing = Invoke-WebRequest -Uri $url -TimeoutSec 2 -UseBasicParsing } catch { $existing = $null }
if ($existing) {
    if ($existing.Content -notmatch '高校党建 · 知识问答') { throw 'Port 8090 is already in use by another application.' }
} else {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 8090)
    try { $listener.Start() } catch { throw 'Port 8090 is already in use.' } finally { $listener.Stop() }
    $process = Start-Process -FilePath $python -ArgumentList @('"' + (Join-Path $project 'agent/server.py') + '"') -WorkingDirectory $project -WindowStyle Hidden -PassThru
    $ready = $false
    for ($i = 0; $i -lt 50; $i++) {
        Start-Sleep -Milliseconds 200
        try { $response = Invoke-WebRequest -Uri $url -TimeoutSec 2 -UseBasicParsing; if ($response.Content -match '高校党建 · 知识问答') { $ready = $true; break } } catch {}
        if ($process.HasExited) { break }
    }
    if (-not $ready) { throw 'Could not start the knowledge assistant.' }
}
Start-Process $url
Write-Output "Knowledge assistant: $url"
