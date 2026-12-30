"""本地网页服务：上传 .docx -> 检查 -> 下载标注版/修订版/报告。

只监听 127.0.0.1，文档只在本机内存中处理，不落盘；
用户主动启用云端大模型时，文本会发送到其填写的接口地址。
API Key 只随请求透传，不保存、不记录日志。
"""
from __future__ import annotations

import base64
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

from . import docx_io
from .checker import check_document
from .llm import LLMConfig
from .models import CheckResult
from .report import render_html_report
from .rules import parse_custom_dict

MAX_UPLOAD = 25 * 1024 * 1024
_sessions: dict[str, dict] = {}
_lock = threading.Lock()


def _store_session(data: bytes, result: CheckResult) -> str:
    sid = secrets.token_urlsafe(16)
    with _lock:
        while len(_sessions) >= 10:
            _sessions.pop(next(iter(_sessions)))
        _sessions[sid] = {"data": data, "result": result}
    return sid


def _run_check(data: bytes, filename: str, payload: dict) -> dict:
    llm_cfg = None
    llm = payload.get("llm") or {}
    if llm.get("enabled"):
        llm_cfg = LLMConfig(
            base_url=str(llm.get("base_url", "")).strip(),
            api_key=str(llm.get("api_key", "")).strip(),
            model=str(llm.get("model", "")).strip())
        if not llm_cfg.base_url or not llm_cfg.model:
            raise ValueError("启用大模型时需填写接口地址和模型名称")
    result = check_document(
        data, filename=filename,
        custom_words=parse_custom_dict(payload.get("custom_dict", "")),
        llm_config=llm_cfg,
        use_macbert=bool(payload.get("use_macbert")))
    sid = _store_session(data, result)
    return {
        "session_id": sid,
        "filename": filename,
        "summary": result.summary(),
        "engines": result.engines,
        "warnings": result.warnings,
        "issues": [it.to_dict() for it in result.issues],
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "DocxProofreader/1.0"

    def log_message(self, fmt, *args):   # 不记录请求细节，避免泄露文件名等
        pass

    # ---------- 工具 ----------
    def _send(self, code: int, body: bytes, content_type: str,
              filename: str | None = None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if filename:
            self.send_header(
                "Content-Disposition",
                f"attachment; filename*=UTF-8''{quote(filename)}")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, obj: dict):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length > MAX_UPLOAD * 2:
            raise ValueError("上传内容过大（上限约 25MB）")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    # ---------- 路由 ----------
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            page = Path(__file__).parent / "web" / "index.html"
            self._send(200, page.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/health":
            self._send_json(200, {"ok": True})
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):
        try:
            payload = self._read_json()
            if self.path == "/api/check":
                data = base64.b64decode(payload.get("data_b64", ""))
                if len(data) > MAX_UPLOAD:
                    raise ValueError("文件过大（上限 25MB）")
                filename = str(payload.get("filename", "文档.docx"))
                if not filename.lower().endswith((".docx", ".doc")):
                    raise ValueError("只支持 .docx 或旧版 .doc 文件")
                data = docx_io.convert_to_docx(data)
                self._send_json(200, _run_check(data, filename, payload))
            elif self.path == "/api/check_text":
                text = str(payload.get("text", "")).strip()
                if not text:
                    raise ValueError("请先粘贴要检查的文本")
                data = docx_io.make_docx(text.splitlines())
                self._send_json(200, _run_check(data, "粘贴文本.docx", payload))
            elif self.path == "/api/download":
                self._download(payload)
            else:
                self._send_json(404, {"error": "not found"})
        except (ValueError, docx_io.DocxError) as e:
            self._send_json(400, {"error": str(e)})
        except Exception as e:  # 兜底，避免连接挂死
            self._send_json(500, {"error": f"处理失败：{e}"})

    def _download(self, payload: dict):
        with _lock:
            session = _sessions.get(str(payload.get("session_id", "")))
        if session is None:
            raise ValueError("检查结果已过期，请重新上传检查")
        result: CheckResult = session["result"]
        selected = payload.get("selected_ids")
        if selected is None:
            chosen = result.issues
        else:
            ids = {int(i) for i in selected}
            chosen = [it for it in result.issues if it.id in ids]
        stem = Path(result.filename).stem or "文档"
        kind = payload.get("kind")
        if kind == "annotated":
            data, skipped = docx_io.annotate(session["data"], chosen)
            name = f"{stem}-标注版.docx"
            if skipped:
                name = f"{stem}-标注版（{skipped}处因含无法安全重建的内容而跳过）.docx"
            self._send(200, data,
                       "application/vnd.openxmlformats-officedocument"
                       ".wordprocessingml.document", name)
        elif kind == "corrected":
            chosen = [it for it in chosen if it.type != "一致性"]
            data, applied, skipped = docx_io.apply_corrections(session["data"], chosen)
            suffix = f"已应用{applied}处"
            if skipped:
                suffix += f"，{skipped}处因含无法安全重建的内容而跳过"
            self._send(200, data,
                       "application/vnd.openxmlformats-officedocument"
                       ".wordprocessingml.document",
                       f"{stem}-修订版（{suffix}）.docx")
        elif kind == "report":
            self._send(200, render_html_report(result).encode("utf-8"),
                       "text/html; charset=utf-8", f"{stem}-校对报告.html")
        else:
            raise ValueError("未知的下载类型")


def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"文档校对已启动：http://{host}:{port}（Ctrl+C 停止）")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
