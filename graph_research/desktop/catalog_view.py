"""Virtual table for indexed results. Keep selection tied to the result identity."""

from datetime import datetime

from PySide6.QtCore import (
    QAbstractTableModel,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    Qt,
)
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

from .i18n import listen, tr


MODES = {"offline": "本地工具", "api": "科研对话", "mcp": "主agent任务"}
HEADERS = ("成果名称", "课题", "来源", "更新时间", "包大小", "状态", "保留")


def size_text(value):
    if value < 1024:
        return f"{value} B"
    if value < 1024**2:
        return f"{value / 1024:.1f} KiB"
    if value < 1024**3:
        return f"{value / 1024**2:.1f} MiB"
    return f"{value / 1024**3:.2f} GiB"


def result_key(row):
    return row["results_root"], row["id"]


def available(row):
    return (row.get("latest_bundle") or {}).get("availability") == "ready"


SORT_FIELDS = (
    lambda row: row["title"].casefold(),
    lambda row: row["project"].casefold(),
    lambda row: tr(MODES.get(row["mode"], row["mode"])),
    lambda row: row["updated"],
    lambda row: row["bytes"],
    available,
    lambda row: row["pinned"],
)


class CatalogModel(QAbstractTableModel):
    """Format cells on demand without duplicating bundle data in each cell."""

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []
        listen(self.retranslate)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return tr(HEADERS[section])
        return super().headerData(section, orientation, role)

    def retranslate(self):
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, len(HEADERS) - 1)
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(HEADERS) - 1))

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return row
        if role == Qt.ItemDataRole.ToolTipRole:
            archive = (row.get("latest_bundle") or {}).get("archive", "")
            return tr("成果编号：") + row["id"] + "\n" + archive
        if role != Qt.ItemDataRole.DisplayRole:
            return None

        column = index.column()
        if column == 0:
            return row["title"]
        if column == 1:
            return row["project"]
        if column == 2:
            return tr(MODES.get(row["mode"], row["mode"]))
        if column == 3:
            return datetime.fromtimestamp(row["updated"]).strftime("%Y-%m-%d %H:%M")
        if column == 4:
            return size_text(row["bytes"])
        if column == 5:
            return tr("已保存" if available(row) else "文件不可用")
        return tr("是") if row["pinned"] else ""

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class CatalogView(QTableView):
    def __init__(self, parent):
        super().__init__(parent)
        self.setModel(CatalogModel(self))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        header = self.horizontalHeader()
        header.setResizeContentsPrecision(30)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionsClickable(True)
        header.setSortIndicator(3, Qt.SortOrder.DescendingOrder)
        header.setSortIndicatorShown(True)
        self._sources = []
        header.sortIndicatorChanged.connect(self.sort_sources)

    def rowCount(self):
        return self.model().rowCount()

    def selected_rows(self):
        rows = self.model().rows
        return [rows[index.row()] for index in self.selectionModel().selectedRows()]

    def set_sources(self, rows):
        self._sources = [
            (row, " ".join((row["title"], row["project"], row["id"])).casefold())
            for row in rows
            if row["state"] == "ready"
        ]
        header = self.horizontalHeader()
        self.sort_sources(header.sortIndicatorSection(), header.sortIndicatorOrder())

    def sort_sources(self, column, order):
        key = SORT_FIELDS[column]
        self._sources.sort(key=lambda entry: key(entry[0]), reverse=order == Qt.SortOrder.DescendingOrder)

    @property
    def total(self):
        return len(self._sources)

    def apply_filters(self, query, mode, pinned):
        terms = query.casefold().split()
        visible = [
            row
            for row, text in self._sources
            if (not mode or row["mode"] == mode)
            and (not pinned or row["pinned"])
            and all(term in text for term in terms)
        ]
        selected = {result_key(row) for row in self.selected_rows()}
        model = self.model()
        model.replace(visible)
        if not selected:
            return

        # Never let an unrelated result at the old index inherit a cleanup selection.
        selection = QItemSelection()
        for index, row in enumerate(visible):
            if result_key(row) in selected:
                selection.select(model.index(index, 0), model.index(index, len(HEADERS) - 1))
        if not selection.isEmpty():
            self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            current = selection.first().topLeft()
            self.selectionModel().setCurrentIndex(current, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.scrollTo(current)
