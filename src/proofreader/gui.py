"""Tkinter 桌面窗口：所有文档检查在工作线程执行，UI 更新留在主线程。"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from pathlib import Path

from . import docx_io, onnx_macbert, pycorrector_engine
from .checker import check_document
from .llm import LLMConfig
from .review import ACCEPTED, EDITED, PENDING, REJECTED, ReviewState


class ProofreaderApp:
    def __init__(self, root=None):
        self.root = root or tk.Tk()
        self.root.title("文档校对")
        self.root.geometry("1100x650")
        self.root.minsize(800, 450)
        self.data = None
        self.filename = ""
        self._doc_converted = False
        self.result = None
        self.review = None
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
        self.open_button = ttk.Button(actions, text="打开 Word", command=self.open_file)
        self.open_button.pack(side=tk.LEFT, padx=(0, 5))
        self.check_button = ttk.Button(actions, text="开始检查", command=self.start_check,
                                       state=tk.DISABLED)
        self.check_button.pack(side=tk.LEFT, padx=5)
        self.export_annotated_button = ttk.Button(
            actions, text="导出标注版", command=self.export_annotated)
        self.export_annotated_button.pack(side=tk.LEFT, padx=5)
        self.export_corrected_button = ttk.Button(
            actions, text="导出修订版", command=self.export_corrected)
        self.export_corrected_button.pack(side=tk.LEFT, padx=5)

        review_actions = ttk.Frame(outer)
        review_actions.pack(fill=tk.X, pady=(0, 6))
        for label, command in (("接受", self.accept_selected),
                               ("拒绝", self.reject_selected),
                               ("编辑建议", self.edit_selected),
                               ("撤销", self.undo_review),
                               ("全部接受", self.accept_all),
                               ("全部拒绝", self.reject_all)):
            ttk.Button(review_actions, text=label, command=command).pack(
                side=tk.LEFT, padx=(0, 5))

        settings = ttk.LabelFrame(outer, text="检查引擎（可组合）", padding=6)
        settings.pack(fill=tk.X, pady=(0, 6))
        self.rules_enabled = tk.BooleanVar(value=True)
        ttk.Checkbutton(settings, text="规则引擎（离线，默认）",
                        variable=self.rules_enabled).grid(
            row=0, column=0, sticky=tk.W, padx=4)
        self.macbert_enabled = tk.BooleanVar(value=False)
        self.macbert_check = ttk.Checkbutton(
            settings, text="MacBERT 本地模型（可选）",
            variable=self.macbert_enabled)
        self.macbert_check.grid(row=0, column=1, sticky=tk.W, padx=4)
        self.macbert_status = ttk.Label(settings, text="")
        self.macbert_status.grid(row=0, column=2, sticky=tk.W, padx=(0, 8))
        self.llm_enabled = tk.BooleanVar(value=False)
        ttk.Checkbutton(settings, text="大模型引擎（结合上下文，推荐）",
                        variable=self.llm_enabled,
                        command=self._update_llm_state).grid(
            row=0, column=3, sticky=tk.W, padx=4)
        ttk.Label(settings, text="接口地址").grid(row=1, column=0, padx=(4, 2))
        self.llm_url = ttk.Entry(settings, width=30)
        self.llm_url.insert(0, "https://api.openai.com/v1")
        self.llm_url.grid(row=1, column=1, sticky=tk.EW, padx=2)
        ttk.Label(settings, text="模型").grid(row=1, column=2, padx=(8, 2))
        self.llm_model = ttk.Entry(settings, width=18)
        self.llm_model.grid(row=1, column=3, sticky=tk.EW, padx=2)
        ttk.Label(settings, text="API Key").grid(row=1, column=4, padx=(8, 2))
        self.llm_key = ttk.Entry(settings, width=24, show="•")
        self.llm_key.grid(row=1, column=5, sticky=tk.EW, padx=2)
        for column in (1, 3, 5):
            settings.columnconfigure(column, weight=1)
        detected_models = onnx_macbert.model_dirs()
        if detected_models:
            if onnx_macbert.available():
                if len(detected_models) == 2:
                    self.macbert_check.configure(text="MacBERT 双模型共识（INT8，可选）")
                    self.macbert_status.configure(text="已检测到两模型，共识模式")
                else:
                    self.macbert_check.configure(text="MacBERT 本地模型包（INT8，可选）")
                    self.macbert_status.configure(text="已检测到单模型，单模型模式")
            elif pycorrector_engine.available():
                self.macbert_check.configure(text="MacBERT 本地模型（pycorrector，可选）")
                self.macbert_status.configure(text="模型包缺少运行时，回退到 pycorrector")
            else:
                self.macbert_check.configure(state=tk.DISABLED)
                self.macbert_status.configure(text="已检测到模型包，但缺少运行时且未安装 pycorrector")
        elif pycorrector_engine.available():
            self.macbert_check.configure(text="MacBERT 本地模型（pycorrector，可选）")
            self.macbert_status.configure(text="未检测到独立模型包，使用 pycorrector")
        else:
            self.macbert_check.configure(state=tk.DISABLED)
            self.macbert_status.configure(text="未检测到模型包或 pycorrector")
        self._update_llm_state()

        self.file_label = ttk.Label(outer, text="尚未打开文档", anchor=tk.W)
        self.file_label.pack(fill=tk.X, pady=(0, 5))
        columns = ("location", "type", "severity", "original", "suggestion", "reason", "status")
        self.table = ttk.Treeview(outer, columns=columns, show="headings", selectmode="browse")
        titles = {"location": "位置", "type": "类型", "severity": "严重程度",
                  "original": "原文", "suggestion": "建议", "reason": "理由",
                  "status": "状态"}
        widths = {"location": 120, "type": 90, "severity": 70,
                  "original": 145, "suggestion": 145, "reason": 280,
                  "status": 75}
        for column in columns:
            self.table.heading(column, text=titles[column])
            self.table.column(column, width=widths[column], minwidth=60,
                              stretch=column == "reason")
        scrollbar = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        self.table.tag_configure("accepted", background="#d9ead3")
        self.table.tag_configure("rejected", background="#e6e6e6", foreground="#666666")
        self.table.tag_configure("edited", background="#d9eaf7")
        self.table.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.status = tk.StringVar(value="就绪")
        self.root.bind_all("<KeyPress-a>", self._shortcut_accept)
        self.root.bind_all("<KeyPress-A>", self._shortcut_accept)
        self.root.bind_all("<KeyPress-r>", self._shortcut_reject)
        self.root.bind_all("<KeyPress-R>", self._shortcut_reject)
        ttk.Label(self.root, textvariable=self.status, relief=tk.SUNKEN,
                  anchor=tk.W, padding=(6, 3)).pack(side=tk.BOTTOM, fill=tk.X)

    def open_file(self):
        path = filedialog.askopenfilename(title="选择 Word 文档",
                                          filetypes=[("Word 文档", "*.docx *.doc"),
                                                     ("所有文件", "*.*")])
        if path:
            try:
                self.load_document(path)
            except Exception as exc:
                messagebox.showerror("无法打开文档", str(exc), parent=self.root)

    def load_document(self, path):
        path = Path(path)
        source_data = path.read_bytes()
        converted = source_data.startswith(b"\xd0\xcf\x11\xe0")
        data = docx_io.convert_to_docx(source_data)
        paragraphs = docx_io.read_paragraphs(data)
        self.data = data
        self.filename = path.name
        self._doc_converted = converted
        self.result = None
        self.review = None
        self.file_label.configure(text=str(path))
        self.check_button.configure(state=tk.NORMAL)
        self._clear_table()
        notice = "；旧版 .doc 已转为仅含文本的 .docx" if converted else ""
        self.status.set("已加载：{} 段，{} 字{}；尚未检查".format(
            len(paragraphs), sum(len(p.text) for p in paragraphs), notice))

    def _update_llm_state(self):
        state = tk.NORMAL if self.llm_enabled.get() else tk.DISABLED
        for widget in (self.llm_url, self.llm_model, self.llm_key):
            widget.configure(state=state)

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
        use_rules = bool(self.rules_enabled.get())
        use_macbert = bool(self.macbert_enabled.get())
        use_llm = bool(self.llm_enabled.get())
        if not (use_rules or use_macbert or use_llm):
            messagebox.showerror("未选择引擎", "请至少选择一个检查引擎。",
                                 parent=self.root)
            return
        try:
            config = self._llm_config()
        except Exception as exc:
            messagebox.showerror("配置错误", str(exc), parent=self.root)
            return
        data, filename = self.data, self.filename
        self._busy = True
        for button in (self.check_button, self.open_button,
                       self.export_annotated_button,
                       self.export_corrected_button):
            button.configure(state=tk.DISABLED)
        self.status.set("正在后台检查，请稍候……")

        def worker():
            try:
                result = check_document(data, filename=filename,
                                        llm_config=config, use_macbert=use_macbert,
                                        use_rules=use_rules)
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
                for button in (self.open_button, self.export_annotated_button,
                               self.export_corrected_button):
                    button.configure(state=tk.NORMAL)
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
        self.review = ReviewState(result.issues)
        for index, issue in enumerate(result.issues):
            self.table.insert("", tk.END, iid=str(index), values=(issue.location, issue.type,
                              issue.severity, issue.original, issue.suggestion,
                              issue.reason, PENDING))
        summary = result.summary()
        self._summary_text = "检查完成：{} 段 / {} 字 / {} 个问题 / {} 个跳过；引擎：{}".format(
            summary["paragraphs"], summary["chars"], summary["issues"], skipped,
            "、".join(result.engines))
        if self._doc_converted:
            self._summary_text += "；输入 .doc 已转换为仅含文本的 .docx"
        self._update_review_status()

    def _selected_index(self):
        if self.review is None:
            return None
        selected = self.table.selection()
        if not selected:
            messagebox.showinfo("未选择问题", "请先在问题表格中选择一行。", parent=self.root)
            return None
        return int(selected[0])

    def _refresh_review_row(self, index):
        issue = self.review.issues[index]
        self.table.item(str(index), values=(issue.location, issue.type, issue.severity,
                         issue.original, issue.suggestion, issue.reason,
                         self.review.status(index)),
                         tags={ACCEPTED: "accepted", REJECTED: "rejected",
                               EDITED: "edited"}.get(self.review.status(index), ()))

    def _update_review_status(self):
        if self.review is None:
            self.status.set(self._summary_text)
            return
        counts = self.review.counts()
        self.status.set(self._summary_text + "；待处理 {} / 已接受 {} / 已拒绝 {} / 已编辑 {}".format(
            counts[PENDING], counts[ACCEPTED], counts[REJECTED], counts[EDITED]))

    def _apply_selected_status(self, status):
        index = self._selected_index()
        if index is None:
            return
        self.review.set_status(index, status)
        self._refresh_review_row(index)
        self._update_review_status()

    def accept_selected(self):
        self._apply_selected_status(ACCEPTED)

    def reject_selected(self):
        self._apply_selected_status(REJECTED)

    def edit_selected(self):
        index = self._selected_index()
        if index is None:
            return
        issue = self.review.issues[index]
        suggestion = simpledialog.askstring("编辑建议", "修改建议文本（留空将直接拒绝该问题）：",
                                            initialvalue=issue.suggestion, parent=self.root)
        if suggestion is None:
            return
        self.review.edit(index, suggestion)
        self._refresh_review_row(index)
        self._update_review_status()
        if not suggestion:
            messagebox.showinfo("已拒绝", "建议为空，已将该问题标记为已拒绝。", parent=self.root)

    def undo_review(self):
        if self.review is None or not self.review.undo():
            messagebox.showinfo("无法撤销", "没有可撤销的复核操作。", parent=self.root)
            return
        for index in range(len(self.review.issues)):
            self._refresh_review_row(index)
        self._update_review_status()

    def accept_all(self):
        if self.review is None:
            return
        self.review.accept_all()
        for index in range(len(self.review.issues)):
            self._refresh_review_row(index)
        self._update_review_status()

    def reject_all(self):
        if self.review is None:
            return
        self.review.reject_all()
        for index in range(len(self.review.issues)):
            self._refresh_review_row(index)
        self._update_review_status()

    def _shortcut_allowed(self):
        widget = self.root.focus_get()
        while widget is not None:
            if widget.winfo_class() in ("Entry", "TEntry", "Text", "Spinbox", "TSpinbox",
                                         "Combobox", "TCombobox"):
                return False
            widget = getattr(widget, "master", None)
        return True

    def _shortcut_accept(self, _event):
        if self._shortcut_allowed():
            self.accept_selected()
            return "break"

    def _shortcut_reject(self, _event):
        if self._shortcut_allowed():
            self.reject_selected()
            return "break"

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
            output, skipped = docx_io.annotate(self.data, self.review.annotated_issues())
            Path(path).write_bytes(output)
            self._update_review_status()
            self.status.set(self.status.get() + "；标注版已导出：{}（跳过 {} 处）".format(
                path, skipped))
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)

    def export_corrected(self):
        if not self._require_result():
            return
        path = self._save_path("导出修订版", Path(self.filename).stem + "-修订版.docx")
        if not path:
            return
        auto_accept = bool(self.review.issues) and self.review.counts()[PENDING] == len(self.review.issues)
        if auto_accept and not messagebox.askyesno(
                "确认导出", "所有问题仍待处理。是否按全部接受导出修订版？",
                parent=self.root):
            return
        try:
            issues = ([issue for issue in self.review.issues
                       if issue.applicable and issue.type != "一致性"]
                      if auto_accept else self.review.corrected_issues())
            output, applied, skipped = docx_io.apply_corrections(self.data, issues)
            Path(path).write_bytes(output)
            self._update_review_status()
            self.status.set(self.status.get() + "；修订版已导出：{}（应用 {} 处，跳过 {} 处）".format(
                path, applied, skipped))
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)



def main():
    app = ProofreaderApp()
    app.root.mainloop()


if __name__ == "__main__":
    main()
