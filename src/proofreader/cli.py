"""命令行入口：

  python run.py                      启动网页界面（默认）
  python run.py check 文件.docx      命令行检查，输出问题清单
  python run.py check 文件.docx --annotate 标注版.docx --report 报告.html
大模型参数可用环境变量：PROOFREADER_LLM_URL / _KEY / _MODEL
"""
from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from pathlib import Path

from . import docx_io
from .checker import check_document
from .llm import LLMConfig
from .report import render_html_report
from .rules import parse_custom_dict
from .server import serve


def _llm_from_env(args) -> LLMConfig | None:
    url = args.llm_url or os.environ.get("PROOFREADER_LLM_URL", "")
    model = args.llm_model or os.environ.get("PROOFREADER_LLM_MODEL", "")
    key = args.llm_key or os.environ.get("PROOFREADER_LLM_KEY", "")
    if url and model:
        return LLMConfig(base_url=url, api_key=key, model=model)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="docx-proofreader",
                                     description="文档校对：错别字/病句/用词不当检查")
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="启动本地网页界面")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--no-browser", action="store_true")

    p_check = sub.add_parser("check", help="命令行检查一个 .docx 或旧版 .doc 文件")
    p_check.add_argument("file")
    p_check.add_argument("--annotate", metavar="输出.docx",
                         help="生成带高亮+批注的标注版")
    p_check.add_argument("--correct", metavar="输出.docx",
                         help="生成应用全部可改建议的修订版")
    p_check.add_argument("--report", metavar="报告.html", help="生成 HTML 报告")
    p_check.add_argument("--custom-dict", metavar="词表.txt",
                         help="自定义词表文件，每行「错误=正确」")
    p_check.add_argument("--macbert", action="store_true",
                         help="启用 pycorrector MacBERT 本地模型")
    p_check.add_argument("--llm-url", default="")
    p_check.add_argument("--llm-model", default="")
    p_check.add_argument("--llm-key", default="")

    args = parser.parse_args(argv)

    if args.command in (None, "serve"):
        host = getattr(args, "host", "127.0.0.1")
        port = getattr(args, "port", 8765)
        if not getattr(args, "no_browser", False):
            webbrowser.open(f"http://{host}:{port}")
        serve(host, port)
        return 0

    path = Path(args.file)
    if not path.exists():
        print(f"文件不存在：{path}", file=sys.stderr)
        return 2
    custom = {}
    if args.custom_dict:
        custom = parse_custom_dict(
            Path(args.custom_dict).read_text(encoding="utf-8"))
    data = docx_io.convert_to_docx(path.read_bytes())
    result = check_document(
        data, filename=path.name, custom_words=custom,
        llm_config=_llm_from_env(args), use_macbert=args.macbert)

    s = result.summary()
    print(f"{path.name}：{s['paragraphs']} 段 {s['chars']} 字，"
          f"发现问题 {s['issues']} 处（引擎：{'、'.join(result.engines)}）")
    for w in result.warnings:
        print(f"提示：{w}")
    for it in result.issues:
        sugg = f" → {it.suggestion}" if it.applicable else ""
        print(f"[{it.id}] {it.location} {it.type}·{it.severity} "
              f"「{it.original}」{sugg}  {it.reason}")
    if args.annotate:
        out, skipped = docx_io.annotate(data, result.issues)
        Path(args.annotate).write_bytes(out)
        print(f"标注版已保存：{args.annotate}"
              + (f"（{skipped} 处因含无法安全重建的内容而跳过）" if skipped else ""))
    if args.correct:
        applicable = [it for it in result.issues if it.type != "一致性"]
        out, applied, skipped = docx_io.apply_corrections(data, applicable)
        Path(args.correct).write_bytes(out)
        print(f"修订版已保存：{args.correct}（应用 {applied} 处"
              + (f"，跳过 {skipped} 处（含无法安全重建的内容）" if skipped else "")
              + ")")
    if args.report:
        Path(args.report).write_text(render_html_report(result),
                                     encoding="utf-8")
        print(f"报告已保存：{args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
