""".docx 读写：提取段落、写入高亮+批注标注、应用修订。

只用标准库（zipfile + ElementTree）直接操作 OOXML，不依赖 python-docx，
因此整个项目核心零第三方依赖。思路借鉴 python-docx（MIT）与
docx-editor（MIT）对批注/修订部件的处理方式，但代码为独立实现。

已知边界（v1）：
- 只处理正文 document.xml（含表格、文本框中的段落），不处理页眉页脚、
  脚注尾注中的文字；
- 段落内含已有修订痕迹（w:ins / w:del）的段落不做标注重排，
  问题仍会出现在报告里；
- 含超链接或非文本行内内容的段落不做重建，以免静默丢失内容；
"""
from __future__ import annotations

import copy
import io
import zipfile
from datetime import datetime, timezone
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from .models import Issue, Paragraph

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"

for _prefix, _uri in [
    ("w", W), ("r", R),
    ("wp", "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"),
    ("a", "http://schemas.openxmlformats.org/drawingml/2006/main"),
    ("pic", "http://schemas.openxmlformats.org/drawingml/2006/picture"),
    ("w14", "http://schemas.microsoft.com/office/word/2010/wordml"),
    ("mc", "http://schemas.openxmlformats.org/markup-compatibility/2006"),
]:
    ET.register_namespace(_prefix, _uri)


def q(tag: str) -> str:
    return f"{{{W}}}{tag}"


class DocxError(ValueError):
    pass


# ---------------------------------------------------------------- 读取

def _open_zip(data: bytes) -> zipfile.ZipFile:
    if not data[:2] == b"PK":
        raise DocxError("文件不是 .docx 格式（旧版 .doc 请先用 Word/WPS 另存为 .docx）")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise DocxError(f"文件损坏，无法打开：{e}") from e
    if "word/document.xml" not in zf.namelist():
        raise DocxError("文件不是有效的 Word 文档（缺少 word/document.xml）")
    return zf


def _parse_xml(raw: bytes, limit: int = 60 * 1024 * 1024) -> ET.Element:
    if len(raw) > limit:
        raise DocxError("文档内容过大，暂不支持")
    return ET.fromstring(raw)


def _run_text(run: ET.Element) -> str:
    parts = []
    for el in run.iter():
        if el.tag == q("t"):
            parts.append(el.text or "")
        elif el.tag == q("tab"):
            parts.append("\t")
        elif el.tag == q("br") or el.tag == q("cr"):
            parts.append("\n")
    return "".join(parts)


def _paragraph_runs(p: ET.Element) -> list[ET.Element]:
    """段落内所有文字 run（排除已删除修订 w:del 内的）。"""
    deleted = {id(el) for d in p.iter(q("del")) for el in d.iter()}
    return [r for r in p.iter(q("r")) if id(r) not in deleted]


def _paragraph_text(p: ET.Element) -> str:
    return "".join(_run_text(r) for r in _paragraph_runs(p))


def _paragraph_style(p: ET.Element) -> str:
    ppr = p.find(q("pPr"))
    if ppr is not None:
        st = ppr.find(q("pStyle"))
        if st is not None:
            return st.get(q("val"), "")
    return ""


def _locations(root: ET.Element, paras: list[ET.Element]) -> list[str]:
    """给每个段落生成人类可读位置：正文第N段 / 表格第R行第C列。"""
    parent = {id(c): el for el in root.iter() for c in el}
    labels, body_no = [], 0
    for p in paras:
        node, cell, row = p, None, None
        while id(node) in parent:
            node = parent[id(node)]
            if node.tag == q("tc") and cell is None:
                cell = node
            elif node.tag == q("tr") and row is None:
                row = node
            elif node.tag == q("tbl"):
                break
        if cell is not None and row is not None:
            tbl = parent.get(id(row))
            rows = [c for c in tbl if c.tag == q("tr")] if tbl is not None else []
            r_idx = rows.index(row) + 1 if row in rows else 1
            c_idx = [c for c in row if c.tag == q("tc")].index(cell) + 1
            labels.append(f"表格第{r_idx}行第{c_idx}列")
        else:
            body_no += 1
            labels.append(f"正文第{body_no}段")
    return labels


