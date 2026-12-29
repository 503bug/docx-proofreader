"""生成 HTML 检查报告（可单独保存、打印）。"""
from __future__ import annotations

import html
from datetime import datetime

from .models import CheckResult

_SEV_COLOR = {"高": "#c0392b", "中": "#d4850a", "低": "#7f8c8d"}


def render_html_report(result: CheckResult) -> str:
    s = result.summary()
    by_type = "、".join(f"{k} {v} 处" for k, v in s["by_type"].items()) or "无"
    rows = []
    for it in result.issues:
        suggestion = (f"改为「{html.escape(it.suggestion)}」"
                      if it.applicable else
                      (html.escape(it.suggestion) if it.suggestion else "—"))
        rows.append(
            "<tr>"
            f"<td>{it.id}</td>"
            f"<td>{html.escape(it.location)}</td>"
            f"<td>{html.escape(it.type)}</td>"
            f"<td style=\"color:{_SEV_COLOR.get(it.severity, '#333')};"
            f"font-weight:bold\">{it.severity}</td>"
            f"<td class=\"orig\">{html.escape(it.original)}</td>"
            f"<td class=\"sugg\">{suggestion}</td>"
            f"<td>{html.escape(it.reason)}</td>"
            f"<td class=\"ctx\">{html.escape(it.context)}</td>"
            f"<td>{html.escape(it.source)}</td>"
            "</tr>")
    warnings = "".join(f"<p class=\"warn\">{html.escape(w)}</p>"
                       for w in result.warnings)
    empty = "<p>未发现问题。</p>" if not result.issues else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>校对报告 - {html.escape(result.filename)}</title>
<style>
body{{font-family:"Microsoft YaHei","PingFang SC",sans-serif;margin:32px;color:#222}}
h1{{font-size:20px}} .meta{{color:#555;line-height:1.7}}
table{{border-collapse:collapse;width:100%;font-size:13px;margin-top:16px}}
th,td{{border:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:#f5f6f8}} .orig{{background:#fff3cd}} .sugg{{background:#e6f4ea}}
.ctx{{color:#555;max-width:320px}} .warn{{color:#c0392b}}
@media print{{body{{margin:12px}}}}
</style></head><body>
<h1>文档校对报告</h1>
<p class="meta">文件：{html.escape(result.filename)}<br>
检查时间：{datetime.now().strftime("%Y-%m-%d %H:%M")}<br>
段落 {s["paragraphs"]} 个，共 {s["chars"]} 字；发现问题 {s["issues"]} 处（{by_type}）<br>
检查引擎：{"、".join(result.engines)}</p>
{warnings}{empty}
<table><thead><tr><th>#</th><th>位置</th><th>类型</th><th>程度</th>
<th>原文</th><th>修改建议</th><th>理由</th><th>所在句子</th><th>来源</th>
</tr></thead><tbody>{''.join(rows)}</tbody></table>
<p class="meta">说明：标注版 Word 中问题处已高亮并附批注；修订版仅应用勾选的建议。
校对结果仅供参考，专名、引文与口径请以原文为准复核。</p>
</body></html>"""
