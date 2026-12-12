"""Schema-driven fields and synchronized, per-tool parameter drafts."""

import copy
from dataclasses import dataclass
import json

import jsonschema
from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget
from shiboken6 import isValid

from graph_research.assistant.offline import _strict_json, parse_parameter
from graph_research.tools.input_guides import compact
from .i18n import UiText, listen
from .localization import parameter_title, option_presentation
from .widgets import (
    QCheckBox,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
    QTabWidget,
    QToolButton,
    label,
    scroll_panel,
)


class JsonTextEdit(QPlainTextEdit):
    """Escape Unicode separators that QTextDocument otherwise normalizes in labels."""

    _escapes = {ord(char): f"\\u{ord(char):04x}" for char in "\u00a0\u2028\u2029"}

    def setPlainText(self, text):
        super().setPlainText(text.translate(self._escapes))

    def insertFromMimeData(self, source):
        self.insertPlainText(source.text().translate(self._escapes))


class ParameterField(QWidget):
    def __init__(self, name, schema, guide, required, definition=None):
        super().__init__()
        self.name = name
        self.schema = schema
        self.required = required
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        definition = definition or {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 3, 0, 7)
        layout.setSpacing(4)
        row = QHBoxLayout()
        self.enabled = QCheckBox()
        self.enabled.setChecked(required or "default" in schema)
        self.enabled.setEnabled(not required)
        row.addWidget(self.enabled)
        row.addWidget(
            label(parameter_title(definition, name) + " · " + name + ("  必填" if required else "  可选")),
            1,
        )
        layout.addLayout(row)
        if "enum" in schema:
            self.editor = QComboBox()
            for value in schema["enum"]:
                title, hint = option_presentation(definition, name, value)
                self.editor.addItem(title + " · " + str(value) if title != str(value) else title, value)
                self.editor.setItemData(self.editor.count() - 1, hint, Qt.ItemDataRole.ToolTipRole)
        elif schema.get("type") == "boolean":
            self.editor = QComboBox()
            self.editor.addItem("否", False)
            self.editor.addItem("是", True)
        elif schema.get("type") in ("array", "object"):
            self.editor = JsonTextEdit()
            self.editor.setMaximumHeight(95)
            self.editor.setMinimumHeight(65)
            self.editor.setPlaceholderText(guide.get("input_example") or "请填写JSON数据")
        else:
            self.editor = QLineEdit()
            self.editor.setMaxLength(100000)
            self.editor.setPlaceholderText("例如：" + str(guide.get("input_example") or ""))
        if schema.get("type") == "boolean":
            for index, prefix in enumerate(("关闭：", "启用：")):
                self.editor.setItemData(
                    index, prefix + schema.get("description", "此选项"), Qt.ItemDataRole.ToolTipRole
                )
        if isinstance(self.editor, QComboBox):
            self.editor.view().setMouseTracking(True)
            self.editor.currentIndexChanged.connect(
                lambda index: self.editor.setToolTip(
                    self.editor.itemData(index, Qt.ItemDataRole.ToolTipRole) or ""
                )
            )
            self.editor.setToolTip(
                self.editor.itemData(self.editor.currentIndex(), Qt.ItemDataRole.ToolTipRole) or ""
            )
        else:
            self.editor.setToolTip(schema.get("description", ""))
        layout.addWidget(self.editor)
        description = schema.get("description", "") + "\n" + guide["format"] + "\n" + guide["omission"]
        example = guide.get("input_example")
        if example is not None:
            description += "\n输入例子：" + example
        brief = schema.get("description", "").split("。")[0][:105]
        layout.addWidget(label(brief, "muted"))
        self.help = label(description, "muted")
        self.help.hide()
        self.help_toggle = QToolButton()
        self.help_toggle.setText(UiText("说明与示例", "Help"))
        self.help_toggle.setCheckable(True)
        self.help_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.help_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.help_toggle.toggled.connect(
            lambda checked: self.help_toggle.setArrowType(
                Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow
            )
        )
        self.help_toggle.toggled.connect(self.help.setVisible)
        row.addWidget(self.help_toggle)
        layout.addWidget(self.help)
        self.enabled.toggled.connect(self.editor.setEnabled)
        self.editor.setEnabled(self.enabled.isChecked())
        if "default" in schema:
            self.set_value(schema["default"])
        self.help_toggle.toggled.connect(self._reflow)
        listen(self._reflow)
        QTimer.singleShot(0, self._reflow)

    def _reflow(self, *_):
        """Let the scroll area grow fields when translated help wraps to more lines."""
        if not isValid(self):
            return
        layout = self.layout()
        layout.invalidate()
        needed = max(layout.minimumSize().height(), layout.heightForWidth(max(100, self.width())))
        if needed >= 0 and needed != self.minimumHeight():
            self.setMinimumHeight(needed)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._reflow()

    def set_value(self, value):
        self.enabled.setChecked(True)
        if isinstance(self.editor, QComboBox):
            for i in range(self.editor.count()):
                if type(self.editor.itemData(i)) is type(value) and self.editor.itemData(i) == value:
                    self.editor.setCurrentIndex(i)
                    return
            raise ValueError("参数" + self.name + "不在选项中")
        text = compact(value)
        if (
            isinstance(value, str)
            and value.strip()
            and value == value.strip()
            and len(value.splitlines()) == 1
        ):
            try:
                if parse_parameter(value, self.schema) == value:
                    text = value
            except ValueError:
                pass
        if isinstance(self.editor, QPlainTextEdit):
            self.editor.setPlainText(text)
        else:
            self.editor.setText(text)

    def read(self):
        if isinstance(self.editor, QComboBox):
            return copy.deepcopy(self.editor.currentData())
        text = self.editor.toPlainText() if isinstance(self.editor, QPlainTextEdit) else self.editor.text()
        if not text.strip():
            raise ValueError("请填写参数 " + self.name)
        try:
            return parse_parameter(text, self.schema)
        except ValueError as error:
            raise ValueError(f"{self.name} · {error}") from error

    def snapshot(self):
        value = (
            self.editor.currentData()
            if isinstance(self.editor, QComboBox)
            else self.editor.toPlainText()
            if isinstance(self.editor, QPlainTextEdit)
            else self.editor.text()
        )
        return {"enabled": self.enabled.isChecked(), "value": value}

    def restore(self, state):
        if isinstance(self.editor, QComboBox):
            self.set_value(state["value"])
        elif isinstance(self.editor, QPlainTextEdit):
            self.editor.setPlainText(state["value"])
        else:
            self.editor.setText(state["value"])
        self.enabled.setChecked(state["enabled"])