def convert_to_docx(data: bytes) -> bytes:
    """Return DOCX bytes unchanged, or convert legacy binary DOC text-only."""
    if data.startswith(b"PK"):
        return data
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        from .doc_io import DocError, read_doc_paragraphs
        try:
            return make_docx([(paragraph, "Normal")
                              for paragraph in read_doc_paragraphs(data)])
        except DocError as exc:
            raise DocxError(str(exc)) from exc
    raise DocxError("不支持的文件格式：仅支持 .docx 或旧版二进制 .doc")


def read_paragraphs(data: bytes) -> list[Paragraph]:
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        data = convert_to_docx(data)
    zf = _open_zip(data)
    root = _parse_xml(zf.read("word/document.xml"))
    body = root.find(q("body"))
    if body is None:
        raise DocxError("文档缺少正文部分")
    para_els = list(body.iter(q("p")))
    labels = _locations(root, para_els)
    return [
        Paragraph(index=i, text=_paragraph_text(p), location=labels[i],
                  style=_paragraph_style(p))
        for i, p in enumerate(para_els)
    ]


# ---------------------------------------------------------------- 段落重排

def _char_formats(p: ET.Element) -> tuple[str, list]:
    """返回段落文本与每个字符对应的 rPr（深拷贝模板，None 表示无格式）。"""
    text_parts, formats = [], []
    for run in _paragraph_runs(p):
        t = _run_text(run)
        rpr = run.find(q("rPr"))
        formats.extend([rpr] * len(t))
        text_parts.append(t)
    return "".join(text_parts), formats


def _make_run(text: str, rpr: ET.Element | None,
              highlight: str | None = None) -> ET.Element:
    run = ET.Element(q("r"))
    new_rpr = copy.deepcopy(rpr) if rpr is not None else ET.Element(q("rPr"))
    if highlight:
        for tag in ("highlight", "u"):
            old = new_rpr.find(q(tag))
            if old is not None:
                new_rpr.remove(old)
        hl = ET.SubElement(new_rpr, q("highlight"))
        hl.set(q("val"), highlight)
        u = ET.SubElement(new_rpr, q("u"))
        u.set(q("val"), "single")
    if len(new_rpr):
        run.append(new_rpr)
    # 按 \t \n 切分，分别生成 w:tab / w:br / w:t
    buf = ""
    def flush():
        nonlocal buf
        if buf:
            t = ET.SubElement(run, q("t"))
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            t.text = buf
            buf = ""
    for ch in text:
        if ch == "\t":
            flush(); ET.SubElement(run, q("tab"))
        elif ch == "\n":
            flush(); ET.SubElement(run, q("br"))
        else:
            buf += ch
    flush()
    return run


def _rebuild_paragraph(p: ET.Element, segments: list[tuple]) -> bool:
    """用 segments 重排段落文字。segments: (text, rpr, highlight, comment_id)。

    遇到无法安全重建的行内 OOXML 或已有修订时返回 False，由调用方计入跳过数。
    """
    if p.find(f".//{q('ins')}") is not None or p.find(f".//{q('del')}") is not None:
        return False
    children = list(p)
    if any(child.tag not in (q("pPr"), q("r")) for child in children):
        return False
    removable = []
    for child in children:
        if child.tag in (q("r"), q("hyperlink"), q("smartTag"), q("sdt")):
            # 重建会丢掉 wrapper 语义（如超链接目标），故只处理普通纯文本 run。
            # 未知/非文本 OOXML（drawing、域、嵌入对象等）一律保留原段落并跳过。
            if child.tag != q("r"):
                return False
            for node in child:
                if node.tag == q("rPr"):
                    continue
                if node.tag not in (q("t"), q("tab"), q("br"), q("cr")):
                    return False
            removable.append(child)
    if not removable and segments:
        insert_at = 1 if p.find(q("pPr")) is not None else 0
    elif removable:
        insert_at = list(p).index(removable[0])
    else:
        return True
    for child in removable:
        p.remove(child)

    new_els: list[ET.Element] = []
    for text, rpr, highlight, comment_id in segments:
        if comment_id is not None:
            start = ET.Element(q("commentRangeStart"))
            start.set(q("id"), str(comment_id))
            new_els.append(start)
        if text:
            new_els.append(_make_run(text, rpr, highlight))
        if comment_id is not None:
            end = ET.Element(q("commentRangeEnd"))
            end.set(q("id"), str(comment_id))
            new_els.append(end)
            ref_run = ET.Element(q("r"))
            rpr_el = ET.SubElement(ref_run, q("rPr"))
            style = ET.SubElement(rpr_el, q("rStyle"))
            style.set(q("val"), "CommentReference")
            ref = ET.SubElement(ref_run, q("commentReference"))
            ref.set(q("id"), str(comment_id))
            new_els.append(ref_run)
    for i, el in enumerate(new_els):
        p.insert(insert_at + i, el)
    return True


