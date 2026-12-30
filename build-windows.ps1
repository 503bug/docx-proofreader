# Win7 SP1 64 位桌面版构建脚本。构建机需安装 Python 3.8.10 64 位。
# 用法：powershell -ExecutionPolicy Bypass -File build-windows.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py38 = Get-Command py -ErrorAction SilentlyContinue
if (-not $py38) {
    throw "未找到 Python Launcher（py）。请安装 Python 3.8.10 64 位，并勾选安装 Python Launcher。"
}
& py -3.8 -c "import sys, struct; assert sys.version_info[:3] == (3, 8, 10); assert struct.calcsize('P') * 8 == 64"
if ($LASTEXITCODE -ne 0) {
    throw "未检测到 Python 3.8.10 64 位。请安装 Python 3.8.10 64 位后重试（Win7 目标固定使用此版本）。"
}

if (-not (Test-Path ".venv-win7\Scripts\python.exe")) {
    & py -3.8 -m venv .venv-win7
    if ($LASTEXITCODE -ne 0) { throw "创建 .venv-win7 失败。" }
}
$python = ".venv-win7\Scripts\python.exe"
$pythonBase = & $python -c "import sys; print(sys.base_prefix)"
$tclRoot = Join-Path $pythonBase "tcl\tcl8.6"
$tkRoot = Join-Path $pythonBase "tcl\tk8.6"
if (-not (Test-Path (Join-Path $tclRoot "init.tcl")) -or -not (Test-Path (Join-Path $tkRoot "tk.tcl"))) {
    throw "Python 3.8 安装缺少完整 Tcl/Tk 数据（需要 tcl\tcl8.6\init.tcl 与 tcl\tk8.6\tk.tcl）。"
}
& $python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "升级 pip 失败。" }
& $python -m pip install -r requirements.txt "pyinstaller==5.13.2"
if ($LASTEXITCODE -ne 0) { throw "安装构建依赖失败。" }

& $python -m PyInstaller `
    --noconfirm --clean --onefile --windowed `
    --name "文档校对" `
    --paths src `
    --add-data "$tclRoot;tcl" `
    --add-data "$tkRoot;tk" `
    gui_main.pyw
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败。" }

Write-Host ""
Write-Host "构建完成：dist\文档校对.exe"
Write-Host "普通用户双击此 exe 即可运行；全程不会显示黑色控制台窗口。"
