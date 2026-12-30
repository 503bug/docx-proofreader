"""检查编排：组合各引擎结果，去重、排序、补上下文。"""
from __future__ import annotations

import re

from . import consistency, docx_io, onnx_macbert, pycorrector_engine, rules
from .llm import LLMConfig, LLMError, check_with_llm
from .models import CheckResult, Issue, Paragraph

_SEV_ORDER = {"高": 0, "中": 1, "低": 2}


def _sentence_context(text: str, start: int, end: int) -> str:
    left = max(text.rfind(c, 0, start) for c in "。！？；\n") + 1
    rights = [text.find(c, end) for c in "。！？；\n"]
    rights = [r for r in rights if r >= 0]
    right = min(rights) + 1 if rights else len(text)
    sentence = text[left:right].strip()
    return sentence[:300]


def _dedupe(issues: list[Issue]) -> list[Issue]:
    """同一段落内区间重叠且建议相同的问题只保留一条（规则优先于模型，
    因为规则理由更确定；大模型优先于 MacBERT）。"""
    priority = {"规则": 0, "大模型": 1, "MacBERT": 2}
    ordered = sorted(issues, key=lambda it: (priority.get(it.source, 3),
                                             _SEV_ORDER.get(it.severity, 3)))
    kept: list[Issue] = []
    for it in ordered:
        duplicate = False
        for other in kept:
            if other.paragraph_index != it.paragraph_index:
                continue
            overlap = it.start < other.end and other.start < it.end
            if overlap and (it.suggestion == other.suggestion
                            or it.original == other.original):
                duplicate = True
                break
        if not duplicate:
            kept.append(it)
    return kept


def check_document(data: bytes, filename: str = "文档.docx",
                   custom_words: dict[str, str] | None = None,
                   llm_config: LLMConfig | None = None,
                   use_macbert: bool = False,
                   progress=None,
                   use_rules: bool = True) -> CheckResult:
    paragraphs = docx_io.read_paragraphs(data)
    result = CheckResult(filename=filename, paragraphs=paragraphs)

    issues: list[Issue] = []
    if use_rules:
        for para in paragraphs:
            issues.extend(rules.check_paragraph_rules(para, custom_words))
        issues.extend(consistency.check_consistency(paragraphs))
        result.engines.append("规则")

    if use_macbert:
        if onnx_macbert.available():
            try:
                issues.extend(onnx_macbert.check_with_onnx_macbert(paragraphs))
                result.engines.append("MacBERT")
            except Exception as e:  # 模型加载/推理失败不拖垮整体
                result.warnings.append(f"ONNX MacBERT 引擎未能运行：{e}")
        elif pycorrector_engine.available():
            try:
                issues.extend(pycorrector_engine.check_with_macbert(paragraphs))
                result.engines.append("MacBERT")
            except Exception as e:
                result.warnings.append(f"MacBERT 引擎未能运行：{e}")
        else:
            result.warnings.append(
                "未检测到 ONNX MacBERT 模型包或 pycorrector，MacBERT 引擎已跳过。")

    if llm_config is not None:
        try:
            issues.extend(check_with_llm(paragraphs, llm_config, progress))
            result.engines.append("大模型")
        except LLMError as e:
            result.warnings.append(f"大模型引擎未能完成：{e}。"
                                   "以下为已成功运行的其他引擎结果。")

    issues = _dedupe(issues)
    by_index = {p.index: p for p in paragraphs}
    for it in issues:
        para = by_index.get(it.paragraph_index)
        if para is not None:
            it.context = _sentence_context(para.text, it.start, it.end)
            if not it.location:
                it.location = para.location
    issues.sort(key=lambda it: (it.paragraph_index, it.start,
                                _SEV_ORDER.get(it.severity, 3)))
    for n, it in enumerate(issues, 1):
        it.id = n
    result.issues = issues
    return result


def check_text(text: str, **kwargs) -> CheckResult:
    """直接检查一段纯文本（每行一段），便于命令行快速测试。"""
    data = docx_io.make_docx([line for line in text.splitlines()])
    return check_document(data, filename="文本", **kwargs)
