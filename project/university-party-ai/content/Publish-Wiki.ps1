#requires -Version 7.0
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)]
    [Guid] $WikiLibraryId,

    [Parameter(Mandatory)]
    [string] $ReviewedCatalogPath,

    [Uri] $BaseUrl = 'http://127.0.0.1:8080'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if (-not $BaseUrl.IsAbsoluteUri -or -not $BaseUrl.IsLoopback -or
    $BaseUrl.Scheme -notin @('http', 'https') -or $BaseUrl.AbsolutePath -ne '/' -or
    $BaseUrl.UserInfo -or $BaseUrl.Query -or $BaseUrl.Fragment) {
    throw 'BaseUrl must be an absolute loopback origin with no credentials or path.'
}
if ([string]::IsNullOrWhiteSpace($env:WEKNORA_CONTENT_TOKEN)) {
    throw 'Set WEKNORA_CONTENT_TOKEN to the local workspace access token.'
}

$api = $BaseUrl.AbsoluteUri.TrimEnd('/') + '/api/v1'
$headers = @{ Authorization = "Bearer $($env:WEKNORA_CONTENT_TOKEN)" }
$catalog = Get-Content -Raw -Encoding UTF8 -LiteralPath $ReviewedCatalogPath | ConvertFrom-Json
$seed = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $PSScriptRoot 'catalog.json') | ConvertFrom-Json
$manifest = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $PSScriptRoot 'wiki-pages.json') | ConvertFrom-Json
$documents = @{}
$libraries = @{}
$documentIds = [System.Collections.Generic.HashSet[Guid]]::new()

function Get-Library([Guid] $Id) {
    $key = $Id.ToString()
    if (-not $libraries.ContainsKey($key)) {
        $result = Invoke-RestMethod -Uri "$api/knowledge-bases/$key" -Headers $headers -TimeoutSec 15
        $libraries[$key] = $result.data
    }
    return $libraries[$key]
}

$wikiLibrary = Get-Library $WikiLibraryId
if ($wikiLibrary.name -ne $seed.wikiLibrary -or -not $wikiLibrary.capabilities.wiki -or
    $wikiLibrary.wiki_config.auto_generate -ne $false) {
    throw "Select the named Wiki library with automatic generation disabled: $($seed.wikiLibrary)"
}

foreach ($source in $seed.sources) {
    $matches = @($catalog.sources | Where-Object id -EQ $source.id)
    if ($matches.Count -ne 1) {
        throw "Expected one ledger entry: $($source.id)"
    }
    $reviewed = $matches[0]
    if ($reviewed.version -ne $source.version -or $reviewed.targetLibrary -ne $source.targetLibrary) {
        throw "Reviewed entry differs from the packaged version or library: $($source.id)"
    }
    if ($reviewed.review -ne 'approved') {
        throw "Review is not complete: $($source.id)"
    }
    if (-not $source.targetLibrary) {
        continue
    }
    $documentId = [Guid]::Parse($reviewed.weknoraDocumentId)
    if (-not $documentIds.Add($documentId)) {
        throw "Duplicate WeKnora document ID: $($source.id)"
    }
    $item = (Invoke-RestMethod -Uri "$api/knowledge/$documentId" -Headers $headers -TimeoutSec 15).data
    $library = Get-Library ([Guid]::Parse($item.knowledge_base_id))
    if ($library.name -ne $source.targetLibrary -or $item.parse_status -ne 'completed' -or
        $item.title -cne $source.displayName) {
        throw "Wrong document title, library, or indexing status: $($source.id)"
    }
    $documents[$source.id] = $item
}

$wiki = "$api/knowledgebase/$WikiLibraryId/wiki"
$actions = @(foreach ($page in $manifest) {
    if ($page.slug -cnotmatch '^concept/[a-z0-9-]+$') {
        throw "Invalid Wiki slug: $($page.slug)"
    }
    $content = [IO.File]::ReadAllText((Join-Path $PSScriptRoot $page.path))
    $sourceRefs = @(foreach ($reference in $page.sources) {
        $document = $documents[$reference.sourceId]
        if ($document) {
            "$($document.id)|$($document.title)"
        }
    })

    $lookup = @{
        Uri = "$wiki/pages/$($page.slug)"
        Headers = $headers
        TimeoutSec = 15
        SkipHttpErrorCheck = $true
        StatusCodeVariable = 'pageStatus'
    }
    $current = Invoke-RestMethod @lookup
    switch ([int]$pageStatus) {
        404 {
            @{
                slug = $page.slug
                title = $page.title
                content = $content
                page_type = 'concept'
                status = 'published'
                source_refs = $sourceRefs
            }
        }
        200 {
            $expectedRefs = ($sourceRefs | Sort-Object) -join '|'
            $currentRefs = ($current.source_refs | Sort-Object) -join '|'
            if ($current.content.TrimEnd() -cne $content.TrimEnd() -or $current.title -cne $page.title -or
                $current.status -ne 'published' -or $expectedRefs -cne $currentRefs) {
                throw "Existing page differs from the approved seed: $($page.slug)"
            }
        }
        default { throw "Wiki page lookup failed with HTTP $pageStatus on $($page.slug)" }
    }
})

if ($PSCmdlet.ShouldProcess($wikiLibrary.name, "Publish $($actions.Count) approved Wiki pages")) {
    foreach ($action in $actions) {
        $request = @{
            Method = 'Post'
            Uri = "$wiki/pages"
            Headers = $headers
            ContentType = 'application/json; charset=utf-8'
            Body = ($action | ConvertTo-Json -Depth 5 -Compress)
            TimeoutSec = 15
        }
        Invoke-RestMethod @request | Out-Null
    }
    Invoke-RestMethod -Method Post -Uri "$wiki/rebuild-links" -Headers $headers -TimeoutSec 30 | Out-Null
}

Write-Output ("Validated {0} Wiki pages and {1} source documents." -f $manifest.Count, $documents.Count)
