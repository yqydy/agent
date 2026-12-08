[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $SourceDir,
    [string] $PackageDir,
    [string] $Compiler = 'gcc',
    [string] $CxxCompiler = 'g++',
    [switch] $ReuseFrontend
)

. (Join-Path $PSScriptRoot 'WeKnora.Runtime.ps1')
if (-not $PackageDir) { $PackageDir = $DefaultPackageDir }
$SourceDir = Get-AbsolutePath $SourceDir
$PackageDir = Get-AbsolutePath $PackageDir
Assert-SeparateDirectories $SourceDir $PackageDir
if ((Get-Content -LiteralPath (Join-Path $SourceDir 'VERSION') -Raw).Trim() -ne '0.9.1') {
    throw 'Use the WeKnora v0.9.1 source archive.'
}
if (Test-Path -LiteralPath $PackageDir) { throw 'The package destination must be a new directory.' }

$go = (Get-Command go.exe -CommandType Application).Source
$npm = (Get-Command npm.cmd -CommandType Application).Source
$null = Get-Command $Compiler -CommandType Application
$null = Get-Command $CxxCompiler -CommandType Application
$parent = Split-Path $PackageDir -Parent
[void][IO.Directory]::CreateDirectory($parent)
$stage = Join-Path $parent ('.weknora-build-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($stage)
$environment = @{
    CGO_ENABLED = '1'
    CGO_CFLAGS = '-Wno-deprecated-declarations'
    CC = $Compiler
    CXX = $CxxCompiler
    GOOS = 'windows'
    GOARCH = 'amd64'
}
$previous = @{}
try {
    if (-not $ReuseFrontend) {
        Push-Location (Join-Path $SourceDir 'frontend')
        try {
            & $npm ci --no-audit --no-fund
            if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
            & $npm run build
            if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
        } finally { Pop-Location }
    }

    if (-not (Test-Path -LiteralPath (Join-Path $SourceDir 'frontend/dist/index.html'))) {
        throw 'Missing frontend/dist/index.html. Build the frontend first.'
    }
    # sqlite-vec requires the public SQLite C header on Windows. Use the same
    # SQLite amalgamation already locked by the upstream Go module.
    $headerDir = Join-Path $stage 'sqlite-header'
    [void][IO.Directory]::CreateDirectory($headerDir)
    Push-Location $SourceDir
    try {
        $sqlite = & $go mod download -json github.com/mattn/go-sqlite3 | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0 -or -not $sqlite.Dir) { throw 'Cannot locate the pinned SQLite amalgamation.' }
        [IO.File]::Copy((Join-Path $sqlite.Dir 'sqlite3-binding.h'), (Join-Path $headerDir 'sqlite3.h'))
    } finally { Pop-Location }
    $environment.CGO_CFLAGS = '-Wno-deprecated-declarations -DSQLITE_VEC_STATIC "-I{0}"' -f $headerDir

    foreach ($key in $environment.Keys) {
        $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $environment[$key], 'Process')
    }

    Push-Location $SourceDir
    try {
        $flags = '-w -s -extldflags "-static -pthread" -X github.com/Tencent/WeKnora/internal/handler.Version=0.9.1 -X github.com/Tencent/WeKnora/internal/handler.Edition=lite -X google.golang.org/protobuf/reflect/protoregistry.conflictPolicy=warn'
        & $go build -buildvcs=false -tags sqlite_fts5 -ldflags $flags -o (Join-Path $stage 'WeKnora-lite.exe') ./cmd/server
        if ($LASTEXITCODE -ne 0) { throw 'Native Windows backend build failed.' }
        Remove-Item -LiteralPath (Join-Path $headerDir 'sqlite3.h') -Force
        [IO.Directory]::Delete($headerDir)
        foreach ($item in @('config', 'migrations', 'LICENSE', 'THIRD_PARTY_NOTICES.md', 'licenses')) {
            Copy-Item -LiteralPath (Join-Path $SourceDir $item) -Destination $stage -Recurse
        }
        Copy-Item -LiteralPath (Join-Path $SourceDir 'frontend/dist') -Destination (Join-Path $stage 'web') -Recurse
        $version = & $go version
        $buildInfo = [ordered]@{ WeKnora = 'v0.9.1'; Edition = 'lite'; Go = $version; Compiler = $Compiler }
        $buildInfo | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stage 'build.json') -Encoding UTF8
    } finally { Pop-Location }

    [IO.Directory]::Move($stage, $PackageDir)
    Get-Item -LiteralPath $PackageDir
} finally {
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
    if ([IO.Directory]::Exists($stage) -and
        [IO.Path]::GetDirectoryName($stage) -eq $parent -and
        [IO.Path]::GetFileName($stage) -match '^\.weknora-build-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
}
