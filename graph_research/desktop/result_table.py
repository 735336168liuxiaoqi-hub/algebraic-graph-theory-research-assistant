"""Bounded read-only previews shared by the local and conversation workspaces."""

import csv
from html import escape
from io import StringIO
import json

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout, QWidget

from graph_research.rendering.results import LABELS, display_value
from .i18n import UiText
from .widgets import QComboBox, QLabel, QPushButton, QTableWidget, QTableWidgetItem


MAX_ROWS = 128
MAX_COLUMNS = 32


def _preview(values):
    """Only inspect the visible prefix, even for a very long vector."""
    rows = values[:MAX_ROWS]
    if rows and not all(isinstance(row, list) for row in rows):
        rows = list(enumerate(rows))
    width = max(map(len, rows), default=0)
    return rows, min(width, MAX_COLUMNS), len(values) > MAX_ROWS or width > MAX_COLUMNS


class ResultTable(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._fields = {}
        layout = QVBoxLayout(self)
        actions = QHBoxLayout()
        self.selector = QComboBox()
        self.selector.currentIndexChanged.connect(self.show_table)
        actions.addWidget(self.selector, 1)
        self.copy_button = QPushButton()
        self.copy_button.setToolTip(
            UiText(
                "Ctrl+C 复制选区，未选中时复制当前预览。保留原始精度，列间以制表符分隔。",
                "Ctrl+C copies the selection or the visible preview as tab-separated data at full precision.",
            )
        )
        self.copy_button.clicked.connect(self.copy)
        actions.addWidget(self.copy_button)
        layout.addLayout(actions)

        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setObjectName("muted")
        layout.addWidget(self.note)
        self.table = QTableWidget()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setMaximumSectionSize(420)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.table, 1)
        self._copy_shortcut = QShortcut(QKeySequence.StandardKey.Copy, self.table)
        self._copy_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._copy_shortcut.activated.connect(self.copy)
        self._feedback = QTimer(self)
        self._feedback.setSingleShot(True)
        self._feedback.timeout.connect(self._selection_changed)
        self.set_fields({})

    def set_fields(self, fields: dict[str, list]):
        previous = self.selector.currentData()
        self._fields = fields
        with QSignalBlocker(self.selector):
            self.selector.clear()
            for key in fields:
                if key in LABELS:
                    self.selector.addItem(f"{LABELS[key]}  [{key}]", key)
                else:
                    self.selector.addRawItem(key, key)
            if previous in fields:
                self.selector.setCurrentIndex(self.selector.findData(previous))
        self.selector.setEnabled(bool(fields))
        self.show_table()

    def show_table(self, *_):
        values = self._fields.get(self.selector.currentData(), [])
        rows, columns, truncated = _preview(values)
        with QSignalBlocker(self.table):
            self.table.setUpdatesEnabled(False)
            try:
                # clearContents also removes cells that are absent in a shorter ragged row.
                self.table.clearContents()
                self.table.setRowCount(len(rows))
                self.table.setColumnCount(columns)
                vector = bool(rows) and isinstance(rows[0], tuple)
                self.table.verticalHeader().setVisible(not vector)
                headers = (
                    [UiText("索引", "Index"), UiText("数值", "Value")]
                    if vector
                    else [str(i) for i in range(columns)]
                )
                self.table.setHorizontalHeaderLabels(headers)
                for i, row in enumerate(rows):
                    for j, value in enumerate(row[:columns]):
                        raw = json.dumps(value, ensure_ascii=False)
                        item = QTableWidgetItem(display_value(value), ui=isinstance(value, bool))
                        item.setToolTip(escape(raw))
                        item.setData(Qt.ItemDataRole.UserRole, value if isinstance(value, str) else raw)
                        self.table.setItem(i, j, item)
                self.table.resizeColumnsToContents()
                self.table.scrollToTop()
            finally:
                self.table.setUpdatesEnabled(True)

        if truncated:
            self.note.setText(
                UiText(
                    f"共 {len(values)} 行，预览前 {len(rows)} 行、最多 {columns} 列。完整数据见 JSON。",
                    f"{len(values)} rows. Previewing the first {len(rows)} rows and up to {columns} columns. See JSON for all data.",
                )
            )
        elif not columns:
            self.note.setText(UiText("当前没有可预览的表格数据。", "No tabular data to preview."))
        else:
            self.note.setText(
                UiText(
                    f"{len(rows)} 行 × {columns} 列，悬停查看原始值。",
                    f"{len(rows)} rows × {columns} columns. Hover for the raw value.",
                )
            )
        self.copy_button.setEnabled(bool(columns))
        self._selection_changed()

    def _selection_changed(self):
        self._feedback.stop()
        if self.table.selectionModel().hasSelection():
            self.copy_button.setText(UiText("复制选区", "Copy selection"))
        else:
            self.copy_button.setText(UiText("复制预览", "Copy preview"))

    def copy(self):
        """Keep gaps blank when multiple separate ranges are selected."""
        if not self.table.columnCount():
            return
        selected = {(index.row(), index.column()) for index in self.table.selectedIndexes()}
        if selected:
            rows, columns = zip(*selected)
            row_range = range(min(rows), max(rows) + 1)
            column_range = range(min(columns), max(columns) + 1)
        else:
            row_range = range(self.table.rowCount())
            column_range = range(self.table.columnCount())
        output = StringIO(newline="")
        writer = csv.writer(output, dialect="excel-tab")
        for row in row_range:
            values = []
            for column in column_range:
                item = self.table.item(row, column)
                if item is None or (selected and (row, column) not in selected):
                    values.append("")
                else:
                    values.append(item.data(Qt.ItemDataRole.UserRole))
            writer.writerow(values)
        QApplication.clipboard().setText(output.getvalue().removesuffix("\r\n"))
        self.copy_button.setText(UiText("已复制", "Copied"))
        self._feedback.start(1500)