def _non_overlapping(issues: list[Issue]) -> list[Issue]:
    chosen, occupied_until = [], -1
    for it in sorted(issues, key=lambda x: (x.start, -(x.end - x.start))):
        if it.start >= occupied_until:
            chosen.append(it)
            occupied_until = it.end
    return chosen


# ---------------------------------------------------------------- 批注部件

HIGHLIGHT_BY_TYPE = {
    "错别字": "yellow",
    "用词不当": "cyan",
    "语句不通顺": "green",
    "标点符号": "magenta",
    "格式规范": "lightGray",
    "逻辑衔接": "darkYellow",
    "疑似问题": "lightGray",
}


def _comment_text(it: Issue) -> str:
    lines = [f"【{it.type}·{it.severity}】{it.original}"]
    if it.applicable:
        lines.append(f"建议改为：{it.suggestion}")
    elif it.suggestion:
        lines.append(f"建议：{it.suggestion}")
    if it.reason:
        lines.append(it.reason)
    lines.append(f"（{it.source}检查）")
    return "\n".join(lines)


def _ensure_comment_parts(parts: dict[str, bytes]) -> tuple[ET.Element, int]:
    """确保 comments.xml 存在并已登记，返回 (comments根, 下一个可用id)。"""
    if "word/comments.xml" in parts:
        root = _parse_xml(parts["word/comments.xml"])
        ids = [int(c.get(q("id"), "0")) for c in root.findall(q("comment"))]
        return root, (max(ids) + 1 if ids else 0)
    root = ET.Element(q("comments"))
    # 登记 [Content_Types].xml
    ct_root = _parse_xml(parts["[Content_Types].xml"])
    if not any(el.get("PartName") == "/word/comments.xml" for el in ct_root):
        ov = ET.SubElement(ct_root, f"{{{CT}}}Override")
        ov.set("PartName", "/word/comments.xml")
        ov.set("ContentType",
               "application/vnd.openxmlformats-officedocument"
               ".wordprocessingml.comments+xml")
        parts["[Content_Types].xml"] = _serialize(ct_root, default_ns=CT)
    # 登记 word/_rels/document.xml.rels
    rels_name = "word/_rels/document.xml.rels"
    if rels_name in parts:
        rels_root = _parse_xml(parts[rels_name])
    else:
        rels_root = ET.Element(f"{{{PR}}}Relationships")
    if not any(el.get("Target") == "comments.xml" for el in rels_root):
        used = {el.get("Id") for el in rels_root}
        n = 1
        while f"rId{n}" in used:
            n += 1
        rel = ET.SubElement(rels_root, f"{{{PR}}}Relationship")
        rel.set("Id", f"rId{n}")
        rel.set("Type", f"{R}/comments")
        rel.set("Target", "comments.xml")
        parts[rels_name] = _serialize(rels_root, default_ns=PR)
    return root, 0


