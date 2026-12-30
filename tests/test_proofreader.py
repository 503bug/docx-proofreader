"""核心功能测试：python -m pytest tests/ 或 python tests/test_proofreader.py"""
from __future__ import annotations

import ast
import io
import json
import os
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from proofreader import doc_io, docx_io
from proofreader.checker import check_document, check_text
from proofreader.llm import LLMConfig, _parse_json_array, check_with_llm
from proofreader.onnx_macbert import _load_vocab, merge_model_issues
from proofreader.models import Issue, Paragraph
from proofreader.review import (ACCEPTED, EDITED, PENDING, REJECTED,
                                ReviewState)
from proofreader.rules import parse_custom_dict

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _texts(data: bytes) -> list[str]:
    return [p.text for p in docx_io.read_paragraphs(data)]


def _inject_inline_element(data: bytes, tag: str) -> bytes:
    """在首个 run 中加入行内 OOXML 元素，模拟富内容段落。"""
    source = zipfile.ZipFile(io.BytesIO(data))
    parts = {name: source.read(name) for name in source.namelist()}
    order = source.namelist()
    root = ET.fromstring(parts["word/document.xml"])
    run = root.find(f".//{W}r")
    if tag == "hyperlink":
        paragraph = root.find(f".//{W}p")
        index = list(paragraph).index(run)
        hyperlink = ET.Element(f"{W}hyperlink")
        paragraph.remove(run)
        hyperlink.append(run)
        paragraph.insert(index, hyperlink)
    else:
        ET.SubElement(run, f"{W}{tag}")
    parts["word/document.xml"] = ET.tostring(root, encoding="utf-8",
                                             xml_declaration=True)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for name in order:
            target.writestr(name, parts[name])
    return output.getvalue()


def test_review_state_transitions_and_batch_operations():
    issues = [Issue(0, 0, 1, "甲", "乙"), Issue(0, 1, 2, "丙", "丁")]
    review = ReviewState(issues)
    assert [review.status(i) for i in range(2)] == [PENDING, PENDING]
    review.accept(0)
    review.reject(1)
    assert [review.status(i) for i in range(2)] == [ACCEPTED, REJECTED]
    review.accept_all()
    assert review.counts() == {PENDING: 0, ACCEPTED: 2, REJECTED: 0, EDITED: 0}
    review.reject_all()
    assert review.counts()[REJECTED] == 2
    assert review.undo() and review.counts()[ACCEPTED] == 2


def test_review_edit_undo_restores_suggestion_and_status():
    issue = Issue(0, 0, 1, "甲", "乙")
    review = ReviewState([issue])
    review.edit(0, "改好")
    assert issue.suggestion == "改好" and review.status(0) == EDITED
    review.reject(0)
    assert review.undo() and review.status(0) == EDITED
    assert review.undo() and review.status(0) == PENDING
    assert issue.suggestion == "乙"
    review.edit(0, "")
    assert review.status(0) == REJECTED and issue.suggestion == ""
    assert review.undo() and review.status(0) == PENDING and issue.suggestion == "乙"


def test_review_export_filters_and_no_suggestion_acceptance():
    issues = [Issue(0, 0, 1, "甲", "乙"), Issue(0, 1, 2, "丙", "丁"),
              Issue(0, 2, 3, "戊", "己"), Issue(0, 3, 4, "庚", "")]
    review = ReviewState(issues)
    review.accept(0)
    review.reject(1)
    review.edit(2, "新建议")
    review.accept(3)  # 无替换建议仍可知悉接受，但不进入修订版
    assert review.corrected_issues() == [issues[0], issues[2]]
    assert review.annotated_issues() == [issues[0], issues[2], issues[3]]


def test_gui_review_smoke_under_xvfb():
    if not os.environ.get("DISPLAY") and sys.platform != "win32":
        return
    import tkinter as tk
    from proofreader import gui

    root = tk.Tk()
    app = gui.ProofreaderApp(root)
    try:
        sample = Path(__file__).parent.parent / "examples" / "样例-待检查.docx"
        app.load_document(sample)
        result = check_document(app.data, filename=sample.name)
        assert len(result.issues) >= 3
        app.result = result
        app._show_result(result)
        app.table.selection_set("0")
        app.accept_selected()
        app.table.selection_set("1")
        app.reject_selected()
        app.table.selection_set("2")
        with patch("proofreader.gui.simpledialog.askstring", return_value="人工修改建议"):
            app.edit_selected()
        assert app.review.status(0) == ACCEPTED
        assert app.review.status(1) == REJECTED
        assert app.review.status(2) == EDITED
        assert app.table.set("0", "status") == ACCEPTED
        assert app.table.set("1", "status") == REJECTED
        assert app.table.set("2", "status") == EDITED
        counts = app.review.counts()
        assert counts[ACCEPTED] == 1 and counts[REJECTED] == 1 and counts[EDITED] == 1
        assert "待处理 {} / 已接受 1 / 已拒绝 1 / 已编辑 1".format(
            counts[PENDING]) in app.status.get()
    finally:
        root.destroy()


