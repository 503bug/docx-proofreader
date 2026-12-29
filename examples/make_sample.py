"""生成含典型错误的样例文档，并跑一遍检查输出标注版/修订版/报告。

用法：python examples/make_sample.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from proofreader import docx_io
from proofreader.checker import check_document
from proofreader.report import render_html_report

SAMPLE = [
    ("关于开展安全生产检查工作的通知", "Title"),
    "各部门、各单位：",
    "为认真贯彻落实上级部署，切实加强安全生产管理，现决定在全公司范围内"
    "开展一次安全生产大检查。各单位要高度重视，认真的组织自查自纠，"
    "对发现的问题要立行立改，确保不留死角。",
    "一、检查范围",
    "本次检查覆盖所有生产车间、仓库和办公区域。检查组将通过查阅台帐、"
    "现场查看、个别谈话等方式，全面了解各单位安全生产责任制落实情况。"
    "通过这次检查，使各单位进一步提高认识，增加安全生产水平。",
    "二、工作要求",
    "各单位负责人要亲自部暑、亲自过问，对检查中发现的隐患要建立台帐，"
    "明确整改时限。整改情况请于2026年2月30日前报送安全生产部，"
    "逾期未报的将在全公司范围内通报批评。各单位要再接再励，"
    "以高度的责任感抓好落实，防止安全事故不再发生。",
    "三、其他事项",
    "检查期间，各单位要安排专人陪同，并提前准备好相关资料。联系人：张三，"
    "电话：13800000000。其它未尽事宜，请与安全生产部联系，"
    "他们会认真的给予解答。大约有20人左右参加本次检查，"
    "涉及到三个车间和两个仓库。",
    "项目|负责人|完成时限",
    "隐患排查|李四|2026年3月1日",
    "台帐整理|王五|2026年3月5日",
    "特此通知。",
    "安全生产部",
    "2026年12月28日",
]


def main() -> None:
    out_dir = Path(__file__).parent
    data = docx_io.make_docx(SAMPLE)
    (out_dir / "样例-待检查.docx").write_bytes(data)

    result = check_document(data, filename="样例-待检查.docx")
    s = result.summary()
    print(f"样例：{s['paragraphs']} 段 {s['chars']} 字，发现问题 {s['issues']} 处")
    for it in result.issues:
        sugg = f" → {it.suggestion}" if it.applicable else ""
        print(f"[{it.id}] {it.location} {it.type}·{it.severity} "
              f"「{it.original}」{sugg}")

    annotated, skipped = docx_io.annotate(data, result.issues)
    (out_dir / "样例-标注版.docx").write_bytes(annotated)
    corrected, applied, _skipped = docx_io.apply_corrections(data, result.issues)
    (out_dir / "样例-修订版.docx").write_bytes(corrected)
    (out_dir / "样例-校对报告.html").write_text(
        render_html_report(result), encoding="utf-8")
    print(f"标注版（跳过 {skipped} 处）、修订版（应用 {applied} 处）、"
          "报告已生成到 examples/ 目录")


if __name__ == "__main__":
    main()
