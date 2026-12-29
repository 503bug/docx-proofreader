"""Minimal standard-library CFB/OLE2 and MS-DOC text reader.

Only plain paragraph text is extracted; formatting and embedded content are not
preserved. Unsupported/corrupt container structures fail with DocError.
"""
from __future__ import annotations

import re
import struct


class DocError(ValueError):
    pass


_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_FREE = 0xFFFFFFFF
_END = 0xFFFFFFFE
_FAT = 0xFFFFFFFD
_DIF = 0xFFFFFFFC
_MAX_SECTORS = 2_000_000


class _CFB:
    def __init__(self, data: bytes):
        if len(data) < 512 or data[:8] != _SIGNATURE:
            raise DocError("不是有效的 OLE2 .doc 文件")
        self.data = data
        self.major = self.u16(26)
        shift = self.u16(30)
        mini_shift = self.u16(32)
        if shift not in (9, 12) or mini_shift != 6:
            raise DocError("不支持的 OLE2 扇区大小")
        self.sector_size = 1 << shift
        self.header_size = self.sector_size
        if len(data) < self.header_size:
            raise DocError("OLE2 文件头不完整")
        self.mini_size = 1 << mini_shift
        if self.major not in (3, 4):
            raise DocError("不支持的 OLE2 版本")
        self.num_fat = self.u32(44)
        self.first_dir = self.u32(48)
        self.mini_cutoff = self.u32(56)
        self.first_mini_fat = self.u32(60)
        self.num_mini_fat = self.u32(64)
        self.first_difat = self.u32(68)
        self.num_difat = self.u32(72)
        self.sector_count = (len(data) - self.header_size) // self.sector_size
        if self.sector_count > _MAX_SECTORS or len(data) != self.header_size + self.sector_count * self.sector_size:
            raise DocError("OLE2 文件长度或扇区数量无效")
        difat = list(struct.unpack_from("<109I", data, 76))
        difat = [x for x in difat if x < _MAX_SECTORS]
        sid = self.first_difat
        for _ in range(self.num_difat):
            sec = self.sector(sid)
            vals = struct.unpack("<{}I".format(self.sector_size // 4), sec)
            difat.extend(x for x in vals[:-1] if x < _MAX_SECTORS)
            sid = vals[-1]
            if sid in (_END, _FREE):
                break
        if len(difat) < self.num_fat:
            raise DocError("OLE2 FAT/DIFAT 不完整")
        self.fat = []
        for fat_sid in difat[:self.num_fat]:
            self.fat.extend(struct.unpack("<{}I".format(self.sector_size // 4), self.sector(fat_sid)))
        directory = self.read_chain(self.first_dir, self.fat)
        self.entries = []
        for off in range(0, len(directory) - 127, 128):
            raw = directory[off:off + 128]
            nlen = struct.unpack_from("<H", raw, 64)[0]
            name = raw[:max(0, nlen - 2)].decode("utf-16le", "replace") if nlen >= 2 else ""
            typ = raw[66]
            start = struct.unpack_from("<I", raw, 116)[0]
            size = struct.unpack_from("<Q", raw, 120)[0]
            if self.major == 3:
                size &= 0xFFFFFFFF
            self.entries.append((name, typ, start, size))
        if not self.entries or self.entries[0][1] != 5:
            raise DocError("OLE2 根目录损坏")
        _, _, root_start, root_size = self.entries[0]
        self.mini_stream = self.read_chain(root_start, self.fat, root_size) if root_size else b""
        self.mini_fat = []
        if self.num_mini_fat:
            raw = self.read_chain(self.first_mini_fat, self.fat,
                                  self.num_mini_fat * self.sector_size)
            self.mini_fat = list(struct.unpack("<{}I".format(len(raw) // 4), raw[:len(raw) // 4 * 4]))

    def u16(self, off):
        return struct.unpack_from("<H", self.data, off)[0]

    def u32(self, off):
        return struct.unpack_from("<I", self.data, off)[0]

    def sector(self, sid):
        if sid >= self.sector_count:
            raise DocError("OLE2 扇区索引越界")
        off = self.header_size + sid * self.sector_size
        return self.data[off:off + self.sector_size]

    def read_chain(self, start, table, size=None):
        if start in (_END, _FREE):
            return b""
        chunks, seen, sid = [], set(), start
        while sid not in (_END, _FREE):
            if sid >= len(table) or sid in seen or len(seen) > self.sector_count:
                raise DocError("OLE2 扇区链损坏或形成循环")
            seen.add(sid)
            chunks.append(self.sector(sid))
            sid = table[sid]
        result = b"".join(chunks)
        return result[:size] if size is not None else result

    def stream(self, name):
        entry = next((e for e in self.entries if e[0] == name and e[1] == 2), None)
        if entry is None:
            raise DocError(".doc 缺少 {} 流".format(name))
        _, _, start, size = entry
        if size < self.mini_cutoff and name != "Root Entry":
            if not self.mini_fat:
                raise DocError("OLE2 mini stream 缺失，无法读取小型流")
            chunks, seen, sid = [], set(), start
            while sid not in (_END, _FREE):
                if sid >= len(self.mini_fat) or sid in seen:
                    raise DocError("OLE2 mini stream 链损坏")
                seen.add(sid)
                off = sid * self.mini_size
                if off + self.mini_size > len(self.mini_stream):
                    raise DocError("OLE2 mini stream 越界")
                chunks.append(self.mini_stream[off:off + self.mini_size])
                sid = self.mini_fat[sid]
            return b"".join(chunks)[:size]
        return self.read_chain(start, self.fat, size)


def _word_codepage(lid):
    # LCID 常用代码页；大陆中文 .doc 通常使用 Windows-936。
    return {0x0804: "cp936", 0x1004: "cp936", 0x0404: "cp950",
            0x0c04: "cp950", 0x0409: "cp1252", 0x0809: "cp1252"}.get(lid, "cp1252")


def read_doc_paragraphs(data: bytes) -> list[str]:
    """从二进制 Word 文档提取正文段落，表格单元格也按段落处理。"""
    try:
        cfb = _CFB(data)
        word = cfb.stream("WordDocument")
        if len(word) < 34:
            raise DocError("WordDocument 流过短，FIB 不完整")
        if struct.unpack_from("<H", word, 0)[0] != 0xA5EC:
            raise DocError("无效的 MS-DOC 文件标识")
        lid = struct.unpack_from("<H", word, 6)[0]
        flags = struct.unpack_from("<H", word, 10)[0]
        if flags & 0x0100:
            raise DocError("此 .doc 已加密，请先用 Word/WPS 解密并另存为未加密文档")
        table_name = "1Table" if flags & 0x0200 else "0Table"
        table = cfb.stream(table_name)
        # FIB variable arrays: FibBase (32), csw + rgw, cslw + rglw,
        # followed by cbRgFcLcb and (fc,lcb) pairs; fcClx is pair 33.
        csw = struct.unpack_from("<H", word, 32)[0]
        pos = 34 + csw * 2
        if pos + 4 > len(word):
            raise DocError("FIB 字段越界")
        cslw = struct.unpack_from("<H", word, pos)[0]
        pos += 2 + cslw * 4
        if pos + 2 > len(word):
            raise DocError("FIB 字段越界")
        pair_count = struct.unpack_from("<H", word, pos)[0]
        pos += 2
        if pair_count <= 33 or pos + (33 + 1) * 8 > len(word):
            raise DocError("FIB 缺少 Clx 定位字段")
        fc_clx, lcb_clx = struct.unpack_from("<II", word, pos + 33 * 8)
        if not lcb_clx or fc_clx + lcb_clx > len(table):
            raise DocError("Clx 数据范围无效")
        clx = table[fc_clx:fc_clx + lcb_clx]
        cur = 0
        while cur < len(clx) and clx[cur] == 0x01:
            if cur + 3 > len(clx):
                raise DocError("Clx 格式记录损坏")
            cb = struct.unpack_from("<H", clx, cur + 1)[0]
            cur += 3 + cb
        if cur + 5 > len(clx) or clx[cur] != 0x02:
            raise DocError("Clx 中未找到 piece table")
        plc_len = struct.unpack_from("<I", clx, cur + 1)[0]
        plc = clx[cur + 5:cur + 5 + plc_len]
        if len(plc) != plc_len or plc_len < 4 or (plc_len - 4) % 12:
            raise DocError("piece table 长度无效")
        pieces = (plc_len - 4) // 12
        cps = struct.unpack_from("<{}I".format(pieces + 1), plc, 0)
        pcd_base = 4 * (pieces + 1)
        text_parts = []
        for i in range(pieces):
            count = cps[i + 1] - cps[i]
            if count < 0:
                raise DocError("piece table CP 范围无效")
            pcd = plc[pcd_base + i * 8:pcd_base + (i + 1) * 8]
            fc_raw = struct.unpack_from("<I", pcd, 2)[0]
            compressed = bool(fc_raw & 0x40000000)
            fc = fc_raw & 0x3FFFFFFF
            if compressed:
                fc //= 2
                end = fc + count
                if end > len(word):
                    raise DocError("压缩文本 piece 越界")
                raw = word[fc:end]
                try:
                    text_parts.append(raw.decode(_word_codepage(lid), "replace"))
                except LookupError:
                    text_parts.append(raw.decode("cp1252", "replace"))
            else:
                end = fc + count * 2
                if end > len(word):
                    raise DocError("UTF-16 文本 piece 越界")
                text_parts.append(word[fc:end].decode("utf-16le", "replace"))
        text = "".join(text_parts)
        return [part for part in re.split(r"[\r\x07]", text) if part.strip()]
    except DocError:
        raise
    except (IndexError, struct.error, OverflowError, UnicodeError) as exc:
        raise DocError(".doc 文件损坏或结构不受支持：{}".format(exc)) from exc