def test_macbert_consensus_is_character_position_and_replacement_based():
    from proofreader.models import SEV_LOW, SEV_MEDIUM

    left = Issue(0, 4, 5, "以", "已", reason="left", source="MacBERT")
    same = Issue(0, 4, 5, "以", "已", reason="right", source="MacBERT")
    single = Issue(0, 8, 9, "他", "她", source="MacBERT")
    merged = merge_model_issues({"base": [left, single], "v2": [same]})
    assert len(merged) == 2
    agreed = next(it for it in merged if it.start == 4)
    lone = next(it for it in merged if it.start == 8)
    assert agreed.severity == SEV_MEDIUM and "双模型一致" in agreed.reason
    assert lone.severity == SEV_LOW and "仅单模型建议" in lone.reason

    # Similar edits at a different offset or with another correction are not consensus.
    conflicting = Issue(0, 4, 5, "以", "一", source="MacBERT")
    distinct = merge_model_issues({"base": [left], "v2": [conflicting]})
    assert len(distinct) == 2 and all(it.severity == SEV_LOW for it in distinct)


def test_macbert_single_model_merge_preserves_behavior():
    issue = Issue(0, 0, 1, "错", "正")
    assert merge_model_issues({"only": [issue]}) == [issue]
    assert merge_model_issues({}) == []


def test_macbert_vocab_preserves_unicode_line_separator_token_ids():
    import tempfile

    # U+2028 被 str.splitlines() 视为换行，实际却是一个完整 vocab token。
    with tempfile.TemporaryDirectory() as temp_dir:
        path = Path(temp_dir) / "vocab.txt"
        path.write_text("[PAD]\n\u2028\n[UNK]\n", encoding="utf-8")
        id_to_token, vocab = _load_vocab(path)
    assert id_to_token == ["[PAD]", "\u2028", "[UNK]"]
    assert vocab == {"[PAD]": 0, "\u2028": 1, "[UNK]": 2}


def test_rules_find_typo_and_grammar():
    result = check_text("他认真的学习，成绩提高的很快。\n"
                        "各单位要再接再励，防止事故不再发生。")
    originals = {it.original for it in result.issues}
    assert "认真的学习" in originals
    assert "提高的很快" in originals
    assert "再接再励" in originals
    assert any("不再" in o for o in originals)


def test_use_rules_false_skips_rule_engine_and_default_runs_it():
    text = "他认真的学习，成绩提高的很快。"
    default_result = check_text(text)
    assert default_result.issues
    assert "规则" in default_result.engines

    rules_disabled = check_text(text, use_rules=False)
    assert rules_disabled.issues == []
    assert "规则" not in rules_disabled.engines


def test_consistency_checks_five_categories_and_locations():
    data = docx_io.make_docx([
        "第1章 总则",
        "第3章 事项",
        "第2章 附则",
        "第2章 重复章节",
        "本项目于2026年12月29日启动，次日2026-12-30复核。",
        "路程为5公里，另一段为3km。",
        "“数据平台”已上线；“数据平台”持续运行；“数据平合”需要核实。",
        "人数为1,000人，另一个统计为1000人。",
    ])
    result = check_document(data)
    issues = [issue for issue in result.issues if issue.type == "一致性"]
    reasons = [issue.reason for issue in issues]
    assert any("编号跳号" in reason for reason in reasons), reasons
    assert any("编号逆序" in reason for reason in reasons), reasons
    assert any("重复编号" in reason for reason in reasons), reasons
    assert any("日期格式混用" in reason for reason in reasons), reasons
    assert any("单位写法混用" in reason for reason in reasons), reasons
    assert any("高频写法「数据平台」" in reason for reason in reasons), reasons
    assert any("数字格式混用" in reason for reason in reasons), reasons
    for issue in issues:
        para = result.paragraphs[issue.paragraph_index]
        assert issue.location == para.location
        assert issue.original == para.text[issue.start:issue.end]
        assert issue.suggestion == ""


