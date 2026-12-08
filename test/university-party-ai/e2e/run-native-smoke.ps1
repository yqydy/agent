[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $RunDirectory,
    [string] $PackageDir,
    [ValidateRange(1024, 65535)] [int] $Port = 18081,
    [ValidateRange(1024, 65535)] [int] $RestorePort = 18082
)

$ErrorActionPreference = 'Stop'
if ($Port -eq $RestorePort) { throw 'The original and restored instance ports must differ.' }
if (Test-Path -LiteralPath $RunDirectory) { throw 'Use a new run directory.' }

$project = Join-Path $PSScriptRoot '../../../project/university-party-ai'
$start = Join-Path $project 'scripts/Start-WeKnora.ps1'
$stop = Join-Path $project 'scripts/Stop-WeKnora.ps1'
$backup = Join-Path $project 'scripts/Backup-WeKnora.ps1'
$restore = Join-Path $project 'scripts/Restore-WeKnora.ps1'
foreach ($scriptFile in @($start, $stop, $backup, $restore)) {
    if (-not (Test-Path -LiteralPath $scriptFile -PathType Leaf)) {
        throw "Missing runtime script: $scriptFile"
    }
}

function Assert-ListeningState {
    param([int] $CheckPort, [bool] $ShouldListen)
    $listeners = @(
        [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
            Where-Object Port -eq $CheckPort
    )
    if ($ShouldListen -ne ($listeners.Count -gt 0)) {
        throw "Unexpected listener count for port $CheckPort."
    }
    foreach ($listener in $listeners) {
        if (-not [Net.IPAddress]::IsLoopback($listener.Address)) {
            throw "Port $CheckPort has a non-loopback listener."
        }
    }
}

function Test-WebEntry {
    param([int] $CheckPort)
    Assert-ListeningState $CheckPort $true
    $origin = "http://127.0.0.1:$CheckPort"
    $health = Invoke-RestMethod -Uri "$origin/health" -TimeoutSec 10
    $web = Invoke-WebRequest -Uri "$origin/" -UseBasicParsing -TimeoutSec 10
    if ($health.status -ne 'ok' -or $web.StatusCode -ne 200 -or
            $web.Headers['Content-Type'] -notmatch 'text/html') {
        throw "Native health or web entry check failed on port $CheckPort."
    }
}

function Invoke-AppApi {
    param([string] $Origin, [string] $Route, [hashtable] $Body, [string] $Token)
    $request = @{ Uri = "$Origin/api/v1/$Route"; TimeoutSec = 15 }
    if ($Token) { $request.Headers = @{ Authorization = "Bearer $Token" } }
    if ($Body) {
        $request.Method = 'Post'
        $request.ContentType = 'application/json; charset=utf-8'
        $request.Body = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 8 -Compress))
    }
    Invoke-RestMethod @request
}

function Get-AppToken {
    param([string] $Origin)
    $response = Invoke-AppApi $Origin 'auth/login' $login
    if (-not $response.token) { throw 'The login response did not contain a token.' }
    $response.token
}

function Assert-WikiPage {
    param([string] $Origin)
    $token = Get-AppToken $Origin
    $page = Invoke-AppApi $Origin "$wikiRoute/$slug" -Token $token
    if ($page.id -ne $createdPage.id -or $page.slug -ne $slug -or $page.content -ne $marker) {
        throw 'The Wiki page identifier or stored content changed.'
    }
}

Assert-ListeningState $Port $false
Assert-ListeningState $RestorePort $false
$root = (New-Item -ItemType Directory -Path $RunDirectory).FullName
$data = Join-Path $root 'data'
$backupDir = Join-Path $root 'backup'
$restoredData = Join-Path $root 'restored'
$origin = "http://127.0.0.1:$Port"
$restoredOrigin = "http://127.0.0.1:$RestorePort"
$slug = 'concept/acceptance-persistence'
$marker = 'Persistence ' + [guid]::NewGuid().ToString('N')
$login = @{ email = 'e2e@example.test'; password = 'Aa1!' + [guid]::NewGuid().ToString('N').Substring(0, 20) }
$primaryRunning = $false
$restoredRunning = $false
$startOptions = @{ NoBrowser = $true }
if ($PackageDir) { $startOptions.PackageDir = $PackageDir }
$original = Join-Path $project 'content/originals/party-constitution-2022.pdf'
if (-not (Test-Path -LiteralPath $original -PathType Leaf)) {
    throw 'Missing the public Constitution PDF for the original-file test.'
}
$originalHash = (Get-FileHash -LiteralPath $original -Algorithm SHA256).Hash
$originalRelativePath = 'sources/party-constitution-2022.pdf'

function Assert-PublicOriginal {
    param([string] $DataDirectory)
    $localOriginal = Join-Path $DataDirectory $originalRelativePath
    if ((Get-FileHash -LiteralPath $localOriginal -Algorithm SHA256).Hash -ne $originalHash) {
        throw 'The public PDF changed.'
    }
}

try {
    & $start -DataDir $data -Port $Port @startOptions
    $primaryRunning = $true
    Test-WebEntry $Port
    $null = New-Item -ItemType Directory -Path (Join-Path $data 'sources') -Force
    Copy-Item -LiteralPath $original -Destination (Join-Path $data $originalRelativePath)

    $registration = $login.Clone()
    $registration.username = 'e2e-test'
    $null = Invoke-AppApi $origin 'auth/register' $registration
    $token = Get-AppToken $origin

    $library = Invoke-AppApi $origin 'knowledge-bases' -Token $token -Body @{
        name = 'Acceptance Wiki'
        type = 'document'
        indexing_strategy = @{ wiki_enabled = $true; vector_enabled = $false }
        wiki_config = @{ auto_generate = $false }
    }
    if (-not $library.data.id) { throw 'Knowledge base creation returned no ID.' }
    $wikiRoute = "knowledgebase/$($library.data.id)/wiki/pages"
    $createdPage = Invoke-AppApi $origin $wikiRoute -Token $token -Body @{
        slug = $slug; title = 'Acceptance persistence'; content = $marker
        page_type = 'concept'; status = 'published'
    }
    if (-not $createdPage.id) { throw 'Wiki creation returned no ID.' }
    Assert-WikiPage $origin
    Assert-PublicOriginal $data

    & $stop -DataDir $data
    $primaryRunning = $false
    Assert-ListeningState $Port $false

    & $start -DataDir $data -Port $Port @startOptions
    $primaryRunning = $true
    Test-WebEntry $Port
    Assert-WikiPage $origin
    Assert-PublicOriginal $data

    & $stop -DataDir $data
    $primaryRunning = $false
    Assert-ListeningState $Port $false
    & $backup -DataDir $data -BackupDir $backupDir
    & $restore -BackupDir $backupDir -DataDir $restoredData

    & $start -DataDir $restoredData -Port $RestorePort @startOptions
    $restoredRunning = $true
    Test-WebEntry $RestorePort
    Assert-WikiPage $restoredOrigin
    Assert-PublicOriginal $restoredData
    & $stop -DataDir $restoredData
    $restoredRunning = $false
    Assert-ListeningState $RestorePort $false
    Write-Output 'Native smoke passed: loopback, health and web entry, Wiki and original preserved after restart and backup restore.'
}
finally {
    if ($restoredRunning) { & $stop -DataDir $restoredData }
    if ($primaryRunning) { & $stop -DataDir $data }
}
