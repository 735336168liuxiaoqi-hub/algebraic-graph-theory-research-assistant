"""Search and navigate the local tool catalog without mutating tool definitions."""

from html import escape

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QFrame, QListWidget, QVBoxLayout

from graph_research.rendering.results import TITLES
from .english import SUMMARIES, TOOL_TITLES
from .graph_actions import desktop_groups, presentation_title
from .i18n import UiText, translations
from .widgets import QLineEdit, QListWidgetItem, QPushButton, QTreeWidget, QTreeWidgetItem, label


def argument_summary(arguments):
    """Give repeated runs a short, recognizable label without expanding large arrays."""
    keys = ("n", "m", "matrix", "alpha", "kind", "operation", "family", "k", "rank", "source")
    parts = []
    for key in dict.fromkeys((*keys, *arguments)):
        if key not in arguments:
            continue
        value = arguments[key]
        if isinstance(value, (list, dict)):
            parts.append(f"{key}[{len(value)}]")
        elif isinstance(value, str) and len(value) > 24:
            parts.append(f"{key}={value[:23]}…")
        else:
            parts.append(f"{key}={value}")
        if len(parts) == 3:
            break
    return "  ".join(parts)


def _normalize(text):
    return " ".join(text.casefold().replace("_", " ").replace("-", " ").replace("α", "alpha").split())


def _search_terms(definition, title, group):
    name = definition["name"]
    primary = _normalize(" ".join((name, title, TOOL_TITLES.get(name, ""))))
    fields = definition["parameters"].get("properties", {})
    details = [group, definition["description"], SUMMARIES.get(name, ""), *fields]
    for field in fields.values():
        details.extend(map(str, field.get("enum", [])))
    return primary, primary + " " + _normalize(" ".join(details))


