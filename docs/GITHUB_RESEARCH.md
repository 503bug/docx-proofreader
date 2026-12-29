# 同类开源项目调研（2026-12-28）

制作本项目时调研的 GitHub 同类项目，以及借鉴了什么、没采用什么。

| 项目 | 许可证 | 定位 | 借鉴 / 结论 |
|---|---|---|---|
| [shibing624/pycorrector](https://github.com/shibing624/pycorrector)（约 6.6k stars） | Apache-2.0 | 中文文本纠错工具箱：Kenlm、MacBERT、T5、Qwen 等多种模型 | 借鉴「词表/规则 + 模型」分工思路；其 MacBERT4CSC 作为**可选本地引擎**接入（`pycorrector_engine.py`），不捆绑模型，用户按需 `pip install pycorrector` |
| [TW-NLP/ChineseErrorCorrector](https://github.com/TW-NLP/ChineseErrorCorrector)（约 662 stars） | Apache-2.0 | 中文拼写+语法纠错，4B 级大模型，NaCGEC 等基准领先 | 效果最好但模型数 GB、需 GPU，不适合普通办公电脑直接打包；借鉴其经验——大模型纠错易「过度修改」，故本项目提示词强调宁缺毋滥，并做原文引用校验。用户有 GPU 时可把该模型用 Ollama/vLLM 部署后通过大模型引擎的自定义接口接入 |
| [languagetool-org/languagetool](https://github.com/languagetool-org/languagetool)（约 15.4k stars） | LGPL-2.1 | 多语言语法/拼写检查，规则驱动 | 借鉴规则引擎的组织方式（模式+理由+建议）；中文规则覆盖有限且为 Java 生态，未直接集成 |
| [python-openxml/python-docx](https://github.com/python-openxml/python-docx)（约 5.8k stars） | MIT | .docx 读写库 | 借鉴 OOXML 部件处理思路；为实现零依赖，本项目用标准库独立实现解析、批注与高亮，未引入该库 |
| [pablospe/docx-editor](https://github.com/pablospe/docx-editor) | MIT | .docx 修订痕迹与批注编辑库 | 借鉴批注部件（comments.xml + 内容类型登记 + 关系登记 + 正文锚点）的完整性要求；代码独立实现 |

## 本项目的取舍

- **标注方式**：高亮 + Word 批注（写明建议与理由），而不是直接改字或
  修订痕迹——校对场景需要人工逐条确认，批注最符合审校习惯；
  同时提供「修订版」一键应用勾选建议。
- **引擎组合**：规则引擎保底（离线、零成本、结果确定），大模型引擎
  负责语境理解（病句、用词、成语误用、前后一致），MacBERT 可选
  补强错别字召回。三者结果去重合并，规则优先。
- **隐私**：默认全离线；只有用户主动启用云端大模型时文本才外发，
  并在界面明示；本机 Ollama 可实现大模型能力与离线兼得。
