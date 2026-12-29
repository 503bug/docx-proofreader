"""校对问题的数据模型。"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

# 问题类型
TYPE_TYPO = "错别字"
TYPE_WORDING = "用词不当"
TYPE_GRAMMAR = "语句不通顺"
TYPE_PUNCT = "标点符号"
TYPE_FORMAT = "格式规范"
TYPE_LOGIC = "逻辑衔接"
TYPE_SUSPECT = "疑似问题"

# 严重程度
SEV_HIGH = "高"
SEV_MEDIUM = "中"
SEV_LOW = "低"


@dataclass
class Issue:
    """一处校对问题，定位到某个段落的字符区间 [start, end)。"""

    paragraph_index: int          # 段落在文档中的序号（正文+表格，按出现顺序）
    start: int                    # 段落内起始字符位置
    end: int                      # 段落内结束字符位置（不含）
    original: str                 # 原文片段
    suggestion: str               # 修改建议；为空表示仅提示、无自动替换文本
    type: str = TYPE_TYPO
    severity: str = SEV_MEDIUM
    reason: str = ""              # 为什么这样改（给用户看的说明）
    source: str = "规则"          # 规则 / 大模型 / MacBERT
    location: str = ""            # 人类可读位置，如「正文第3段」「表格第1行第2列」
    context: str = ""             # 所在句子（报告里展示）
    id: int = 0                   # 全局编号，汇总后赋值

    @property
    def applicable(self) -> bool:
        """是否可一键应用到修订版（有明确替换文本且与原文不同）。"""
        return bool(self.suggestion) and self.suggestion != self.original

    def to_dict(self) -> dict:
        d = asdict(self)
        d["applicable"] = self.applicable
        return d


@dataclass
class Paragraph:
    """文档中的一个段落。"""

    index: int
    text: str
    location: str                 # 正文第N段 / 表格…
    style: str = ""               # 段落样式名（标题等），取不到为空


@dataclass
class CheckResult:
    filename: str
    paragraphs: list[Paragraph] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    engines: list[str] = field(default_factory=list)   # 实际运行的引擎
    warnings: list[str] = field(default_factory=list)  # 引擎失败等提示

    @property
    def char_count(self) -> int:
        return sum(len(p.text) for p in self.paragraphs)

    def summary(self) -> dict:
        by_type: dict[str, int] = {}
        by_severity: dict[str, int] = {}
        for it in self.issues:
            by_type[it.type] = by_type.get(it.type, 0) + 1
            by_severity[it.severity] = by_severity.get(it.severity, 0) + 1
        return {
            "paragraphs": len(self.paragraphs),
            "chars": self.char_count,
            "issues": len(self.issues),
            "by_type": by_type,
            "by_severity": by_severity,
        }
