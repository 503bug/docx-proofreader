"""跨段落数字、编号与术语一致性检查（只提示，不提供自动替换）。"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from .models import Issue, Paragraph

TYPE_CONSISTENCY = "一致性"
# 扩展白名单：常见近形专名/术语不得作为疑似变体提示。
TERM_VARIANT_WHITELIST = {
    frozenset(("数据安全", "数据安 全")),
}

_CN_NUM = "零〇一二三四五六七八九十百千万两"
_NUM_TOKEN = r"(?:\d+|[" + _CN_NUM + r"]+)"
_NUMBERING = [
    ("章", re.compile(r"第(" + _NUM_TOKEN + r")章")),
    ("节", re.compile(r"第(" + _NUM_TOKEN + r")节")),
    ("条", re.compile(r"第(" + _NUM_TOKEN + r")条")),
    ("图", re.compile(r"图(" + _NUM_TOKEN + r")(?!\d)")),
    ("表", re.compile(r"表(" + _NUM_TOKEN + r")(?!\d)")),
]
_DATE_PATTERNS = [
    ("年-月-日", re.compile(r"(?<!\d)(\d{4})年(\d{1,2})月(\d{1,2})日(?!\d)")),
    ("年-月-日连字符", re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")),
    ("年-月-日斜杠", re.compile(r"(?<!\d)(\d{4})/(\d{1,2})/(\d{1,2})(?!\d)")),
    ("年-月-日点号", re.compile(r"(?<!\d)(\d{4})\.(\d{1,2})\.(\d{1,2})(?!\d)")),
]


def _chinese_number(value):
    if value.isdigit():
        return int(value)
    digit = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3,
             "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if all(ch in digit for ch in value):
        return int("".join(str(digit[ch]) for ch in value))
    small = {"十": 10, "百": 100, "千": 1000}
    total, section, number = 0, 0, 0
    for ch in value:
        if ch in digit:
            number = digit[ch]
        elif ch in small:
            unit = small[ch]
            section += (number or 1) * unit
            number = 0
        elif ch == "万":
            section += number
            total += (section or 1) * 10000
            section, number = 0, 0
        else:
            return None
    return total + section + number


def _location(paragraphs, para_index):
    for para in paragraphs:
        if para.index == para_index:
            return para.location
    return "段落{}".format(para_index + 1)


def _issue(para, start, end, reason, severity="低"):
    return Issue(paragraph_index=para.index, start=start, end=end,
                 original=para.text[start:end], suggestion="",
                 type=TYPE_CONSISTENCY, severity=severity, reason=reason,
                 source="规则", location=para.location)


def _numbering(paragraphs):
    found = defaultdict(list)
    for para in paragraphs:
        for kind, pattern in _NUMBERING:
            for match in pattern.finditer(para.text):
                value = _chinese_number(match.group(1))
                if value is not None:
                    found[kind].append((value, para, match.start(1), match.end(1),
                                        match.group(1)))
    issues = []
    for kind, entries in found.items():
        seen = {}
        previous = None
        for value, para, start, end, spelling in entries:
            anomaly = ""
            if value in seen:
                anomaly = "重复编号 {}（首次见于{}）".format(
                    spelling, _location(paragraphs, seen[value]))
            elif previous is not None and value < previous[0]:
                anomaly = "编号逆序：前一编号为{}，此处为{}".format(previous[1], spelling)
            elif previous is not None and value > previous[0] + 1:
                anomaly = "编号跳号：{}之后缺少{}".format(previous[1], previous[0] + 1)
            if anomaly:
                locations = "；".join("{}（{}）".format(
                    item[1].location, item[4]) for item in entries)
                issues.append(_issue(
                    para, start, end,
                    "{}编号序列发现{}；本类编号出现位置：{}".format(
                        kind, anomaly, locations), "中"))
            seen.setdefault(value, para.index)
            previous = (value, spelling)
    return issues


def _dates(paragraphs):
    found = []
    for para in paragraphs:
        occupied = []
        for label, pattern in _DATE_PATTERNS:
            for match in pattern.finditer(para.text):
                span = (match.start(), match.end())
                if any(span[0] < end and start < span[1] for start, end in occupied):
                    continue
                try:
                    date(*(int(part) for part in match.groups()))
                except ValueError:
                    continue
                found.append((label, para, match.start(), match.end(), match.group(0)))
                occupied.append(span)
    counts = Counter(item[0] for item in found)
    if len(counts) < 2:
        return []
    common = max(counts.values())
    minority = [item for item in found if counts[item[0]] < common]
    if not minority:  # 多种格式次数完全相同：首个非首见格式作为定位点
        minority = [item for item in found[1:2]]
    examples = defaultdict(list)
    for label, para, _start, _end, sample in found:
        examples[label].append("{}（{}）".format(para.location, sample))
    summary = "；".join("{}：{}次，示例{}".format(
        label, counts[label], "、".join(examples[label][:3]))
        for label in sorted(counts))
    return [_issue(para, start, end,
                   "文档日期格式混用（{}）；各格式次数与示例位置：{}".format(
                       label, summary))
            for label, para, start, end, _sample in minority[:1]]


# 仅比较明确的常见单位 token；百分比另按数值配对，并排除规则引擎可检出的重复写法。
_UNIT_PATTERNS = [
    ("距离", "公里", re.compile(r"(?<![A-Za-z])(?:公里|千米|km)(?![A-Za-z])", re.I)),
    ("面积", "平方米", re.compile(r"平方米|㎡|m²|m2", re.I)),
    ("质量", "千克", re.compile(r"千克|公斤|kg(?![A-Za-z])", re.I)),
    ("百分比", "%", re.compile(r"%|％")),
    ("百分比", "百分之", re.compile(r"百分之[0-9零〇一二三四五六七八九十百千万两]+")),
    ("金额", "元", re.compile(r"万元|元")),
]
_NUMBER_BEFORE = re.compile(r"(?:\d[\d,]*(?:\.\d+)?|[零〇一二三四五六七八九十百千万两]+)$")


def _units(paragraphs):
    groups = defaultdict(list)
    for para in paragraphs:
        for dimension, _style, pattern in _UNIT_PATTERNS:
            for match in pattern.finditer(para.text):
                raw = match.group(0)
                # 将大小写、全角百分号等纯排版差异归一，保留中英文单位差异。
                style = raw.lower()
                if dimension == "百分比" and style.startswith("百分之"):
                    style = "百分之"
                if style == "％":
                    style = "%"
                if dimension == "百分比" and style == "%" and re.search(
                        r"百分之[0-9零〇一二三四五六七八九十百千万两]+$",
                        para.text[max(0, match.start() - 18):match.start()]):
                    # 同处重复标注由规则引擎报告，不在一致性中重复提示。
                    continue
                prefix = para.text[max(0, match.start() - 40):match.start()]
                number_match = _NUMBER_BEFORE.search(prefix)
                if (dimension in ("距离", "面积", "质量", "百分比", "金额")
                        and not number_match
                        and not (dimension == "百分比" and style == "百分之")):
                    continue
                if dimension == "百分比":
                    if style == "百分之":
                        percent_value = _chinese_number(raw[3:])
                    else:
                        percent_value = _chinese_number(number_match.group(0))
                    if percent_value is None:
                        continue
                    # 只有数值相同的百分比写法才构成可确认的格式对照。
                    group_key = (dimension, percent_value)
                else:
                    group_key = dimension
                groups[group_key].append((style, para, match.start(), match.end(), raw))
    issues = []
    for dimension, entries in groups.items():
        styles = Counter(item[0] for item in entries)
        if len(styles) < 2:
            continue
        majority = max(styles.values())
        minority = [item for item in entries if styles[item[0]] < majority]
        if not minority:
            # 频次打平时只定位一个样例，避免把两种都说成“少数写法”。
            minority = [entries[-1]]
        summary = "、".join("{}（{}次）".format(style, count)
                            for style, count in sorted(styles.items()))
        examples = "；".join("{}（{}）".format(item[1].location, item[4])
                             for item in entries)
        label = dimension[0] if isinstance(dimension, tuple) else dimension
        for _style, para, start, end, _sample in minority:
            issues.append(_issue(para, start, end,
                                 "单位写法混用（{}）：{}；出现位置：{}".format(
                                     label, summary, examples)))
    return issues


def _term_counts(paragraphs):
    occurrences = defaultdict(list)
    quoted = re.compile(r"[“‘\"'《〈「『]([\u4e00-\u9fffA-Za-z0-9·]{4,16})[”’\"'》〉」』]")
    candidates = set()
    for para in paragraphs:
        for match in quoted.finditer(para.text):
            candidates.add(match.group(1))
    # 对由引号确认的术语候选统计文档全文出现次数，每处只计一次。
    for term in candidates:
        for para in paragraphs:
            for found in re.finditer(re.escape(term), para.text):
                occurrences[term].append((para, found.start(), found.end()))
    return occurrences


def _edit_distance_one(left, right):
    if abs(len(left) - len(right)) > 1 or left == right:
        return False
    i = j = differences = 0
    while i < len(left) and j < len(right):
        if left[i] == right[j]:
            i += 1
            j += 1
        else:
            differences += 1
            if differences > 1:
                return False
            if len(left) >= len(right):
                i += 1
            if len(right) >= len(left):
                j += 1
    return differences + (i < len(left) or j < len(right)) == 1


def _terms(paragraphs):
    counts = _term_counts(paragraphs)
    issues, reported = [], set()
    terms = list(counts)
    for high in terms:
        if len(counts[high]) < 2:
            continue
        for low in terms:
            pair = frozenset((high, low))
            if high == low or pair in reported or len(counts[low]) != 1:
                continue
            if len(low) < 4 or not _edit_distance_one(high, low):
                continue
            if pair in TERM_VARIANT_WHITELIST:
                continue
            # 编辑距离一的较短常用词误报风险较高，要求长度至少四且变体有引用证据。
            para, start, end = counts[low][0]
            issues.append(_issue(
                para, start, end,
                "疑似术语/专名变体：高频写法「{}」出现{}次，低频写法「{}」仅出现1次；"
                "请人工核对是否为同一术语。".format(high, len(counts[high]), low), "低"))
            reported.add(pair)
    return issues


def _number_formats(paragraphs):
    entries = []
    patterns = (
        re.compile(r"(?<![\d,])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)"),
        re.compile(r"(?<![\d,])\d{4,}(?:\.\d+)?(?!\d)"),
    )
    for para in paragraphs:
        for pattern in patterns:
            for match in pattern.finditer(para.text):
                raw = match.group(0)
                # 年份和不足千的数值不参与；仅比较可明确识别的大数写法。
                if "," not in raw and re.fullmatch(r"(?:19|20)\d{2}", raw):
                    continue
                try:
                    value = Decimal(raw.replace(",", ""))
                except InvalidOperation:
                    continue
                if value < 1000:
                    continue
                entries.append(("有千分位" if "," in raw else "无千分位",
                                para, match.start(), match.end(), raw))
    by_value = defaultdict(list)
    for item in entries:
        raw = item[4]
        by_value[Decimal(raw.replace(",", ""))].append(item)
    # 只有同一数值确实出现有/无千分位两种写法时才提示，避免把不同数字
    # 本身的位数差异误判为格式混用。
    contrasts = [items for items in by_value.values()
                 if len({item[0] for item in items}) > 1]
    if not contrasts:
        return []
    relevant = [item for items in contrasts for item in items]
    styles = Counter(item[0] for item in relevant)
    majority = max(styles.values())
    minority = [item for item in relevant if styles[item[0]] < majority]
    if not minority:
        minority = [items[-1] for items in contrasts]
    info = "、".join("{}{}次".format(style, count)
                    for style, count in sorted(styles.items()))
    context = "；".join("{}（{}）".format(item[1].location, item[4])
                        for item in relevant)
    return [_issue(para, start, end,
                   "数字格式混用（千分位格式）：{}；出现位置：{}".format(info, context))
            for _style, para, start, end, _raw in minority]


def check_consistency(paragraphs):
    """跨文档一致性检查；所有提示 suggestion 为空，绝不直接改写事实。"""
    paragraphs = list(paragraphs)
    return (_numbering(paragraphs) + _dates(paragraphs) + _units(paragraphs)
            + _terms(paragraphs) + _number_formats(paragraphs))