def _serialize(root: ET.Element, default_ns: str | None = None) -> bytes:
    # [Content_Types].xml 与 .rels 必须使用默认命名空间，
    # 带前缀的写法会被部分办公软件（如 LibreOffice）拒绝加载。
    if default_ns:
        ET.register_namespace("", default_ns)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _write_zip(parts: dict[str, bytes], order: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in order:
            if name in parts:
                zf.writestr(name, parts[name])
        for name in parts:
            if name not in order:
                zf.writestr(name, parts[name])
    return buf.getvalue()


def _load_parts(data: bytes) -> tuple[dict[str, bytes], list[str]]:
    zf = _open_zip(data)
    order = zf.namelist()
    return {name: zf.read(name) for name in order}, order


# ---------------------------------------------------------------- 对外：标注 / 修订

def annotate(data: bytes, issues: list[Issue],
             author: str = "文档校对") -> tuple[bytes, int]:
    """生成标注版：问题处高亮+下划线，并挂 Word 批注写明建议与理由。

    返回 (新文档字节, 因含修订或无法安全重建内容而跳过标注的问题数)。
    原文档不被修改。
    """
    data = convert_to_docx(data)
    parts, order = _load_parts(data)
    root = _parse_xml(parts["word/document.xml"])
    para_els = list(root.find(q("body")).iter(q("p")))
    comments_root, next_id = _ensure_comment_parts(parts)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    by_para: dict[int, list[Issue]] = {}
    for it in issues:
        by_para.setdefault(it.paragraph_index, []).append(it)

    skipped = 0
    for idx, para_issues in by_para.items():
        if idx >= len(para_els):
            continue
        p = para_els[idx]
        text, formats = _char_formats(p)
        chosen = [it for it in _non_overlapping(para_issues)
                  if 0 <= it.start < it.end <= len(text)
                  and text[it.start:it.end] == it.original]
        skipped += sum(1 for it in para_issues
                       if not (0 <= it.start < it.end <= len(text))
                       or text[it.start:it.end] != it.original)
        if not chosen:
            continue
        segments, cursor = [], 0
        pending_comments = []
        for it in chosen:
            if it.start > cursor:
                segments.append((text[cursor:it.start], formats[cursor], None, None))
            cid = next_id
            next_id += 1
            pending_comments.append((cid, it))
            segments.append((text[it.start:it.end], formats[it.start],
                             HIGHLIGHT_BY_TYPE.get(it.type, "yellow"), cid))
            cursor = it.end
        if cursor < len(text):
            segments.append((text[cursor:], formats[cursor], None, None))
        if not _rebuild_paragraph(p, segments):
            skipped += len(chosen)
            next_id -= len(pending_comments)
            continue
        for cid, it in pending_comments:
            comment = ET.SubElement(comments_root, q("comment"))
            comment.set(q("id"), str(cid))
            comment.set(q("author"), author)
            comment.set(q("date"), now)
            comment.set(q("initials"), author[:2])
            for line in _comment_text(it).split("\n"):
                cp = ET.SubElement(comment, q("p"))
                cr = ET.SubElement(cp, q("r"))
                ct = ET.SubElement(cr, q("t"))
                ct.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                ct.text = line

    parts["word/document.xml"] = _serialize(root)
    parts["word/comments.xml"] = _serialize(comments_root)
    return _write_zip(parts, order), skipped


def apply_corrections(data: bytes, issues: list[Issue]) -> tuple[bytes, int, int]:
    """生成修订版，返回 (字节, 已应用数, 因无法安全重建而跳过的问题数)。"""
    data = convert_to_docx(data)
    parts, order = _load_parts(data)
    root = _parse_xml(parts["word/document.xml"])
    para_els = list(root.find(q("body")).iter(q("p")))

    by_para: dict[int, list[Issue]] = {}
    for it in issues:
        if it.applicable and it.type != "一致性":
            by_para.setdefault(it.paragraph_index, []).append(it)

    applied = 0
    skipped = 0
    for idx, para_issues in by_para.items():
        if idx >= len(para_els):
            continue
        p = para_els[idx]
        text, formats = _char_formats(p)
        chosen = [it for it in _non_overlapping(para_issues)
                  if 0 <= it.start < it.end <= len(text)
                  and text[it.start:it.end] == it.original]
        if not chosen:
            continue
        chars = list(text)
        char_fmts = list(formats)
        for it in sorted(chosen, key=lambda x: -x.start):
            fmt = formats[it.start]
            chars[it.start:it.end] = list(it.suggestion)
            char_fmts[it.start:it.end] = [fmt] * len(it.suggestion)
        # 按格式相同与否合并成段
        segments = []
        for ch, fmt in zip(chars, char_fmts):
            if segments and segments[-1][1] is fmt:
                segments[-1] = (segments[-1][0] + ch, fmt, None, None)
            else:
                segments.append((ch, fmt, None, None))
        if _rebuild_paragraph(p, segments):
            applied += len(chosen)
        else:
            skipped += len(chosen)

    parts["word/document.xml"] = _serialize(root)
    return _write_zip(parts, order), applied, skipped


# ---------------------------------------------------------------- 生成样例文档

def make_docx(items: list) -> bytes:
    """生成一个最小 .docx。items 为字符串，或 (文本, 样式) 元组，
    样式可为 Title / Heading1 / Normal；以「|」分隔的字符串生成表格行。"""
    body_parts, table_rows = [], []

    def flush_table():
        if not table_rows:
            return
        rows = []
        for row in table_rows:
            cells = "".join(
                f'<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr>'
                f'<w:p><w:r><w:t xml:space="preserve">{escape(c)}</w:t></w:r></w:p></w:tc>'
                for c in row)
            rows.append(f"<w:tr>{cells}</w:tr>")
        cols = max(len(r) for r in table_rows)
        grid = "".join(f'<w:gridCol w:w="{8400 // cols}"/>' for _ in range(cols))
        body_parts.append(
            '<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/>'
            '<w:tblW w:w="8400" w:type="dxa"/></w:tblPr>'
            f"<w:tblGrid>{grid}</w:tblGrid>" + "".join(rows) + "</w:tbl>")
        table_rows.clear()

    for item in items:
        text, style = item if isinstance(item, tuple) else (item, "Normal")
        if "|" in text and style == "Normal":
            table_rows.append([c.strip() for c in text.split("|")])
            continue
        flush_table()
        style_xml = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style != "Normal" else ""
        body_parts.append(
            f"<w:p>{style_xml}<w:r><w:t xml:space=\"preserve\">"
            f"{escape(text)}</w:t></w:r></w:p>")
    flush_table()

    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W}"><w:body>' + "".join(body_parts) +
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:bottom="1440" w:left="1800" w:right="1800"/>'
        "</w:sectPr></w:body></w:document>")
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{W}">'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/><w:rPr><w:rFonts w:ascii="Calibri" '
        'w:eastAsia="SimSun"/><w:sz w:val="21"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/>'
        '<w:basedOn w:val="Normal"/><w:pPr><w:jc w:val="center"/></w:pPr>'
        '<w:rPr><w:b/><w:sz w:val="44"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
        '<w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>'
        '<w:style w:type="table" w:styleId="TableGrid">'
        '<w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>'
        + "".join(f'<w:{b} w:val="single" w:sz="4" w:space="0" w:color="auto"/>'
                  for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
        + "</w:tblBorders></w:tblPr></w:style>"
        '<w:style w:type="character" w:styleId="CommentReference">'
        '<w:name w:val="annotation reference"/><w:rPr><w:sz w:val="16"/>'
        "</w:rPr></w:style></w:styles>")
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Types xmlns="{CT}">'
        '<Default Extension="rels" ContentType="application/vnd.openxml-'
        'formats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.'
        'openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.'
        'openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>')
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PR}"><Relationship Id="rId1" '
        f'Type="{R}/officeDocument" Target="word/document.xml"/></Relationships>')
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PR}"><Relationship Id="rId1" '
        f'Type="{R}/styles" Target="styles.xml"/></Relationships>')

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document)
        zf.writestr("word/styles.xml", styles)
        zf.writestr("word/_rels/document.xml.rels", doc_rels)
    return buf.getvalue()
