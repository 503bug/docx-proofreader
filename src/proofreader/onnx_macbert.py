"""可选的独立 ONNX MacBERT4CSC 推理引擎（依赖按需加载）。"""
from __future__ import annotations

import difflib
import os
import re
import sys
from pathlib import Path

from .models import SEV_LOW, SEV_MEDIUM, TYPE_TYPO, Issue, Paragraph

MODEL_NAMES = ("macbert4csc-int8", "macbert4csc-v2-int8")


def _valid_model_dir(candidate: Path) -> bool:
    return (candidate / "model.onnx").is_file() and (candidate / "vocab.txt").is_file()


def model_dirs() -> dict[str, Path]:
    """定位双模型；每个模型可单独用环境变量覆盖。"""
    if getattr(sys, "frozen", False):
        app_dir = Path(sys.executable).resolve().parent
    else:
        app_dir = Path(__file__).resolve().parents[2]
    result = {}
    env_names = ("DOCX_PROOFREADER_MODEL_DIR", "DOCX_PROOFREADER_V2_MODEL_DIR")
    for name, env_name in zip(MODEL_NAMES, env_names):
        configured = os.environ.get(env_name)
        candidates = ([Path(configured).expanduser()] if configured else [])
        candidates.extend((app_dir / "models" / name, Path.cwd() / "models" / name))
        for candidate in candidates:
            if _valid_model_dir(candidate):
                result[name] = candidate
                break
    return result


def model_dir() -> Path | None:
    """兼容旧调用：返回首选基线目录，否则返回已发现的第二模型。"""
    found = model_dirs()
    return found.get(MODEL_NAMES[0]) or found.get(MODEL_NAMES[1])


def merge_model_issues(model_issues: dict[str, list[Issue]]) -> list[Issue]:
    """合并纯逻辑结果：同位置同改法为中置信，单模型候选为低置信。"""
    if len(model_issues) < 2:
        return next(iter(model_issues.values()), [])
    merged = {}
    for model_name, issues in model_issues.items():
        seen = set()
        for issue in issues:
            dedupe_key = (issue.paragraph_index, issue.start, issue.end,
                          issue.original, issue.suggestion)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            key = (issue.paragraph_index, issue.start, issue.end,
                   issue.original, issue.suggestion)
            merged.setdefault(key, []).append((model_name, issue))
    result = []
    for supporters in merged.values():
        issue = supporters[0][1]
        if len(supporters) == len(model_issues):
            issue.severity = SEV_MEDIUM
            issue.reason = "双模型一致：MacBERT 与 MacBERT v2 在同一位置给出相同改法，仍需人工复核。"
        else:
            issue.severity = SEV_LOW
            issue.reason = "仅单模型建议：MacBERT 双模型未达成一致，建议人工重点复核。"
        result.append(issue)
    return result


def _load_vocab(path: Path) -> tuple[list[str], dict[str, int]]:
    """按 LF 切词表；不能 strip/splitlines，U+2028 本身是合法词条。"""
    tokens = path.read_text(encoding="utf-8").split(chr(10))
    if tokens and tokens[-1] == "":
        tokens.pop()
    return tokens, {token: index for index, token in enumerate(tokens)}


def available() -> bool:
    if not model_dirs():
        return False
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def _tokenize(text: str, vocab: dict[str, int]) -> tuple[list[str], list[tuple[int, int]]]:
    """基础 WordPiece：中文逐字，ASCII/其他词按 BERT 贪心最大匹配。"""
    tokens, spans = [], []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if "\u4e00" <= ch <= "\u9fff" or ch in vocab:
            tokens.append(ch if ch in vocab else "[UNK]")
            spans.append((i, i + 1))
            i += 1
            continue
        j = i + 1
        while j < len(text) and not text[j].isspace() and not ("\u4e00" <= text[j] <= "\u9fff"):
            j += 1
        word = text[i:j].lower()
        pieces = []
        pos = 0
        while pos < len(word):
            end = len(word)
            piece = None
            while end > pos:
                candidate = word[pos:end]
                if pos:
                    candidate = "##" + candidate
                if candidate in vocab:
                    piece = candidate
                    break
                end -= 1
            if piece is None:
                pieces = ["[UNK]"]
                break
            pieces.append(piece)
            pos = end
        # Each WordPiece maps to the original span (non-Chinese text is preserved on equal predictions).
        for piece in pieces:
            tokens.append(piece)
            spans.append((i, j))
        i = j
    return tokens, spans


