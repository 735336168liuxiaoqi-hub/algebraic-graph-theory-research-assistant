"""Render research conversation snapshots while retaining unchanged answer widgets."""

import copy
import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from graph_research.rendering.results import TITLES
from .i18n import UiText, tr
from .research_view import AnswerView
from .widgets import QPushButton, QToolButton, label


STATUSES = {
    "recovery_required": "等待确认是否重算",
    "manual_development_required": "需要独立开发",
    "awaiting_clarification": "等待补充需求",
    "awaiting_approval": "等待开发审批",
    "awaiting_plan": "等待查看任务计划",
    "running": "正在处理",
    "research_complete": "科研实验流程已完成",
    "research_partial": "科研实验保留部分结果",
    "tool_results_available": "计算完成",
    "model_analysis_only": "分析完成 · 未执行计算",
    "cancelled": "已停止",
    "execution_error": "执行中断 · 可手动继续",
    "extension_rejected": "已拒绝开发",
    "extension_ready": "实验扩展已就绪",
    "budget_exhausted": "达到本轮调用上限",
    "approval_or_budget_required": "需要重新评估或补充预算",
    "assessment_failed": "评估未通过",
    "extension_failed": "扩展未通过验证",
    "awaiting_assessment": "需要先评估",
}


def _research_summary(research):
    outcomes = {
        "completed": ("已完成", "Completed"),
        "partial": ("部分结果", "Partial results"),
        "in_progress": ("处理中", "In progress"),
    }
    outcome = outcomes[research["outcome"]]
    coverage = (
        ("完整", "Complete")
        if research["enumeration_complete"]
        else ("尚未形成完整遍历", "Complete enumeration not established")
    )
    count = len(research["independent_witnesses"])
    return UiText(
        f"科研实验：{outcome[0]} · 遍历覆盖：{coverage[0]} · 独立复核样例：{count}",
        f"Research experiment: {outcome[1]} · Coverage: {coverage[1]} · Independently checked examples: {count}",
    )


def _source_button(source):
    index = source["observation"]
    tool = source.get("tool", "")
    refs = "；".join(f"{ref['id']} 第{ref['version']}版" for ref in source.get("research_refs", []))
    title = f"查看依据 · 计算 {index + 1} · {TITLES.get(tool, tool)}"
    button = QPushButton(title + (" · " + refs if refs else ""))
    path = json.dumps(source.get("path", []), ensure_ascii=False)
    scope = json.dumps(source.get("scope", {}), ensure_ascii=False)
    button.setToolTip(
        UiText(
            f"字段路径：{path}\n计算条件：{scope}\n这里只核验来源和字段值，不核验文字推论。",
            f"Field path: {path}\nConditions: {scope}\nOnly source and field values are checked, not textual deductions.",
        )
    )
    return button


