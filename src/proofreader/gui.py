"""Tkinter 桌面窗口：所有文档检查在工作线程执行，UI 更新留在主线程。"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

from . import docx_io, pycorrector_engine
from .checker import check_document
from .llm import LLMConfig
from .report import render_html_report
from .rules import parse_custom_dict


class ProofreaderApp:
    def __init__(self, root=None):
        self.root = root or tk.Tk()
        self.root.title("文档校对")
        self.root.geometry("1100x650")
        self.root.minsize(800, 450)
        self.data = None
        self.filename = ""
        self.result = None
        self.custom_words = {}
        self._summary_text = "就绪"
        self._events = queue.Queue()
        self._busy = False
        self._build_ui()
        self.root.report_callback_exception = self._report_callback_exception
        self.root.after(100, self._poll_events)

    def _report_callback_exception(self, exc_type, exc_value, traceback):
        messagebox.showerror("程序错误", str(exc_value), parent=self.root)

    def _build_ui(self):
        outer = ttk.Frame(self.root, padding=8)
        outer.pack(fill=tk.BOTH, expand=True)

        actions = ttk.Frame(outer)
        actions.pack(fill=tk.X, pady=(0, 6))
        self.open_button = ttk.Button(actions, text="打开 DOCX", command=self.open_file)
        self.open_button.pack(side=tk.LEFT, padx=(0, 5))
        self.check_button = ttk.Button(actions, text="开始检查", command=self.start_check,
                                       state=tk.DISABLED)
        self.check_button.pack(side=tk.LEFT, padx=5)
        ttk.Button(actions, text="加载自定义词表", command=self.load_dictionary).pack(
            side=tk.LEFT, padx=5)
        ttk.Button(actions, text="导出标注版", command=self.export_annotated).pack(
            side=tk.LEFT, padx=5)
        ttk.Button(actions, text="导出修订版", command=self.export_corrected).pack(
            side=tk.LEFT, padx=5)
        ttk.Button(actions, text="导出 HTML 报告", command=self.export_report).pack(
            side=tk.LEFT, padx=5)

        settings = ttk.LabelFrame(outer, text="可选检查引擎", padding=6)
        settings.pack(fill=tk.X, pady=(0, 6))
        self.llm_enabled = tk.BooleanVar(value=False)
        ttk.Checkbutton(settings, text="启用大模型", variable=self.llm_enabled).grid(
            row=0, column=0, sticky=tk.W, padx=4)
        ttk.Label(settings, text="接口地址").grid(row=0, column=1, padx=(8, 2))
        self.llm_url = ttk.Entry(settings, width=30)
        self.llm_url.insert(0, "https://api.openai.com/v1")
        self.llm_url.grid(row=0, column=2, sticky=tk.EW, padx=2)
        ttk.Label(settings, text="模型").grid(row=0, column=3, padx=(8, 2))
        self.llm_model = ttk.Entry(settings, width=18)
        self.llm_model.grid(row=0, column=4, padx=2)
        ttk.Label(settings, text="API Key").grid(row=0, column=5, padx=(8, 2))
        self.llm_key = ttk.Entry(settings, width=24, show="•")
        self.llm_key.grid(row=0, column=6, sticky=tk.EW, padx=2)
        self.macbert_enabled = tk.BooleanVar(value=False)
        self.macbert_check = ttk.Checkbutton(settings, text="启用 MacBERT（本地）",
                                             variable=self.macbert_enabled)
        self.macbert_check.grid(row=0, column=7, sticky=tk.W, padx=(12, 4))
        settings.columnconfigure(2, weight=1)
        settings.columnconfigure(6, weight=1)
        if not pycorrector_engine.available():
            self.macbert_check.configure(state=tk.DISABLED)
            self.macbert_enabled.set(False)

        self.file_label = ttk.Label(outer, text="尚未打开文档", anchor=tk.W)
        self.file_label.pack(fill=tk.X, pady=(0, 5))
        columns = ("location", "type", "severity", "original", "suggestion", "reason")
        self.table = ttk.Treeview(outer, columns=columns, show="headings", selectmode="browse")
        titles = {"location": "位置", "type": "类型", "severity": "严重程度",
                  "original": "原文", "suggestion": "建议", "reason": "理由"}
        widths = {"location": 130, "type": 100, "severity": 75,
                  "original": 170, "suggestion": 170, "reason": 340}
        for column in columns:
            self.table.heading(column, text=titles[column])
            self.table.column(column, width=widths[column], minwidth=60,
                              stretch=column == "reason")
        scrollbar = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        self.table.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.status = tk.StringVar(value="就绪")
        ttk.Label(self.root, textvariable=self.status, relief=tk.SUNKEN,
                  anchor=tk.W, padding=(6, 3)).pack(side=tk.BOTTOM, fill=tk.X)

    def open_file(self):
        path = filedialog.askopenfilename(title="选择 Word 文档",
                                          filetypes=[("Word 文档", "*.docx"),
                                                     ("所有文件", "*.*")])
        if path:
            try:
                self.load_document(path)
            except Exception as exc:
                messagebox.showerror("无法打开文档", str(exc), parent=self.root)

    def load_document(self, path):
        path = Path(path)
        data = path.read_bytes()
        paragraphs = docx_io.read_paragraphs(data)
        self.data = data
        self.filename = path.name
        self.result = None
        self.file_label.configure(text=str(path))
        self.check_button.configure(state=tk.NORMAL)
        self._clear_table()
        self.status.set("已加载：{} 段，{} 字；尚未检查".format(
            len(paragraphs), sum(len(p.text) for p in paragraphs)))

    def load_dictionary(self):
        path = filedialog.askopenfilename(title="选择自定义词表",
                                          filetypes=[("文本文件", "*.txt"),
                                                     ("所有文件", "*.*")])
        if not path:
            return
        try:
            self.custom_words = parse_custom_dict(Path(path).read_text(encoding="utf-8-sig"))
            messagebox.showinfo("自定义词表", "已加载 {} 条词条。".format(
                len(self.custom_words)), parent=self.root)
        except Exception as exc:
            messagebox.showerror("无法加载词表", str(exc), parent=self.root)

    def _llm_config(self):
        if not self.llm_enabled.get():
            return None
        url = self.llm_url.get().strip()
        model = self.llm_model.get().strip()
        if not url or not model:
            raise ValueError("启用大模型时，接口地址和模型名称不能为空。")
        return LLMConfig(base_url=url, model=model, api_key=self.llm_key.get().strip())

    def start_check(self):
        if self._busy or self.data is None:
            return
        try:
            config = self._llm_config()
        except Exception as exc:
            messagebox.showerror("配置错误", str(exc), parent=self.root)
            return
        data, filename = self.data, self.filename
        custom_words = dict(self.custom_words)
        use_macbert = bool(self.macbert_enabled.get())
        self._busy = True
        self.check_button.configure(state=tk.DISABLED)
        self.status.set("正在后台检查，请稍候……")

        def worker():
            try:
                result = check_document(data, filename=filename,
                                        custom_words=custom_words,
                                        llm_config=config, use_macbert=use_macbert)
                _annotated, skipped = docx_io.annotate(data, result.issues)
                self._events.put(("result", (result, skipped)))
            except Exception as exc:
                self._events.put(("error", str(exc)))

        threading.Thread(target=worker, name="proofreader-check", daemon=True).start()

    def _poll_events(self):
        try:
            while True:
                kind, payload = self._events.get_nowait()
                self._busy = False
                self.check_button.configure(state=tk.NORMAL if self.data is not None else tk.DISABLED)
                if kind == "error":
                    self.status.set("检查失败")
                    messagebox.showerror("检查失败", payload, parent=self.root)
                else:
                    result, skipped = payload
                    self.result = result
                    self._show_result(result, skipped)
                    for warning in result.warnings:
                        messagebox.showwarning("检查提示", warning, parent=self.root)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def _clear_table(self):
        for item in self.table.get_children():
            self.table.delete(item)

    def _show_result(self, result, skipped=0):
        self._clear_table()
        for issue in result.issues:
            self.table.insert("", tk.END, values=(issue.location, issue.type,
                              issue.severity, issue.original, issue.suggestion,
                              issue.reason))
        summary = result.summary()
        self._summary_text = "检查完成：{} 段 / {} 字 / {} 个问题 / {} 个跳过；引擎：{}".format(
            summary["paragraphs"], summary["chars"], summary["issues"], skipped,
            "、".join(result.engines))
        self.status.set(self._summary_text)

    def _save_path(self, title, default_name):
        return filedialog.asksaveasfilename(title=title, initialfile=default_name,
                                            defaultextension=".docx",
                                            filetypes=[("Word 文档", "*.docx")])

    def _require_result(self):
        if self.data is None or self.result is None:
            messagebox.showinfo("尚未检查", "请先打开文档并完成检查。", parent=self.root)
            return False
        return True

    def export_annotated(self):
        if not self._require_result():
            return
        path = self._save_path("导出标注版", Path(self.filename).stem + "-标注版.docx")
        if not path:
            return
        try:
            output, skipped = docx_io.annotate(self.data, self.result.issues)
            Path(path).write_bytes(output)
            self.status.set(self._summary_text + "；标注版已导出：{}（跳过 {} 处）".format(
                path, skipped))
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)

    def export_corrected(self):
        if not self._require_result():
            return
        path = self._save_path("导出修订版", Path(self.filename).stem + "-修订版.docx")
        if not path:
            return
        try:
            output, applied, skipped = docx_io.apply_corrections(self.data, self.result.issues)
            Path(path).write_bytes(output)
            self.status.set(self._summary_text + "；修订版已导出：{}（应用 {} 处，跳过 {} 处）".format(
                path, applied, skipped))
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)

    def export_report(self):
        if not self._require_result():
            return
        path = filedialog.asksaveasfilename(
            title="导出 HTML 报告", initialfile=Path(self.filename).stem + "-校对报告.html",
            defaultextension=".html", filetypes=[("HTML 文件", "*.html")])
        if not path:
            return
        try:
            Path(path).write_text(render_html_report(self.result), encoding="utf-8")
            self.status.set(self._summary_text + "；HTML 报告已导出：{}".format(path))
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)


def main():
    app = ProofreaderApp()
    app.root.mainloop()


if __name__ == "__main__":
    main()