def test_consistency_clean_document_and_disabled_rules():
    text = "第1章 总则。第2章 范围。统一使用2026年12月29日，里程为5公里。"
    result = check_text(text)
    assert not [issue for issue in result.issues if issue.type == "一致性"]
    disabled = check_text("第1章。第3章。", use_rules=False)
    assert disabled.issues == []


def test_consistency_does_not_compare_unrelated_large_numbers():
    result = check_text("共有1200人参会，另有2300人在线。")
    assert not [issue for issue in result.issues if issue.type == "一致性"]


def test_consistency_chinese_numbering():
    result = check_text("第一章 总则。第三章 事项。")
    numbering = [issue for issue in result.issues
                 if issue.type == "一致性" and "编号跳号" in issue.reason]
    assert numbering and numbering[0].original == "三"


def test_consistency_unit_variants_and_percent_rule_deduplication():
    result = check_text("长度5公里，另有3km；面积2平方米和3㎡；质量4千克与5kg。")
    reasons = [issue.reason for issue in result.issues if issue.type == "一致性"]
    assert any("距离" in reason for reason in reasons), reasons
    assert any("面积" in reason for reason in reasons), reasons
    assert any("质量" in reason for reason in reasons), reasons

    percent = check_text("完成百分之八十，另一项为80%。")
    percent_issues = [issue for issue in percent.issues if issue.type == "一致性"]
    assert len(percent_issues) == 1, [issue.reason for issue in percent_issues]
    assert percent_issues[0].original in ("百分之八十", "%")

    duplicate = check_text("完成百分之八十%。")
    assert not [issue for issue in duplicate.issues
                if issue.type == "一致性" and issue.original == "%"]


def test_consistency_never_enters_corrected_issues():
    issue = Issue(0, 0, 3, "100", "200", type="一致性")
    review = ReviewState([issue])
    review.accept(0)
    assert issue not in review.corrected_issues()

    data = docx_io.make_docx(["100人"])
    corrected, applied, _skipped = docx_io.apply_corrections(data, [issue])
    assert applied == 0 and _texts(corrected) == ["100人"]


def test_no_false_positive_on_clean_text():
    result = check_text("各单位要认真学习文件精神，切实抓好贯彻落实。\n"
                        "会议于2026年12月28日召开，共有20人参加。")
    assert result.issues == [], [it.original for it in result.issues]


def test_custom_dict():
    result = check_text("机关党委召开会议。",
                        custom_words=parse_custom_dict("机关党委=机关委员会"))
    assert any(it.suggestion == "机关委员会" for it in result.issues)


def test_invalid_date_and_punctuation():
    result = check_text("请于2026年2月30日前报送,逾期不候。。")
    types = {it.type for it in result.issues}
    assert "语句不通顺" in types or "标点符号" in types
    assert any("2026年2月30日" == it.original for it in result.issues)


def test_annotate_adds_comments_and_highlight():
    data = docx_io.make_docx(["各单位要再接再励，认真的抓好落实。"])
    result = check_document(data)
    annotated, skipped = docx_io.annotate(data, result.issues)
    assert skipped == 0
    zf = zipfile.ZipFile(io.BytesIO(annotated))
    assert "word/comments.xml" in zf.namelist()
    comments = ET.fromstring(zf.read("word/comments.xml"))
    assert len(comments.findall(f"{W}comment")) == len(result.issues)
    doc = zf.read("word/document.xml").decode("utf-8")
    assert "commentRangeStart" in doc and "highlight" in doc
    # 原文文字不变
    assert _texts(annotated) == _texts(data)


def test_apply_corrections():
    data = docx_io.make_docx(["各单位要再接再励，认真的抓好落实。"])
    result = check_document(data)
    corrected, applied, skipped = docx_io.apply_corrections(data, result.issues)
    assert applied >= 2
    assert skipped == 0
    text = _texts(corrected)[0]
    assert "再接再厉" in text and "认真地抓好" in text