class ConversationTranscript(QWidget):
    """A turn's widgets are rebuilt only if its displayed fields or records change."""

    observation_requested = Signal(object)
    brief_requested = Signal(object)
    copy_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.column = QVBoxLayout(self)
        self.column.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._keys = []
        self._observations = []
        self._session = None

    def render(self, session, turns, observations):
        # Inputs are isolated snapshots from ConversationWorker or restore_view.
        # Result buttons resolve by index against the latest snapshot, including
        # citations to earlier turns. Copy the payload only when it is opened.
        self._observations = observations
        changed_session = session != self._session
        self._session = session
        keys = [self._view_key(turn) for turn in turns]
        first = 0
        if not changed_session:
            for old_key, key in zip(self._keys, keys):
                if old_key != key:
                    break
                first += 1
            if first == len(keys) == len(self._keys):
                return False

        self._keys = keys
        while self.column.count() > first:
            widget = self.column.takeAt(first).widget()
            widget.hide()
            widget.deleteLater()
        if not turns:
            self.column.addWidget(label("有什么想研究的问题？", "sectionTitle"))
            self.column.addWidget(label("例如：计算路径图 P₅ 的直径和邻接谱。", "muted"))
        for turn in turns[first:]:
            self.column.addWidget(self._turn(turn))
        return True

    def _view_key(self, turn):
        start = turn.get("observation_start", 0)
        end = turn.get("observation_end", len(self._observations))
        # Usage counters and timestamps can change without affecting the transcript.
        fields = (
            "number",
            "user_request",
            "answer",
            "status",
            "plan",
            "research",
            "claims",
            "development_brief",
        )
        # Scientific results can be large. Only the title, success flag and
        # argument tooltip are displayed here. The payload is read on click.
        records = tuple(
            (record.get("tool"), record.get("operation"), record.get("ok"), record.get("arguments"))
            for record in self._observations[start:end]
        )
        return tuple(turn.get(key) for key in fields), start, records

    def _turn(self, turn):
        block = QWidget()
        layout = QVBoxLayout(block)
        layout.setContentsMargins(0, 0, 0, 0)
        user = QFrame()
        user.setObjectName("metric")
        row = QVBoxLayout(user)
        row.addWidget(label(f"你 · 第{turn['number']}轮", "muted"))
        request = label(turn["user_request"], raw=True)
        request.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(request)
        layout.addWidget(user)

        plan = turn.get("plan")
        if plan and plan["status"] != "awaiting_review":
            from graph_research.assistant.planning import plan_text

            details = label(
                UiText("任务计划\n" + plan_text(plan), "Task plan\n" + plan_text(plan, language="en"))
            )
            details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(details)
        if turn.get("research"):
            layout.addWidget(label(_research_summary(turn["research"]), "muted"))
        start = turn.get("observation_start", 0)
        end = turn.get("observation_end", len(self._observations))
        for index in range(*slice(start, end).indices(len(self._observations))):
            layout.addWidget(self._observation(index))
        layout.addWidget(self._answer(turn))
        return block

    def _show_record(self, index):
        self.observation_requested.emit(copy.deepcopy(self._observations[index]))

    def _observation(self, index):
        record = self._observations[index]
        prefix = "✓ " if record.get("ok") else "• "
        if "tool" not in record:
            actions = {"assess": "评估现有工具联动", "extend": "实验扩展验证"}
            return label(prefix + actions.get(record.get("operation"), "工作流步骤"), "muted")
        title = TITLES.get(record["tool"], record["tool"])
        button = QPushButton(prefix + title + "  → 查看结果")
        button.setRawToolTip(json.dumps(record.get("arguments", {}), ensure_ascii=False))
        button.clicked.connect(lambda: self._show_record(index))
        return button

    def _answer(self, turn):
        panel = QFrame()
        panel.setObjectName("panel")
        column = QVBoxLayout(panel)
        header = QHBoxLayout()
        status = turn.get("status", "")
        header.addWidget(label("科研助手 · " + STATUSES.get(status, status), "muted"), 1)
        answer = turn.get("answer")
        if answer:
            copy_button = QToolButton()
            copy_button.setText("复制原文")
            copy_button.setToolTip("复制完整回答，保留公式与 Markdown")
            copy_button.clicked.connect(lambda: self.copy_requested.emit(answer))
            header.addWidget(copy_button)
        column.addLayout(header)
        column.addWidget(AnswerView(answer or tr("正在分析需求与选择工具……")))
        for claim in turn.get("claims", []):
            from graph_research.assistant.claims import claim_text

            column.addWidget(label(claim_text(claim), "muted", raw=True))
            for source in claim.get("sources", []):
                index = source.get("observation")
                if (
                    not source.get("verified_execution")
                    or type(index) is not int
                    or not 0 <= index < len(self._observations)
                ):
                    continue
                button = _source_button(source)
                button.clicked.connect(lambda checked=False, i=index: self._show_record(i))
                column.addWidget(button)
        brief = turn.get("development_brief")
        if brief:
            button = QPushButton("保存独立开发说明")
            button.clicked.connect(lambda: self.brief_requested.emit(copy.deepcopy(brief)))
            column.addWidget(button)
        return panel
