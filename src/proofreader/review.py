"""独立于 Tk 的逐条复核状态机。"""
from __future__ import annotations

from collections import Counter

PENDING = "待处理"
ACCEPTED = "已接受"
REJECTED = "已拒绝"
EDITED = "已编辑"
STATUSES = (PENDING, ACCEPTED, REJECTED, EDITED)


class ReviewState:
    """管理一组问题的复核状态、建议文本和可连续撤销的历史。"""

    def __init__(self, issues):
        self.issues = list(issues)
        self._states = [PENDING] * len(self.issues)
        self._history = []

    def _index(self, index):
        if not 0 <= index < len(self.issues):
            raise IndexError(index)

    def _remember(self):
        self._history.append((list(self._states),
                              [issue.suggestion for issue in self.issues]))

    def status(self, index):
        self._index(index)
        return self._states[index]

    def set_status(self, index, status):
        self._index(index)
        if status not in STATUSES:
            raise ValueError("未知复核状态：{}".format(status))
        self._remember()
        self._states[index] = status

    def accept(self, index):
        self.set_status(index, ACCEPTED)

    def reject(self, index):
        self.set_status(index, REJECTED)

    def edit(self, index, suggestion):
        self._index(index)
        self._remember()
        self.issues[index].suggestion = suggestion
        if not suggestion:
            self._states[index] = REJECTED
        else:
            self._states[index] = EDITED

    def accept_all(self):
        self._remember()
        self._states = [ACCEPTED] * len(self.issues)

    def reject_all(self):
        self._remember()
        self._states = [REJECTED] * len(self.issues)

    def undo(self):
        if not self._history:
            return False
        self._states, suggestions = self._history.pop()
        for issue, suggestion in zip(self.issues, suggestions):
            issue.suggestion = suggestion
        return True

    def counts(self):
        counts = Counter(self._states)
        return {status: counts.get(status, 0) for status in STATUSES}

    def corrected_issues(self):
        """修订版仅应用接受/编辑且有有效替换文本的问题。"""
        return [issue for i, issue in enumerate(self.issues)
                if self._states[i] in (ACCEPTED, EDITED) and issue.applicable
                and issue.type != "一致性"]

    def annotated_issues(self):
        """标注版包含待处理、接受、编辑的问题，不包含拒绝项。"""
        return [issue for i, issue in enumerate(self.issues)
                if self._states[i] != REJECTED]