@dataclass
class ToolDraft:
    fields: dict
    json_text: str
    json_pending: bool
    tab: int
    bindings: dict
    schema: dict
    scroll_position: int


class ParameterEditor(QTabWidget):
    """Keep incomplete textual edits independent of the last usable form."""

    notice = Signal(object)
    form_loaded = Signal(object)

    def __init__(self):
        super().__init__()
        self.fields = {}
        self._json_pending = False
        self.form = QWidget()
        self.form_layout = QVBoxLayout(self.form)
        self.form_layout.setContentsMargins(8, 8, 10, 8)
        self.scroll = scroll_panel(self.form)
        self.addTab(self.scroll, "参数填写")
        self.json_editor = JsonTextEdit()
        self.json_editor.setObjectName("json")
        self.json_editor.setPlaceholderText("完整参数JSON")
        self.addTab(self.json_editor, "完整JSON")
        self.json_editor.textChanged.connect(self._edited)
        self.currentChanged.connect(self._switch_tab)

    def _edited(self):
        if not self._json_pending:
            self.notice.emit(None)
        self._json_pending = True

    def draft(self, bindings):
        return ToolDraft(
            {name: field.snapshot() for name, field in self.fields.items()},
            self.json_editor.toPlainText(),
            self._json_pending,
            self.currentIndex(),
            copy.deepcopy(bindings),
            self.schema,
            self.scroll.verticalScrollBar().value(),
        )

    def load(self, definition, guide, draft=None):
        self.schema = definition["parameters"]
        while self.form_layout.count():
            widget = self.form_layout.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        self.fields = {}
        guides = {entry["name"]: entry for entry in guide["fields"]}
        required = self.schema.get("required", [])
        for name, schema in self.schema["properties"].items():
            field = ParameterField(name, schema, guides[name], name in required, definition)
            self.form_layout.addWidget(field)
            self.fields[name] = field
        self.form_layout.addStretch()
        self.defaults = {key: field.snapshot() for key, field in self.fields.items()}
        if draft is not None:
            for key, state in draft.fields.items():
                self.fields[key].restore(state)
        with QSignalBlocker(self):
            self.setCurrentIndex(draft.tab if draft else 0)
        self._set_json(draft.json_text if draft else "{}")
        self._json_pending = bool(draft and draft.json_pending)
        self.notice.emit(None)
        bar = self.scroll.verticalScrollBar()
        bar.setValue(0)
        if draft and draft.scroll_position:
            fields = self.fields

            def restore_position():
                if isValid(self) and fields is self.fields:
                    bar.setValue(draft.scroll_position)

            QTimer.singleShot(0, restore_position)
        if draft and self._json_pending and not draft.tab:
            self._warn_pending()
        elif draft and draft.tab and not draft.json_pending and not draft.json_text:
            self._warn_incomplete()

    def _set_json(self, text):
        with QSignalBlocker(self.json_editor):
            self.json_editor.setPlainText(text)
        self._json_pending = False

    def _read_form(self, *, focus_errors=False):
        arguments = {}
        for name, field in self.fields.items():
            if not field.enabled.isChecked():
                continue
            try:
                arguments[name] = field.read()
            except ValueError:
                if focus_errors:
                    self.focus_field(name)
                raise
        return arguments

    def focus_field(self, name):
        if name in self.fields and self.currentIndex() == 0:
            field = self.fields[name]
            self.scroll.ensureWidgetVisible(field)
            field.editor.setFocus()

    def read_json(self):
        text = self.json_editor.toPlainText()
        if len(text) > 100000:
            raise ValueError("输入参数超过100000字符")
        return _strict_json(text)

    def collect(self):
        raw = self.currentIndex() == 1
        arguments = self.read_json() if raw else self._read_form(focus_errors=True)
        try:
            jsonschema.validate(arguments, self.schema)
        except jsonschema.ValidationError as error:
            if error.absolute_path:
                self.focus_field(error.absolute_path[0])
            raise
        if len(json.dumps(arguments, allow_nan=False)) > 100000:
            raise ValueError("输入参数过长")
        return arguments

    def _apply_fields(self, arguments, *, include_defaults):
        # Restore fields in place so that toggling examples does not recreate Qt controls.
        for name, field in self.fields.items():
            if name in arguments:
                field.set_value(arguments[name])
            else:
                field.restore(self.defaults[name])
                if not include_defaults and not field.required:
                    field.enabled.setChecked(False)

    def fill(self, arguments, *, include_defaults=True):
        jsonschema.validate(arguments, self.schema)
        self._apply_fields(arguments, include_defaults=include_defaults)
        self._set_json(json.dumps(arguments, ensure_ascii=False, indent=2, allow_nan=False))
        with QSignalBlocker(self):
            self.setCurrentIndex(0)
        self.scroll.verticalScrollBar().setValue(0)
        self.notice.emit(None)

    def reset(self):
        self._apply_fields({}, include_defaults=True)
        self._set_json("{}")
        with QSignalBlocker(self):
            self.setCurrentIndex(0)
        self.scroll.verticalScrollBar().setValue(0)
        self.notice.emit(None)

    def prepare_graph_edit(self):
        # A graph patch may supply missing required fields (e.g. the second graph).
        if self.currentIndex() != 1:
            return
        raw = self.read_json()
        if not isinstance(raw, dict) or set(raw) - self.fields.keys():
            raise ValueError("完整JSON不是本工具的参数对象。")
        for key, value in raw.items():
            jsonschema.validate(value, self.schema["properties"][key])
        self._apply_fields(raw, include_defaults=False)

    def finish_graph_edit(self):
        if self.currentIndex() == 1:
            self._json_pending = False
            self.setCurrentIndex(0)
            self.notice.emit(None)

    def _warn_pending(self):
        self.notice.emit(
            UiText(
                "JSON 草稿尚未同步，当前按表单计算。切回 JSON 可继续编辑。",
                "JSON draft kept separately. This tab runs the form. Open JSON to edit the draft.",
            )
        )

    def _warn_incomplete(self):
        self.notice.emit(
            UiText(
                "表单有未完成的字段。请返回表单补全，或在这里输入完整 JSON。",
                "Incomplete form. Finish it on the other tab, or enter a complete JSON object here.",
            )
        )

    def _switch_tab(self, index):
        self.notice.emit(None)
        if index == 1:
            if self._json_pending:
                return
            try:
                arguments = self._read_form()
            except ValueError:
                # Never run a previous example when the active form cannot be serialized.
                self._set_json("")
                self._warn_incomplete()
                return
            self._set_json(json.dumps(arguments, ensure_ascii=False, indent=2, allow_nan=False))
        elif self._json_pending:
            try:
                arguments = self.read_json()
                jsonschema.validate(arguments, self.schema)
                if not isinstance(arguments, dict) or set(arguments) - self.fields.keys():
                    raise ValueError("完整JSON不是本工具的参数对象。")
                if len(json.dumps(arguments, allow_nan=False)) > 100000:
                    raise ValueError("输入参数过长")
            except (ValueError, jsonschema.ValidationError):
                self._warn_pending()
                return
            self._apply_fields(arguments, include_defaults=False)
            self._json_pending = False
            self.form_loaded.emit(arguments)
