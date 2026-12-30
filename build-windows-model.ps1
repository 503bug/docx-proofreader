# Win7 SP1 64 位 MacBERT 模型版构建脚本。构建机需安装 Python 3.8.10 64 位。
# 双模型包默认读取仓库同级 model-pack；可用 MODEL_PACK_DIR / MODEL_PACK_V2_DIR 覆盖单个模型目录。
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py38 = Get-Command py -ErrorAction SilentlyContinue
if (-not $py38) {
    throw "未找到 Python Launcher（py）。请安装 Python 3.8.10 64 位，并勾选安装 Python Launcher。"
}
& py -3.8 -c "import sys, struct; assert sys.version_info[:3] == (3, 8, 10); assert struct.calcsize('P') * 8 == 64"
if ($LASTEXITCODE -ne 0) {
    throw "未检测到 Python 3.8.10 64 位。请安装 Python 3.8.10 64 位后重试。"
}

if (-not (Test-Path ".venv-model\Scripts\python.exe")) {
    & py -3.8 -m venv .venv-model
    if ($LASTEXITCODE -ne 0) { throw "创建 .venv-model 失败。" }
}
$python = ".venv-model\Scripts\python.exe"
$pythonBase = & $python -c "import sys; print(sys.base_prefix)"
$tclRoot = Join-Path $pythonBase "tcl\tcl8.6"
$tkRoot = Join-Path $pythonBase "tcl\tk8.6"
if (-not (Test-Path (Join-Path $tclRoot "init.tcl")) -or -not (Test-Path (Join-Path $tkRoot "tk.tcl"))) {
    throw "Python 3.8 安装缺少完整 Tcl/Tk 数据（需要 tcl\tcl8.6\init.tcl 与 tcl\tk8.6\tk.tcl）。"
}
& $python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "升级 pip 失败。" }
& $python -m pip install -r requirements.txt -r requirements-model.txt "pyinstaller==5.13.2"
if ($LASTEXITCODE -ne 0) { throw "安装构建依赖失败。" }

$modelRoot = Join-Path (Split-Path $PSScriptRoot -Parent) "model-pack"
$modelSource = $env:MODEL_PACK_DIR
if (-not $modelSource) { $modelSource = Join-Path $modelRoot "macbert4csc-int8" }
$modelSourceV2 = $env:MODEL_PACK_V2_DIR
if (-not $modelSourceV2) { $modelSourceV2 = Join-Path $modelRoot "macbert4csc-v2-int8" }
foreach ($source in @($modelSource, $modelSourceV2)) {
    if (-not (Test-Path (Join-Path $source "model.onnx")) -or
        -not (Test-Path (Join-Path $source "vocab.txt")) -or
        -not (Test-Path (Join-Path $source "manifest.json"))) {
        throw "模型包不完整：$source（需要 model.onnx、vocab.txt、manifest.json）。"
    }
}

& $python -m PyInstaller `
    --noconfirm --clean --onefile --windowed `
    --collect-all onnxruntime `
    --name "文档校对-MacBERT版" `
    --paths src `
    --add-data "$tclRoot;tcl" `
    --add-data "$tkRoot;tk" `
    gui_main.pyw
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败。" }

foreach ($entry in @(@{ Name = "macbert4csc-int8"; Source = $modelSource },
                    @{ Name = "macbert4csc-v2-int8"; Source = $modelSourceV2 })) {
    $modelsDir = Join-Path "dist" ("models\" + $entry.Name)
    New-Item -ItemType Directory -Force -Path $modelsDir | Out-Null
    Copy-Item -Force (Join-Path $entry.Source "model.onnx") $modelsDir
    Copy-Item -Force (Join-Path $entry.Source "vocab.txt") $modelsDir
    Copy-Item -Force (Join-Path $entry.Source "manifest.json") $modelsDir
}

Write-Host "构建完成：dist\文档校对-MacBERT版.exe"
Write-Host "双模型包已放在 exe 同级 models\macbert4csc-int8 与 models\macbert4csc-v2-int8。"