def test_annotate_and_apply_preserve_drawing_by_skipping_unsafe_paragraph():
    data = _inject_inline_element(docx_io.make_docx(["错字在这里"]), "drawing")
    issue = Issue(paragraph_index=0, start=0, end=2, original="错字",
                  suggestion="正字")

    annotated, annotate_skipped = docx_io.annotate(data, [issue])
    assert annotate_skipped == 1
    assert _texts(annotated) == ["错字在这里"]
    annotated_root = ET.fromstring(zipfile.ZipFile(
        io.BytesIO(annotated)).read("word/document.xml"))
    assert annotated_root.find(f".//{W}drawing") is not None

    corrected, applied, apply_skipped = docx_io.apply_corrections(data, [issue])
    assert applied == 0 and apply_skipped == 1
    assert _texts(corrected) == ["错字在这里"]
    corrected_root = ET.fromstring(zipfile.ZipFile(
        io.BytesIO(corrected)).read("word/document.xml"))
    assert corrected_root.find(f".//{W}drawing") is not None


def test_hyperlink_paragraph_is_reported_as_skipped_not_destroyed():
    data = _inject_inline_element(docx_io.make_docx(["错字在这里"]), "hyperlink")
    issue = Issue(paragraph_index=0, start=0, end=2, original="错字",
                  suggestion="正字")
    annotated, skipped = docx_io.annotate(data, [issue])
    assert skipped == 1
    root = ET.fromstring(zipfile.ZipFile(io.BytesIO(annotated)).read(
        "word/document.xml"))
    assert root.find(f".//{W}hyperlink") is not None
    assert _texts(annotated) == ["错字在这里"]


def test_table_paragraphs_checked():
    data = docx_io.make_docx(["项目|负责人", "台帐整理|王五"])
    result = check_document(data)
    # 台帐为旧写法不报错；主要验证表格段落被纳入且位置标注正确
    paras = docx_io.read_paragraphs(data)
    assert any("表格" in p.location for p in paras)


def test_llm_json_parsing():
    assert _parse_json_array('```json\n[{"a": 1}]\n```') == [{"a": 1}]
    assert _parse_json_array("[]") == []


def test_llm_duplicate_quote_requires_valid_offset_and_unique_quote_works():
    para = Paragraph(index=0, text="错字和错字", location="正文第1段")
    cfg = LLMConfig(model="mock")

    repeated_second = [{"paragraph": 0, "quote": "错字", "offset": 3,
                        "suggestion": "正字", "type": "错别字",
                        "severity": "高", "reason": "测试"}]
    with patch("proofreader.llm._chat", return_value=json.dumps(
            repeated_second, ensure_ascii=False)):
        issues = check_with_llm([para], cfg)
    assert len(issues) == 1 and issues[0].start == 3

    repeated_ambiguous = [{"paragraph": 0, "quote": "错字",
                           "suggestion": "正字", "type": "错别字",
                           "severity": "高", "reason": "测试"}]
    with patch("proofreader.llm._chat", return_value=json.dumps(
            repeated_ambiguous, ensure_ascii=False)):
        assert check_with_llm([para], cfg) == []

    unique = Paragraph(index=1, text="只有一个错字", location="正文第2段")
    old_format = [{"paragraph": 1, "quote": "错字", "suggestion": "正字",
                   "type": "错别字", "severity": "高", "reason": "测试"}]
    with patch("proofreader.llm._chat", return_value=json.dumps(
            old_format, ensure_ascii=False)):
        issues = check_with_llm([unique], cfg)
    assert len(issues) == 1 and issues[0].start == 4


def test_year_zero_is_invalid_date():
    result = check_text("日期为0000年1月1日。")
    assert any(it.original == "0000年1月1日" and it.type == "语句不通顺"
               for it in result.issues)


def test_python_38_syntax_compatibility():
    """项目中的 Python 源文件必须能由 Python 3.8 语法解析器解析。"""
    root = Path(__file__).parent.parent
    excluded = {".git", ".venv", ".venv-win7", "build", "dist", "__pycache__"}
    sources = [path for path in list(root.rglob("*.py")) + list(root.rglob("*.pyw"))
               if not excluded.intersection(path.relative_to(root).parts)]
    assert sources, "未发现 Python 源文件"
    for source in sources:
        ast.parse(source.read_text(encoding="utf-8"),
                  filename=str(source), feature_version=(3, 8))


def test_reject_non_docx():
    try:
        docx_io.read_paragraphs(b"not a docx")
    except docx_io.DocxError:
        pass
    else:
        raise AssertionError("应抛出 DocxError")


