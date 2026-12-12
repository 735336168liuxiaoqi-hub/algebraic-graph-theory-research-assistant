"""A searchable, window-local index of standalone conversation titles."""

from html import escape
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISREG

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QListWidget, QVBoxLayout, QWidget

from graph_research.runtime.storage import read_json
from .model_service import is_standalone_chat
from .widgets import QLabel, QLineEdit, QListWidgetItem


def _session_title(path):
    """Read presentation data only. Opening a session still goes through ModelWorkspace."""
    document, _ = read_json(path, max_bytes=16 * 1024 * 1024)
    if not is_standalone_chat(document) or document.get("cleared"):
        return None
    state = document.get("state", document)
    if not isinstance(state, dict):
        return None
    question = state.get("question")
    return " ".join(question.split()) if isinstance(question, str) else ""


class ChatHistory(QWidget):
    """Only retain titles, never full session documents or model credentials."""

    selected = Signal(object)
    MAX_ROWS = 80

    def __init__(self):
        super().__init__()
        self._titles = {}
        self._manifests = []
        self._current = None
        self._current_title = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("搜索历史对话")
        self.search.setToolTip("按首个问题搜索，回车打开首条匹配对话")
        layout.addWidget(self.search)
        self.empty = QLabel("没有匹配的对话")
        self.empty.setWordWrap(True)
        self.empty.hide()
        layout.addWidget(self.empty)
        self.sessions = QListWidget()
        self.sessions.setObjectName("recent")
        self.sessions.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sessions.setTextElideMode(Qt.TextElideMode.ElideRight)
        layout.addWidget(self.sessions, 1)
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.setInterval(140)
        self._delay.timeout.connect(self._filter)
        self.search.textChanged.connect(lambda: self._delay.start())
        self.search.returnPressed.connect(self._open_match)
        self.sessions.itemClicked.connect(self.selected.emit)
        self.sessions.itemActivated.connect(self.selected.emit)

    def refresh(self, root, current):
        self._current = current.directory
        self._current_title = current.state.get("question", "")
        fingerprints = {}
        for path in root.glob("session_*/session.json"):
            try:
                parent = path.parent.lstat()
                info = path.lstat()
                if (
                    not S_ISDIR(parent.st_mode)
                    or not S_ISREG(info.st_mode)
                    or getattr(parent, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT
                    or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    continue
                fingerprints[path] = (info.st_mtime_ns, info.st_size, info.st_ino)
            except OSError:
                continue

        # Sort metadata first so opening a workspace only reads the visible recent titles.
        self._manifests = sorted(fingerprints.items(), key=lambda pair: (pair[1][0], pair[0]), reverse=True)
        self._titles = {
            path: entry for path, entry in self._titles.items() if fingerprints.get(path) == entry[0]
        }
        self._filter()

    def _matches(self, query):
        rows = []
        for path, fingerprint in self._manifests:
            if path not in self._titles:
                try:
                    self._titles[path] = (fingerprint, _session_title(path))
                except (OSError, ValueError, RecursionError):
                    continue
            title = self._titles[path][1]
            if title is None or query not in title.casefold():
                continue
            rows.append((path.parent, title))
            if len(rows) == self.MAX_ROWS:
                break
        if not query and all(path != self._current for path, _ in rows):
            current = self._titles.get(self._current / "session.json")
            title = current[1] if current else self._current_title
            if title is not None:
                rows.insert(0, (self._current, title))
        return rows[: self.MAX_ROWS]

    def _filter(self):
        self._delay.stop()
        self.sessions.clear()
        query = " ".join(self.search.text().split()).casefold()
        for directory, title in self._matches(query):
            item = QListWidgetItem(title[:55], raw=True) if title else QListWidgetItem("新对话")
            item.setData(Qt.ItemDataRole.UserRole, str(directory))
            if title:
                item.setData(Qt.ItemDataRole.ToolTipRole, "<p>" + escape(title[:512]) + "</p>")
            self.sessions.addItem(item)
            if directory == self._current:
                self.sessions.setCurrentItem(item)
        self.empty.setVisible(self.sessions.count() == 0)

    def _open_match(self):
        if self._delay.isActive():
            self._filter()
        if self.search.text().strip() and self.sessions.count():
            self.selected.emit(self.sessions.item(0))
