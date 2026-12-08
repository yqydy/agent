Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$DefaultDataDir = Join-Path $env:LOCALAPPDATA 'UniversityPartyAI'
$DefaultPackageDir = Join-Path (Split-Path $PSScriptRoot -Parent) 'runtime'

function Get-AbsolutePath([string] $Path) {
    $resolved = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
    $full = [IO.Path]::GetFullPath($resolved)
    if ($full -eq [IO.Path]::GetPathRoot($full)) { throw 'Use a directory below the drive root.' }
    $full.TrimEnd([IO.Path]::DirectorySeparatorChar)
}

function Enter-InstanceLock([string] $Directory) {
    [void][IO.Directory]::CreateDirectory($Directory)
    try {
        [IO.File]::Open((Join-Path $Directory '.operation.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    } catch [IO.IOException] {
        throw 'Another start, stop or backup operation is using this data directory.'
    }
}

function Get-InstanceState([string] $Directory) {
    $statePath = Join-Path $Directory 'process.json'
    if (Test-Path -LiteralPath $statePath -PathType Leaf) {
        Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
    }
}

function Get-InstanceProcess($State) {
    if ($null -eq $State) { return }
    $process = Get-Process -Id ([int]$State.ProcessId) -ErrorAction SilentlyContinue
    if ($null -eq $process -or $process.HasExited) { return }
    if ($process.StartTime.ToUniversalTime().Ticks -ne [long]$State.StartTicks) { return }
    if ($process.Path -ne [string]$State.Executable) {
        throw 'The running process identity could not be verified.'
    }
    $process
}

function Test-InstanceHealth([string] $Url) {
    try {
        $health = Invoke-RestMethod -Uri "$Url/health" -TimeoutSec 2 -MaximumRedirection 0
        return $health.status -eq 'ok'
    } catch {
        return $false
    }
}

function New-InstanceSecret([int] $ByteCount) {
    $bytes = New-Object byte[] $ByteCount
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
}

function Assert-SeparateDirectories([string] $First, [string] $Second) {
    if ($First -ieq $Second -or
        $First.StartsWith($Second + '\', [StringComparison]::OrdinalIgnoreCase) -or
        $Second.StartsWith($First + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Specify separate directories that do not contain one another.'
    }
}

function Get-SnapshotFiles([string] $Directory) {
    $items = @(Get-ChildItem -LiteralPath $Directory -Force | Where-Object {
        $_.Name -notin @('.operation.lock', 'process.json', 'logs', 'manifest.json') -and
            $_.Name -notlike 'process.json.*'
    })
    $pending = [Collections.Generic.Queue[object]]::new()
    foreach ($item in $items) { $pending.Enqueue($item) }
    while ($pending.Count -gt 0) {
        $item = $pending.Dequeue()
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'A data directory contains a linked file or directory.'
        }
        if ($item.PSIsContainer) {
            foreach ($child in Get-ChildItem -LiteralPath $item.FullName -Force) {
                $pending.Enqueue($child)
            }
        } else {
            $item
        }
    }
}

function Get-SnapshotIndex([string] $Directory) {
    foreach ($file in Get-SnapshotFiles $Directory | Sort-Object FullName) {
        [pscustomobject]@{
            Path = $file.FullName.Substring($Directory.Length + 1).Replace('\', '/')
            Bytes = $file.Length
            SHA256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
        }
    }
}

function Assert-SnapshotIndex($Expected, $Observed) {
    if ($Expected.Count -ne $Observed.Count) { throw 'Snapshot file count differs.' }
    $byPath = @{}
    foreach ($entry in $Observed) { $byPath.Add($entry.Path, $entry) }
    foreach ($entry in $Expected) {
        if (-not $byPath.ContainsKey($entry.Path)) { throw 'Snapshot path differs.' }
        $actual = $byPath[$entry.Path]
        if ($actual.Bytes -ne $entry.Bytes -or $actual.SHA256 -ne $entry.SHA256) {
            throw 'Snapshot size or checksum differs.'
        }
        $byPath.Remove($entry.Path)
    }
}

function Publish-Snapshot([string] $Source, [string] $Destination, $Index, [switch] $IncludeManifest) {
    if (Test-Path -LiteralPath $Destination) { throw 'The destination must be a new directory.' }
    $parent = Split-Path $Destination -Parent
    [void][IO.Directory]::CreateDirectory($parent)
    $stage = Join-Path $parent ('.weknora-staging-' + [guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($stage)
    try {
        foreach ($file in Get-SnapshotFiles $Source) {
            $path = Join-Path $stage $file.FullName.Substring($Source.Length + 1)
            [void][IO.Directory]::CreateDirectory((Split-Path $path -Parent))
            [IO.File]::Copy($file.FullName, $path)
        }
        Assert-SnapshotIndex $Index @(Get-SnapshotIndex $stage)
        if ($IncludeManifest) {
            $manifest = [ordered]@{ Version = 1; CreatedAtUtc = [DateTime]::UtcNow.ToString('o'); Files = $Index }
            $manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $stage 'manifest.json') -Encoding UTF8
        }
        [IO.Directory]::Move($stage, $Destination)
    } finally {
        if ([IO.Directory]::Exists($stage) -and
            [IO.Path]::GetDirectoryName($stage) -eq $parent -and
            [IO.Path]::GetFileName($stage) -match '^\.weknora-staging-[0-9a-f]{32}$') {
            Remove-Item -LiteralPath $stage -Recurse -Force
        }
    }
}
