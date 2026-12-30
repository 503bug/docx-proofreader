# 文档校对 docx-proofreader

面向 Word `.docx` 与旧版二进制 `.doc` 的中文文档校对工具：查错别字、用词不当、语句不通顺、标点与一致性问题，逐条复核后导出标注版 / 修订版 Word。原文件不修改。

## 下载使用（Windows）

到 [Releases](https://github.com/503bug/docx-proofreader/releases) 下载最新版压缩包，解压后双击 `文档校对-MacBERT版.exe` 即可，无需安装 Python，不弹黑色控制台。目标系统 Windows 7 SP1 64 位及以上。

压缩包内含双 MacBERT INT8 离线模型（`models/` 目录，勿与 exe 分开）。规则引擎与 MacBERT 均离线运行，文档不出本机；只有主动启用大模型引擎时才会把文本发给你配置的服务。

## 功能

- 三个可组合引擎：
  - **规则引擎（离线，默认）**：常见错别字、的/地/得、在/再、搭配、冗余、标点、日期、长句，以及编号/日期格式/单位/术语一致性检查（只报告不自动改）。
  - **MacBERT 双模型共识（离线）**：两个 INT8 量化模型同时推理，同位置同改法标为中置信，单模型建议标为低置信。
  - **大模型引擎（可选）**：OpenAI 兼容接口，结合上下文查病句与逻辑问题；引用片段经程序逐字校验，定位不准的条目自动丢弃。API Key 只随请求透传，不保存。
- 逐条复核：接受 / 拒绝 / 编辑建议 / 撤销，全部接受/拒绝，A/R 快捷键。
- 导出标注版（高亮+Word 批注）与修订版（只应用已接受/已编辑项）。
- `.doc` 纯文本读取（纯标准库解析 OLE/CFB + piece table），导出为 `.docx`；加密 `.doc` 不支持。
- 含图片、超链接、已有修订等无法安全重建的段落自动跳过并报告跳过数，不破坏原文档结构。

## 边界

- 页眉页脚、脚注尾注暂不检查。
- `.doc` 只保留文本，不保留格式、图片与表格结构。
- 校对结果仅供参考，专名、引文、数字请人工复核；模型建议禁止无监督自动改写。

## 模型与许可

- 代码：MIT，见 [LICENSE](LICENSE)。
- 模型一：[shibing624/macbert4csc-base-chinese](https://huggingface.co/shibing624/macbert4csc-base-chinese)（Apache-2.0）
- 模型二：[Macropodus/macbert4csc_v2](https://huggingface.co/Macropodus/macbert4csc_v2)（Apache-2.0）

两模型均导出 ONNX 并动态量化 INT8（各约 114MB），推理仅依赖 ONNX Runtime / NumPy。模型不入源码仓库，随 Release 发布包分发。

## 开发者

```bash
python3 tests/test_proofreader.py        # 35 项测试
python3 run.py check 通知.docx --annotate 通知-标注版.docx
```

Windows 打包（Python 3.8.10 x64 + PyInstaller 5.13.2，Win7 目标）：

```powershell
powershell -ExecutionPolicy Bypass -File build-windows.ps1        # 基础版
powershell -ExecutionPolicy Bypass -File build-windows-model.ps1  # MacBERT 版
```

## 更新记录

- **1.6.1**（2026-12-30）：修复长句超 512 token 时 MacBERT 整引擎失效、标注版原文校验、双模型共识重复计数、检查中误操作、大模型引用定位五处问题。
- **1.6.0**（2026-12-30）：双 MacBERT 共识模式。
- **1.5.0**（2026-12-30）：量化 MacBERT INT8 独立模型包。
- **1.4.0**（2026-12-29）：数字/术语/编号一致性检查。
- **1.3.0**（2026-12-29）：逐条复核（接受/拒绝/编辑/撤销）。
- **1.2.0**（2026-12-29）：旧版 `.doc` 支持。
- **1.1.0**（2026-12-29）：Win7 独立窗口版。