class ToolSidebar(QFrame):
    selected = Signal(str)
    preview_requested = Signal(int)
    reuse_requested = Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("sidebar")
        self.setFixedWidth(245)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 12, 14)
        layout.setSpacing(9)
        layout.addWidget(label("工具库", "brand"))
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(UiText("搜索工具或参数  Ctrl+K", "Search tools  Ctrl+K"))
        self.search.setToolTip(
            UiText(
                "可输入中文、英文、工具 ID 或参数名。回车打开首选匹配。",
                "Search by name, ID or parameter. Enter opens the best match.",
            )
        )
        layout.addWidget(self.search)
        self.no_matches = label(
            UiText("没有匹配的工具，试试其他关键词。", "No matching tools. Try another keyword.")
        )
        self.no_matches.hide()
        layout.addWidget(self.no_matches)
        self.tree = QTreeWidget()
        self.tree.setObjectName("tools")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.tree, 1)
        self.items = {}
        self._terms = {}
        self._expanded = None
        self._matches = []
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self._choose_match)
        self._clear = QShortcut(QKeySequence("Esc"), self.search)
        self._clear.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._clear.activated.connect(self.search.clear)

        self.history_title = label("最近计算")
        layout.addWidget(self.history_title)
        self.recent = QListWidget()
        self.recent.setObjectName("recent")
        self.recent.setMaximumHeight(170)
        self.recent.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.recent.currentItemChanged.connect(self._preview)
        self.recent.itemActivated.connect(self._reuse)
        layout.addWidget(self.recent)
        self.reuse = QPushButton(UiText("复用所选参数", "Reuse parameters"))
        self.reuse.setToolTip(
            UiText(
                "双击记录或按回车，将参数填回工具，核对后再计算。",
                "Double-click a run or press Enter to load its inputs for review.",
            )
        )
        self.reuse.clicked.connect(lambda: self._reuse(self.recent.currentItem()))
        layout.addWidget(self.reuse)

    def populate(self, groups):
        with QSignalBlocker(self.tree):
            self.tree.clear()
            self.items.clear()
            self._terms.clear()
            self._expanded = None
            for number, group in enumerate(desktop_groups(groups)):
                category = QTreeWidgetItem([group["name"]])
                category.setFlags(category.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                self.tree.addTopLevelItem(category)
                category.setExpanded(number == 0)
                for definition in group["tools"]:
                    name = definition["name"]
                    doc = definition.get("documentation", {})
                    title = TITLES.get(name, doc.get("title", name))
                    item = QTreeWidgetItem([title], raw=doc.get("coverage") != "reviewed_native")
                    item.setData(0, Qt.ItemDataRole.UserRole, name)
                    item.setToolTip(0, escape(definition["description"]) + "\n" + name)
                    category.addChild(item)
                    self.items[name] = item
                    self._terms[name] = _search_terms(definition, title, group["name"])
        self.filter(self.search.text())

    def filter(self, text):
        query = _normalize(text)
        words = query.split()
        groups = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        if words and self._expanded is None:
            self._expanded = [group.isExpanded() for group in groups]
        hits = []
        with QSignalBlocker(self.tree):
            for name, item in self.items.items():
                primary, terms = self._terms[name]
                matches = all(word in terms for word in words)
                item.setHidden(not matches)
                if words and matches:
                    hits.append((query != _normalize(name), query not in primary, name))
            for i, group in enumerate(groups):
                group.setHidden(not any(not group.child(j).isHidden() for j in range(group.childCount())))
                if words:
                    group.setExpanded(True)
                elif self._expanded is not None:
                    group.setExpanded(self._expanded[i])
            if not words:
                self._expanded = None
        self._matches = [name for _, _, name in sorted(hits, key=lambda hit: hit[:2])]
        self.no_matches.setVisible(bool(words) and not hits)
        if self._matches:
            self.tree.scrollToItem(self.items[self._matches[0]])

    def _selection_changed(self):
        selection = self.tree.selectedItems()
        if selection and (item := selection[0]).parent() is not None:
            self.selected.emit(item.data(0, Qt.ItemDataRole.UserRole))

    def _choose_match(self):
        if self._matches and self.tree.isEnabled():
            self.selected.emit(self._matches[0])
            self.tree.setFocus()

    def select(self, name):
        item = self.items.get(name)
        if item is None:
            return
        if item.isHidden():
            self.search.clear()
        with QSignalBlocker(self.tree):
            self.tree.setCurrentItem(item)
            item.parent().setExpanded(True)
            if self._expanded is not None:
                self._expanded[self.tree.indexOfTopLevelItem(item.parent())] = True
            self.tree.scrollToItem(item)

    def set_history(self, records, registry, *, select_latest=True):
        with QSignalBlocker(self.recent):
            self.recent.clear()
            for index, record in records:
                name = record.get("tool")
                title = presentation_title(record, registry) or TITLES.get(name, str(name))
                arguments = record.get("arguments") or {}
                summary = argument_summary(arguments)
                prefix = f"{index + 1}  " if record.get("ok") else f"{index + 1}  !  "
                suffix = "\n" + summary if summary else ""
                # Only the tool title is translatable. User labels must stay exact.
                english = translations().get(title, TOOL_TITLES.get(name, title))
                item = QListWidgetItem(UiText(prefix + title + suffix, prefix + english + suffix))
                item.setData(Qt.ItemDataRole.UserRole, index)
                item.setData(Qt.ItemDataRole.UserRole + 1, name)
                tip = escape(name + "\n" + summary) if name else summary
                item.setToolTip(UiText(tip, tip))
                self.recent.addItem(item)
            if records and select_latest:
                self.recent.setCurrentRow(0)
        for widget in (self.history_title, self.recent, self.reuse):
            widget.setVisible(bool(records))
        self._refresh_reuse(self.recent.currentItem())

    def _refresh_reuse(self, item):
        self.reuse.setEnabled(item is not None and item.data(Qt.ItemDataRole.UserRole + 1) in self.items)

    def _preview(self, item, previous):
        self._refresh_reuse(item)
        if item is not None:
            self.preview_requested.emit(item.data(Qt.ItemDataRole.UserRole))

    def _reuse(self, item):
        if item is not None and self.reuse.isEnabled():
            self.reuse_requested.emit(item.data(Qt.ItemDataRole.UserRole))