def test_legacy_doc_fixture_read_check_convert_and_annotate():
    data = (Path(__file__).parent.parent / "examples" / "样例-待检查.doc").read_bytes()
    paragraphs = doc_io.read_doc_paragraphs(data)
    assert paragraphs and any("台帐" in text for text in paragraphs), paragraphs
    converted = docx_io.convert_to_docx(data)
    assert converted.startswith(b"PK")
    result = check_document(data, filename="样例-待检查.doc")
    assert result.issues, "旧版 .doc 应检出问题"
    annotated, _ = docx_io.annotate(data, result.issues)
    assert annotated.startswith(b"PK")
    assert docx_io.read_paragraphs(converted)[0].text == paragraphs[0]


def test_legacy_doc_errors_are_reported_cleanly():
    for raw in (b"", b"bad ole data", bytes.fromhex("d0cf11e0") + b"broken"):
        try:
            doc_io.read_doc_paragraphs(raw)
        except doc_io.DocError:
            pass
        else:
            raise AssertionError("损坏 .doc 应抛出 DocError")

    class EncryptedFake:
        def __init__(self, _data):
            pass
        def stream(self, name):
            if name == "WordDocument":
                fib = bytearray(40)
                fib[0:2] = (0xA5EC).to_bytes(2, "little")
                fib[10:12] = (0x0100).to_bytes(2, "little")
                return bytes(fib)
            raise AssertionError(name)

    with patch("proofreader.doc_io._CFB", EncryptedFake):
        try:
            doc_io.read_doc_paragraphs(b"placeholder")
        except doc_io.DocError as exc:
            assert "加密" in str(exc) and "解密" in str(exc)
        else:
            raise AssertionError("加密 .doc 应明确报错")



def test_no_false_positive_on_official_phrases():
    clean = [
        "要不断改善人民生活水平，提高群众获得感。",
        "要加强质量管理，改善工作效率。",
        "要解决产品质量问题，解决服务水平不高的问题。",
        "认真的学习态度和积极的工作态度值得肯定。",
        "全面的检查报告已经提交，深入的研究成果为决策提供了依据。",
        "暴发山洪时要及时转移群众，发挥工匠精神打造精品工程。",
        "他把把关工作做得很细。",
    ]
    for s in clean:
        result = check_text(s)
        assert result.issues == [], (s, [(i.original, i.suggestion) for i in result.issues])


def test_still_catches_real_collocation_errors():
    result = check_text("要增加服务水平，增加产品质量。\n他认真的学习。")
    originals = {it.original for it in result.issues}
    assert "增加服务水平" in originals
    assert "增加产品质量" in originals
    assert "认真的学习" in originals

def test_no_false_positive_on_more_official_phrases():
    clean = [
        "扎实的工作基础、认真的工作总结、全面的工作汇报值得肯定。",
        "深入的分析研判、严格的执行标准、仔细的检查记录已经形成。",
        "积极的工作表现和主动的服务意识受到表扬。",
        "群众反映强烈的问题要优先解决，基层反映迅速的情况要及时汇总。",
        "要解决质量管理不到位、水平参差不齐的问题。",
        "增加服务水平监测频次，增加产品质量抽检批次。",
    ]
    for s in clean:
        result = check_text(s)
        assert result.issues == [], (s, [(i.original, i.suggestion) for i in result.issues])


def test_fixed_missed_errors_103():
    # 1.0.2 测试漏报的 5 处，1.0.3 应全部检出
    cases = {
        "已完成百分之八十%。": "百分之八十%",
        "各单位要改善工作水平。": "改善工作水平",
        "要发挥优良作风。": "发挥优良作风",
        "他跑地很快。": "跑地很快",
        "他们我们一起去检查。": "他们我们",
    }
    for sentence, key in cases.items():
        result = check_text(sentence)
        assert any(key in it.original for it in result.issues), \
            (sentence, [it.original for it in result.issues])


def test_no_false_positive_103_neighbors():
    # 与新增规则相邻的正确搭配不得误报
    clean = [
        "要不断改善人民生活水平，改善群众生活水平。",
        "发挥工匠精神，发挥传统产业优势，加强作风建设。",
        "已完成百分之八十，增长了20%。",
        "他跑得很快，说得也很流利。",
        "我们一起去检查，他们也参加。",
        "要发扬优良传统，弘扬劳模精神。",
    ]
    for s in clean:
        result = check_text(s)
        assert result.issues == [], (s, [(i.original, i.suggestion) for i in result.issues])


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:
                failures += 1
                print(f"FAIL {name}: {e}")
    raise SystemExit(1 if failures else 0)