def _diff_issues(para: Paragraph, sentence_offset: int, original: str,
                 corrected: str, source: str = "MacBERT") -> list[Issue]:
    issues = []
    matcher = difflib.SequenceMatcher(None, original, corrected)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or i1 == i2:
            continue
        # CSC 的等长替换按字符拆开，保证跨模型共识精确到同一字位。
        if tag == "replace" and i2 - i1 == j2 - j1:
            changes = [(i, i + 1, j, j + 1) for i, j in zip(range(i1, i2), range(j1, j2))
                       if original[i] != corrected[j]]
        else:
            changes = [(i1, i2, j1, j2)]
        for start, end, new_start, new_end in changes:
            issues.append(Issue(
                paragraph_index=para.index, start=sentence_offset + start,
                end=sentence_offset + end, original=original[start:end],
                suggestion=corrected[new_start:new_end], type=TYPE_TYPO,
                severity=SEV_MEDIUM,
                reason="本地 {} 纠错模型结合上下文判断此处疑似错别字。".format(source),
                source="MacBERT", location=para.location))
    return issues


def _correct_sentence(session, vocab: dict[str, int], id_to_token: list[str], np,
                      sentence: str, output_name: str = "logits") -> str:
    tokens, spans = _tokenize(sentence, vocab)
    if not tokens:
        return sentence
    input_ids = [vocab.get("[CLS]", 101)] + [vocab.get(t, vocab.get("[UNK]", 100)) for t in tokens] + [vocab.get("[SEP]", 102)]
    ids = np.asarray([input_ids], dtype=np.int64)
    mask = np.ones_like(ids)
    types = np.zeros_like(ids)
    logits = session.run([output_name], {"input_ids": ids, "attention_mask": mask,
                                         "token_type_ids": types})[0][0]
    corrected = list(sentence)
    for idx, (start, end) in enumerate(spans, 1):
        # 纠错任务按 token 位置替换；多字母 WordPiece 仅在单 token 字符上安全解码。
        if end == start + 1 and ("\u4e00" <= sentence[start] <= "\u9fff"):
            token_id = int(logits[idx].argmax())
            replacement = id_to_token[token_id] if token_id < len(id_to_token) else "[UNK]"
            if len(replacement) == 1 and replacement not in "[]":
                corrected[start] = replacement
    return "".join(corrected)


def _check_one_model(paragraphs: list[Paragraph], directory: Path,
                     source: str) -> list[Issue]:
    import numpy as np
    import onnxruntime as ort

    id_to_token, vocab = _load_vocab(directory / "vocab.txt")
    session = ort.InferenceSession(str(directory / "model.onnx"),
                                   providers=["CPUExecutionProvider"])
    issues = []
    for para in paragraphs:
        if not para.text.strip():
            continue
        for match in re.finditer(r"[^。！？；\n]+[。！？；]?", para.text):
            sentence = match.group(0)
            if len(sentence.strip()) < 4:
                continue
            # BERT 位置上限 512 token，长句切 400 字窗口逐段推理，避免整引擎崩溃
            for offset in range(0, len(sentence), 400):
                chunk = sentence[offset:offset + 400]
                if len(chunk.strip()) < 4:
                    continue
                corrected = _correct_sentence(session, vocab, id_to_token, np, chunk)
                if corrected != chunk:
                    issues.extend(_diff_issues(
                        para, match.start() + offset, chunk, corrected, source))
    return issues


def check_with_onnx_macbert(paragraphs: list[Paragraph]) -> list[Issue]:
    """双模型均在时返回共识结果；仅一个模型时保留原单模型行为。"""
    directories = model_dirs()
    if not directories:
        return []
    model_results = {}
    labels = {MODEL_NAMES[0]: "MacBERT", MODEL_NAMES[1]: "MacBERT v2"}
    for name, directory in directories.items():
        model_results[name] = _check_one_model(paragraphs, directory, labels[name])
    if len(model_results) == 1:
        return next(iter(model_results.values()))
    return merge_model_issues(model_results)
