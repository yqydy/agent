[CmdletBinding()]
param(
    [string] $DataDir,
    [string] $PackageDir,
    [ValidateRange(1, 65535)] [int] $Port = 8080,
    [ValidateRange(1, 600)] [int] $StartupTimeoutSeconds = 90,
    [switch] $NoBrowser
)

. (Join-Path $PSScriptRoot 'WeKnora.Runtime.ps1')
if (-not $DataDir) { $DataDir = $DefaultDataDir }
if (-not $PackageDir) { $PackageDir = $DefaultPackageDir }
$DataDir = Get-AbsolutePath $DataDir
$PackageDir = Get-AbsolutePath $PackageDir
Assert-SeparateDirectories $DataDir $PackageDir
$readerPython = Join-Path $PackageDir 'docreader/venv/Scripts/python.exe'
if (Test-Path -LiteralPath $readerPython -PathType Leaf) {
    & (Join-Path $PSScriptRoot 'Start-DocReader.ps1') -PackageDir $PackageDir -DataDir $DataDir
}

$executable = Join-Path $PackageDir 'WeKnora-lite.exe'
foreach ($required in @($executable, (Join-Path $PackageDir 'web/index.html'), (Join-Path $PackageDir 'config/config.yaml'))) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Runtime package is incomplete. Missing $required"
    }
}

$rootUrl = "http://127.0.0.1:$Port"
$lock = Enter-InstanceLock $DataDir
try {
    $state = Get-InstanceState $DataDir
    $running = Get-InstanceProcess $state
    if ($null -ne $running) {
        if ($state.Port -ne $Port -or $state.Executable -ne $executable -or -not (Test-InstanceHealth $rootUrl)) {
            throw 'This directory already has a running instance with a different port, package or health status.'
        }
    } else {
        $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
        try { $listener.Start() } catch {
            throw "The loopback port $Port is not available."
        } finally { $listener.Stop() }

        $envFile = Join-Path $DataDir '.env.lite'
        if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
            $template = Get-Content -LiteralPath (Join-Path (Split-Path $PSScriptRoot -Parent) 'config/.env.lite.example') -Raw
            $configuration = $template.Replace('REPLACE_AES_KEY', (New-InstanceSecret 16)).
                Replace('REPLACE_JWT_SECRET', (New-InstanceSecret 32))
            [IO.File]::WriteAllText($envFile, $configuration)
        }
        $logDir = Join-Path $DataDir 'logs'
        $filesDir = Join-Path $DataDir 'files'
        [void][IO.Directory]::CreateDirectory($logDir)
        [void][IO.Directory]::CreateDirectory($filesDir)
        $stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ')
        $stdout = Join-Path $logDir "$stamp.out.log"
        $stderr = Join-Path $logDir "$stamp.err.log"
        $environment = @{
            ENV_FILE = $envFile
            DB_DRIVER = 'sqlite'
            DB_PATH = Join-Path $DataDir 'weknora.db'
            STORAGE_TYPE = 'local'
            LOCAL_STORAGE_BASE_DIR = $filesDir
            RETRIEVE_DRIVER = 'sqlite'
            STREAM_MANAGER_TYPE = 'memory'
            SERVER_HOST = '127.0.0.1'
            SERVER_PORT = [string]$Port
            WEKNORA_WEB_DIR = Join-Path $PackageDir 'web'
            LOG_LEVEL = 'warn'
            LOG_PATH = Join-Path $logDir "$stamp.log"
            SYSTEM_AES_KEY = $null
            JWT_SECRET = $null
            GIN_MODE = 'release'
            NEO4J_ENABLE = 'false'
            WEKNORA_SANDBOX_MODE = 'disabled'
            CONVERSATION_SUMMARY_MAX_COMPLETION_TOKENS = '8192'
        }
        if (Test-Path -LiteralPath $readerPython -PathType Leaf) { $environment.DOCREADER_ADDR = '127.0.0.1:50051'; $environment.DOCREADER_TRANSPORT = 'grpc' }
        $previous = @{}
        try {
            foreach ($key in $environment.Keys) {
                $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
                [Environment]::SetEnvironmentVariable($key, $environment[$key], 'Process')
            }
            $running = Start-Process -FilePath $executable -WorkingDirectory $PackageDir -PassThru -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr
        } finally {
            foreach ($key in $previous.Keys) {
                [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
            }
        }

        $statePath = Join-Path $DataDir 'process.json'
        $stage = "$statePath.$stamp"
        try {
            $state = @{
                ProcessId = $running.Id
                StartTicks = $running.StartTime.ToUniversalTime().Ticks.ToString()
                Executable = $executable
                Port = $Port
            }
            [IO.File]::WriteAllText($stage, ($state | ConvertTo-Json))
            Move-Item -LiteralPath $stage -Destination $statePath -Force

            $ready = $false
            $timer = [Diagnostics.Stopwatch]::StartNew()
            while (-not $running.HasExited -and $timer.Elapsed.TotalSeconds -lt $StartupTimeoutSeconds) {
                if (Test-InstanceHealth $rootUrl) {
                    $processId = $running.Id
                    $bindings = @(netstat.exe -a -n -o | Where-Object {
                        $_ -match "^\s*TCP\s+(\S+)\s+(?:0\.0\.0\.0:0|\[::\]:0)\s+\S+\s+$processId\s*$"
                    })
                    if ($bindings.Count -eq 1 -and $bindings[0] -match "^\s*TCP\s+127\.0\.0\.1:$Port\s") {
                        $ready = $true
                        break
                    }
                    throw 'The application did not bind exclusively to the configured loopback endpoint.'
                }
                Start-Sleep -Milliseconds 400
            }
            if ($running.HasExited) { throw "The application exited during startup with code $($running.ExitCode)." }
            if (-not $ready) { throw 'The application health check timed out.' }
        } catch {
            if (-not $running.HasExited) {
                $running.Kill()
                $running.WaitForExit()
            }
            throw "$($_.Exception.Message) Startup logs are under $logDir."
        } finally {
            if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage }
        }
    }
} finally {
    $lock.Dispose()
}

if (-not $NoBrowser) { Start-Process -FilePath $rootUrl }
[pscustomobject]@{ Url = $rootUrl; DataDirectory = $DataDir; ProcessId = $running.Id }
