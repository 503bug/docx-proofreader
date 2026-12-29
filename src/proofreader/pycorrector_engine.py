"""可选的本地模型引擎：pycorrector 的 MacBERT 中文拼写纠错。

pycorrector（https://github.com/shibing624/pycorrector，Apache-2.0）
的 MacBERT4CSC 模型对音近/形近错别字效果较好，可完全离线运行。
本项目不捆绑该模型（体积数百 MB），需要时用户自行安装：

    pip install pycorrector

首次运行会下载模型到 ~/.pycorrector，之后离线可用。
未安装时本引擎自动跳过，不影响规则/大模型引擎。
"""
from __future__ import annotations

import difflib
import re

from .models import SEV_MEDIUM, TYPE_TYPO, Issue, Paragraph

_corrector = None


def available() -> bool:
    try:
        import pycorrector  # noqa: F401
        return True
    except Exception:
        return False


def _load():
    global _corrector
    if _corrector is None:
        from pycorrector.macbert.macbert_corrector import MacBertCorrector
        _corrector = MacBertCorrector()
    return _corrector


def check_with_macbert(paragraphs: list[Paragraph]) -> list[Issue]:
    corrector = _load()
    issues: list[Issue] = []
    for para in paragraphs:
        if not para.text.strip():
            continue
        # 按句切分送检，MacBERT 适合单句长度
        for m in re.finditer(r"[^。！？；\n]+[。！？；]?", para.text):
            sentence = m.group(0)
            if len(sentence.strip()) < 4:
                continue
            result = corrector.correct(sentence)
            corrected = result[0] if isinstance(result, (list, tuple)) else result
            if not corrected or corrected == sentence:
                continue
            # 用字符级 diff 把整句纠正拆成逐处问题
            matcher = difflib.SequenceMatcher(None, sentence, corrected)
            for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                if tag == "equal" or i1 == i2:
                    continue
                issues.append(Issue(
                    paragraph_index=para.index,
                    start=m.start() + i1, end=m.start() + i2,
                    original=sentence[i1:i2], suggestion=corrected[j1:j2],
                    type=TYPE_TYPO, severity=SEV_MEDIUM,
                    reason="本地 MacBERT 纠错模型结合上下文判断此处疑似错别字。",
                    source="MacBERT", location=para.location))
    return issues
