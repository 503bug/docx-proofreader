# 文档校对（docx-proofreader）

面向 Word `.docx` 与旧版二进制 `.doc` 文档的中文校对工具，检查错别字、语句不通顺、用词不当和标点问题。桌面版使用 Python 标准库 Tkinter，无新增依赖；检查结果可导出为 `.docx` 标注版和修订版 Word。

## Windows 普通用户

普通用户只需使用发布的 `文档校对.exe`，**双击即可打开独立窗口**，不需要安装 Python，也不会显示或弹出黑色控制台窗口。程序离线运行，规则检查与文档处理不需要联网；只有主动启用大模型时才会连接你配置的服务。

目标系统：**Windows 7 SP1 64 位**。Windows 7 上请使用为该目标构建的 exe。PyInstaller 官方支持范围为 Windows 8 及以上，Windows 7 属尽力兼容；此项目使用 Python 3.8.10 64 位和 PyInstaller 5.13.2 固定构建，并以 Win7 SP1 64 位为目标。建议在目标 Win7 机器上实际验证发布包。

窗口功能：打开 `.docx` / `.doc`、后台线程检查、按位置/类型/严重程度/原文/建议/理由浏览问题；可导出 `.docx` 标注版和修订版。窗口版不提供自定义词表加载或 HTML 报告导出。检查引擎可组合选择：规则引擎（离线，默认）、MacBERT 本地模型（可选，需安装 pycorrector）、大模型引擎（结合上下文，推荐）。大模型配置（接口地址、模型、密码样式 API Key）仅在勾选大模型时可用；启用云端服务会将文档文本发送给相应服务商。

## 构建 Windows exe

构建机需安装 **Python 3.8.10 64 位**及 Python Launcher（`py`）。在 Windows PowerShell 中从项目根目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File build-windows.ps1
```

脚本检查 `py -3.8` 及 64 位架构，创建 `.venv-win7` 虚拟环境，安装固定版本 `pyinstaller==5.13.2`，并使用 `--windowed --onefile` 从 `gui_main.pyw` 构建。产物为 `dist\文档校对.exe`。构建完成后，普通用户双击 exe，无黑色控制台窗口。

Python 3.8 是最后一个支持 Windows 7 的 Python 版本；Python 3.9+ 不支持 Windows 7。Windows exe 构建路径固定使用 Python 3.8.10 64 位。项目语法兼容性测试以 Python 3.8 语法解析器验证全部 `.py` / `.pyw` 文件。

## 开发者使用

`run.py` 命令行入口仅供开发者使用，不是普通用户的 Windows 启动方式。开发环境可用当前 Python 运行核心测试：

```bash
python3 tests/test_proofreader.py
python3 -m compileall -q .
python3 run.py check 通知.doc --annotate 通知-标注版.docx --report 报告.html
```

如需使用传统网页/命令行开发功能，可运行 `python3 run.py`（会启动本地 HTTP 服务并在浏览器打开页面）；这不属于 GUI / Windows exe 的执行路径。GUI 入口为根目录 `gui_main.pyw`，不会启动浏览器或 HTTP 服务。

## 检查引擎

窗口版提供三个可组合勾选的引擎：

| 引擎 | 特点 | 默认状态 |
|---|---|---|
| 规则引擎（离线，默认） | 常见错别字词表、的/地/得、在/再、搭配、冗余、否定误用、标点、日期、长句等规则 | 勾选 |
| MacBERT 本地模型（可选） | pycorrector 中文拼写纠错模型；未安装 pycorrector 时不可选并注明未安装 | 不勾选 |
| 大模型引擎（结合上下文，推荐） | OpenAI 兼容接口，可配置自有服务；勾选后接口地址、模型和 API Key 可用 | 不勾选 |

至少选择一个引擎后才能开始检查。大模型 API Key 只随请求透传，不保存、不记日志。涉密文档请勿启用云端服务。窗口版不包含自定义词表加载；词表及 HTML 报告功能仍可通过 CLI/网页版使用。

## 支持范围与边界

- 支持 `.docx` 正文与表格文字，以及旧版二进制 `.doc` 的纯文本读取。`.doc` 的标注版/修订版一律导出为 `.docx`。
- `.doc` 转换仅保留正文文本段落（表格单元格文字按段落拆分）；格式、图片、表格结构、页眉页脚等不会保留。加密 `.doc` 不支持，须先解密并另存。
- 页眉页脚、脚注尾注暂不检查。
- 含已有修订痕迹、超链接或非文本行内 OOXML 的段落可能跳过标注/重建；问题仍可显示在结果列表中，导出状态会报告跳过处数。
- 原文件不会被修改，输出均为新文件。
- 校对结果仅供参考，专名、引文、数字与口径请结合原文复核。

## 项目结构

```
gui_main.pyw                 无控制台窗口 GUI 入口
run.py                       开发者命令行/网页入口
build-windows.ps1            Win7 目标单文件 GUI exe 构建脚本
src/proofreader/gui.py       Tkinter 桌面界面
src/proofreader/docx_io.py   .docx 解析、标注与修订及格式转换入口
src/proofreader/doc_io.py    标准库 CFB/OLE2 与 MS-DOC 纯文本解析
src/proofreader/rules.py     离线规则引擎
src/proofreader/llm.py       可选大模型引擎
src/proofreader/checker.py   引擎组合与检查编排
src/proofreader/report.py    HTML 报告
src/proofreader/server.py    开发用本地网页服务
examples/                    样例文档（原有样例保留，新增 .doc 测试 fixture）
tests/test_proofreader.py    功能及 Python 3.8 语法兼容测试
```

## 测试

```bash
python3 tests/test_proofreader.py
python3 -m compileall -q .
```

GUI 冒烟测试可在有虚拟显示器的 Linux 环境运行（需要 Tk）：用 `xvfb-run` 启动窗口，加载 `examples/样例-待检查.doc`，检查后验证问题和导出结果。

## 1.2.0（2026-12-29）

新增旧版二进制 `.doc` 支持：标准库解析 OLE2/CFB 容器及 MS-DOC piece table，CLI、GUI 和本地网页上传均可检查；标注/修订输出为 `.docx`。转换只保留纯文本段落，不保留原格式、图片和表格结构；加密文档需先解密另存。没有新增第三方依赖。

## 1.1.1（2026-12-29）

窗口版移除自定义词表加载与 HTML 报告导出，改为可组合选择规则、MacBERT 和大模型三种引擎，并支持仅运行所选引擎。CLI/网页版词表与报告功能保留。

## 1.1.0（2026-12-29）

新增标准库 Tkinter 独立窗口版和无控制台 `.pyw` 入口，支持后台检查、问题表格、自定义词表、可选大模型/MacBERT 配置及三类报告导出。新增 Python 3.8 语法兼容校验。Windows 构建固定为 Python 3.8.10 64 位 + PyInstaller 5.13.2，生成 `--windowed --onefile` exe，面向 Windows 7 SP1 64 位。

## 1.0.4（2026-12-29）

修复重建段落时遇到超链接或非文本行内 OOXML 时安全跳过并报告；大模型重复 quote 必须提供段内 offset；日期规则拒绝 0000 年。新增回归测试。

## 许可证

MIT。借鉴的开源项目与许可证见 `docs/GITHUB_RESEARCH.md`；本项目代码与词表均为独立编写，未复制上述项目代码。
