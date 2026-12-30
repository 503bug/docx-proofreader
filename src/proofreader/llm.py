"""大模型引擎：结合上下文检查错别字、病句、用词不当。

走 OpenAI 兼容的 /chat/completions 接口，因此可接：
- 各家云端大模型 API（用户自备 Key）；
- 本地 Ollama / LM Studio / vLLM 等（base_url 指向本机，文档不出本机）。

借鉴 TW-NLP/ChineseErrorCorrector（Apache-2.0）等开源纠错项目的
经验：大模型容易「过度修改」，所以提示词明确要求只报确有把握的
问题、不润色文风、原文片段必须逐字引用，并由程序校验引用确实
存在于原文，校验不过的条目直接丢弃。
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from .models import (SEV_HIGH, SEV_LOW, SEV_MEDIUM, TYPE_GRAMMAR, TYPE_LOGIC,
                     TYPE_PUNCT, TYPE_SUSPECT, TYPE_TYPO, TYPE_WORDING,
                     Issue, Paragraph)

_TYPES = {TYPE_TYPO, TYPE_WORDING, TYPE_GRAMMAR, TYPE_PUNCT,
          "格式规范", TYPE_LOGIC, TYPE_SUSPECT}
_SEVERITIES = {SEV_HIGH, SEV_MEDIUM, SEV_LOW}

SYSTEM_PROMPT = """你是一名严谨的中文校对编辑，负责检查公文、报告、论文等正式文稿。
请结合上下文逐段检查，只报告确有把握的问题，包括：
1. 错别字：音近、形近误写，成语误写；
2. 用词不当：搭配不当、词义误用（如「首当其冲」「差强人意」「不以为然」等成语误用）、褒贬失当、量词误用；
3. 语句不通顺：成分残缺、语序不当、句式杂糅、指代不明、关联词误用、否定误用；
4. 标点符号：误用、漏用、多用；
5. 逻辑衔接：前后矛盾、数字/日期/人名/专名在上下文中不一致、指代与上文对不上。

严格要求：
- 只报错误，不润色文风；可改可不改的不要报。宁缺毋滥。
- 不要改动专有名词、人名、地名、机构名、引文、数字本身，除非上下文证明写错。
- 每条问题必须给出原文中逐字存在的片段 quote（尽量短，定位到出错的词或短语），
  以及该 quote 在段落原文中的零起始字符偏移 offset；重复片段必须准确给出对应位置。
  同时给出修改后的片段 suggestion（与 quote 对应替换；仅提示、无明确改法时 suggestion 留空）。
- reason 用一句话说明为什么错、为什么这样改。
- type 只能取：错别字 / 用词不当 / 语句不通顺 / 标点符号 / 格式规范 / 逻辑衔接 / 疑似问题。
- severity 只能取：高 / 中 / 低。拿不准但值得提醒的用「疑似问题」+「低」。

只输出 JSON 数组，不要输出任何解释文字。格式：
[{"paragraph": 段落编号, "quote": "原文片段", "offset": 段内零起始字符偏移,
  "suggestion": "修改片段", "type": "错别字", "severity": "高", "reason": "说明"}]
没有问题时输出 []。"""


@dataclass
class LLMConfig:
    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = ""
    timeout: int = 180
    chunk_chars: int = 3500     # 每批送检的字符数（按段落切分）


class LLMError(RuntimeError):
    pass


def _chat(cfg: LLMConfig, messages: list[dict]) -> str:
    url = cfg.base_url.rstrip("/") + "/chat/completions"
    payload = json.dumps({
        "model": cfg.model,
        "messages": messages,
        "temperature": 0,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    req.add_header("Content-Type", "application/json")
    if cfg.api_key:
        req.add_header("Authorization", f"Bearer {cfg.api_key}")
    try:
        with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")[:300]
        raise LLMError(f"大模型接口返回错误 HTTP {e.code}：{body}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise LLMError(f"无法连接大模型接口（{url}）：{e}") from e
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        raise LLMError(f"大模型接口返回格式异常：{str(data)[:300]}") from e


def _parse_json_array(text: str) -> list:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end < start:
        raise LLMError("大模型未按要求返回 JSON 数组")
    try:
        result = json.loads(text[start:end + 1])
    except json.JSONDecodeError as e:
        raise LLMError(f"大模型返回的 JSON 无法解析：{e}") from e
    if not isinstance(result, list):
        raise LLMError("大模型返回的不是 JSON 数组")
    return result


def _chunks(paragraphs: list[Paragraph], limit: int) -> list[list[Paragraph]]:
    chunks, current, size = [], [], 0
    for para in paragraphs:
        if not para.text.strip():
            continue
        if current and size + len(para.text) > limit:
            chunks.append(current)
            current, size = [], 0
        current.append(para)
        size += len(para.text)
    if current:
        chunks.append(current)
    return chunks


def check_with_llm(paragraphs: list[Paragraph], cfg: LLMConfig,
                   progress=None) -> list[Issue]:
    """分批送检。progress(done_batches, total_batches) 可选回调。"""
    if not cfg.model:
        raise LLMError("未填写大模型名称")
    batches = _chunks(paragraphs, cfg.chunk_chars)
    by_index = {p.index: p for p in paragraphs}
    issues: list[Issue] = []

    # 文档开头几段作为全文背景，帮助判断专名/口径一致性
    head = "\n".join(p.text for p in paragraphs[:3] if p.text.strip())[:600]

    for batch_no, batch in enumerate(batches):
        listing = "\n".join(f"[{p.index}] {p.text}" for p in batch)
        user = (f"文档开头（供了解背景，不要重复报告其中的问题，"
                f"除非它也在本次待检段落中）：\n{head}\n\n"
                f"待检段落（方括号内为段落编号）：\n{listing}")
        content = _chat(cfg, [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ])
        for item in _parse_json_array(content):
            if not isinstance(item, dict):
                continue
            para = by_index.get(item.get("paragraph"))
            quote = str(item.get("quote", ""))
            if para is None or para.index not in {p.index for p in batch} or not quote.strip():
                continue
            occurrences = []
            pos = 0
            while True:
                pos = para.text.find(quote, pos)
                if pos < 0:
                    break
                occurrences.append(pos)
                pos += 1
            offset = item.get("offset")
            if isinstance(offset, int) and not isinstance(offset, bool):
                start = offset
                if start < 0 or para.text[start:start + len(quote)] != quote:
                    continue
            elif len(occurrences) == 1:
                start = occurrences[0]  # 兼容旧式输出，仅在引用唯一时
            else:
                continue  # 重复引用必须有准确 offset，禁止默认取第一次
            suggestion = str(item.get("suggestion", ""))
            if suggestion == quote:
                suggestion = ""
            type_ = item.get("type") if item.get("type") in _TYPES else TYPE_SUSPECT
            sev = item.get("severity") if item.get("severity") in _SEVERITIES \
                else SEV_MEDIUM
            issues.append(Issue(
                paragraph_index=para.index, start=start,
                end=start + len(quote), original=quote,
                suggestion=suggestion, type=type_, severity=sev,
                reason=str(item.get("reason", "")).strip(),
                source="大模型", location=para.location))
        if progress:
            progress(batch_no + 1, len(batches))
    return issues
