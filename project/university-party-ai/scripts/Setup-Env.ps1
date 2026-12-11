[CmdletBinding()]
param(
    [string] $Python = 'D:\python\python.exe'
)

$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$venvDir = Join-Path $project 'runtime\venv'
$reqFile = Join-Path $project 'backend\requirements.txt'

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $cmd) { throw "未找到 Python 3.12，请通过 -Python 参数指定路径。" }
    $Python = $cmd.Source
}

Write-Output "[1/3] 初始化 Python 虚拟环境：$venvDir"
if (-not (Test-Path -LiteralPath (Join-Path $venvDir 'Scripts\python.exe') -PathType Leaf)) {
    & $Python -m venv $venvDir
    if ($LASTEXITCODE -ne 0) { throw "创建虚拟环境失败。" }
}

$venvPy = Join-Path $venvDir 'Scripts\python.exe'
$venvPip = Join-Path $venvDir 'Scripts\pip.exe'

Write-Output "[2/3] 安装后端依赖..."
& $venvPy -m pip install --upgrade pip
& $venvPip install -r $reqFile
if ($LASTEXITCODE -ne 0) {
    & $venvPip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r $reqFile
    if ($LASTEXITCODE -ne 0) { throw "后端依赖安装失败。" }
}

Write-Output "[3/3] 构建前端静态产物..."
Push-Location (Join-Path $project 'frontend')
try {
    npm ci
    if ($LASTEXITCODE -ne 0) { throw "npm ci 失败。" }
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "npm run build 失败。" }
} finally {
    Pop-Location
}

Write-Output "环境初始化完成！请运行 Start-App.cmd 启动系统。"
