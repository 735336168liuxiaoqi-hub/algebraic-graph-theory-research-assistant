"""One native application with lazy, independent offline and API workspaces."""

from PySide6.QtWidgets import QWidget, QVBoxLayout
from .widgets import QMainWindow, QTabWidget, QLabel, QMessageBox
from .app import DesktopWindow
from .theme import app_icon


class IntegratedWindow(QMainWindow):
    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        self.chat = None
        self.closing = False
        self.setWindowTitle("图论科研助手 · 桌面版")
        self.setWindowIcon(app_icon())
        self.offline = DesktopWindow(workspace)
        self.resize(self.offline.size())
        # The tab bar and menu count towards the outer window's minimum size.
        self.offline.setMinimumSize(0, 0)
        self.setMinimumSize(1020, 650)
        self.approvals = None
        self.modes = QTabWidget()
        self.modes.addTab(self.offline, "本地工具")
        self.modes.setTabToolTip(0, "选择工具并填写参数")
        self.placeholder = QWidget()
        layout = QVBoxLayout(self.placeholder)
        layout.addWidget(QLabel("科研对话"))
        self.modes.addTab(self.placeholder, "科研对话")
        self.modes.setTabToolTip(1, "连接模型，通过对话开展计算")
        from .i18n import UiText

        self.approval_placeholder = QWidget()
        approval_layout = QVBoxLayout(self.approval_placeholder)
        approval_layout.addWidget(
            QLabel(UiText("主agent任务的确认与反馈", "Confirm and give feedback on delegated tasks"))
        )
        self.modes.addTab(self.approval_placeholder, UiText("任务审批", "Task approvals"))
        self.modes.setTabToolTip(
            2,
            UiText(
                "查看计划与预算，点击后自动继续MCP任务",
                "Review plans and budgets, then continue MCP tasks with a click",
            ),
        )
        self.setCentralWidget(self.modes)
        self.modes.currentChanged.connect(self.switch_mode)
        self.modes.currentChanged.connect(self._sync_menus)
        from graph_research import __version__

        self.version_label = QLabel("v" + __version__)
        self.version_label.setToolTip("当前运行的程序版本")
        self.version_label.setContentsMargins(10, 0, 14, 0)
        self.version_label.setObjectName("muted")
        bar = self.menuBar()
        bar.setCornerWidget(self.version_label)
        self.offline.menuBar().hide()
        bar.addAction(self.offline.file_menu.menuAction())
        self.menuBar().addMenu("成果").addAction("成果中心", lambda: self.offline.open_results_center())
        self.menuBar().addMenu("工具").addAction("扩展工具库", self.open_tool_library)
        bar.addAction(self.offline.help_menu.menuAction())
        from .widgets import language_menu
        from .i18n import listen

        language_menu(self)
        listen(self._language_changed)
        from .approval_bridge import DesktopApprovalBridge

        self.approval_bridge = DesktopApprovalBridge(self)

    def _sync_menus(self, _index):
        # The active page owns its actions. A single menu bar remains visible.
        index = self.modes.currentIndex()
        self.offline.file_menu.menuAction().setVisible(index == 0)
        self.offline.help_menu.menuAction().setVisible(index == 0)
        if self.chat is not None:
            self.chat.file_menu.menuAction().setVisible(index == 1)
            self.chat.model_menu.menuAction().setVisible(index == 1)

    def _language_changed(self):
        from .i18n import language

        for code, action in self._language_actions.items():
            action.setChecked(code == language())

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "approval_bridge"):
            self.approval_bridge.poll()

    def open_tool_library(self):
        from .tool_library import ToolLibraryDialog

        dialog = ToolLibraryDialog(self.workspace, self)
        dialog.exec()
        dialog.deleteLater()
        self.offline.refresh_tool_catalog()
        if self.chat is not None and self.chat.thread is None:
            self.chat.workspace.refresh_tools()

    def switch_mode(self, index):
        if index == 0:
            self.offline.refresh_tool_catalog()
        if index == 2 and self.approvals is None:
            from .task_approvals import TaskApprovalCenter
            from .i18n import UiText

            self.approvals = TaskApprovalCenter(self.workspace.directory / "task-approvals.json")
            self.approvals.activation_requested.connect(self.activate_approvals)
            self.modes.blockSignals(True)
            self.modes.removeTab(2)
            self.modes.insertTab(2, self.approvals, UiText("任务审批", "Task approvals"))
            self.modes.setCurrentIndex(2)
            self.modes.blockSignals(False)
            self.approval_placeholder.deleteLater()
            return
        if index != 1 or self.chat is not None:
            return
        try:
            from .chat import ChatWindow
            from .model_service import ModelWorkspace

            self.chat = ChatWindow(
                ModelWorkspace(
                    self.workspace.directory / "model",
                    tool_directory=self.workspace.tool_directory,
                    graph_directory=self.workspace.graph_library.directory,
                    results_preferences=self.workspace.results_preferences,
                )
            )
            self.chat.menuBar().hide()
            bar = self.menuBar()
            bar.insertAction(self.offline.file_menu.menuAction(), self.chat.file_menu.menuAction())
            bar.insertAction(self.offline.help_menu.menuAction(), self.chat.model_menu.menuAction())
            self.modes.blockSignals(True)
            self.modes.removeTab(1)
            self.modes.insertTab(1, self.chat, "科研对话")
            self.modes.setTabToolTip(1, "连接模型，通过对话开展计算")
            self.modes.setCurrentIndex(1)
            self.modes.blockSignals(False)
            self.placeholder.deleteLater()
        except Exception as exc:
            self.chat = None
            self.modes.blockSignals(False)
            self.modes.setCurrentIndex(0)
            QMessageBox.warning(self, "科研对话未打开", "请安装 assistant 可选依赖后重试。\n" + str(exc))

    def activate_approvals(self):
        self.modes.setCurrentIndex(2)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def open_approval_request(self, root, user_id, task_id):
        if not root or not user_id or not task_id:
            return True
        from graph_research.assistant.task_contract import check_id

        check_id(task_id)
        self.modes.setCurrentIndex(2)
        if self.approvals is None or self.approvals.thread is not None:
            return False
        self.approvals.root.setText(root)
        self.approvals.user.setText(user_id)
        self.approvals._requested_task = task_id
        if self.approvals.service is None:
            self.approvals.connect_service()
        else:
            self.approvals.refresh()
        self.activate_approvals()
        return True

    def closeEvent(self, event):
        self.approval_bridge.shutdown()
        running = [w for w in (self.offline, self.chat) if w is not None and w.thread is not None]
        approval_busy = self.approvals is not None and self.approvals.thread is not None
        if self.approvals is not None:
            self.approvals.shutdown()
        if running or approval_busy:
            self.closing = True
            for window in running:
                window.cancel_calculation()
            self.statusBar().showMessage("正在停止并保存；模型请求可能需要等待返回或超时。")
            from PySide6.QtCore import QTimer

            QTimer.singleShot(200, self._close_when_idle)
            event.ignore()
        else:
            if self.chat is not None:
                self.chat.disconnect_model()
            event.accept()

    def _close_when_idle(self):
        if any(w is not None and w.thread is not None for w in (self.offline, self.chat, self.approvals)):
            from PySide6.QtCore import QTimer

            QTimer.singleShot(200, self._close_when_idle)
        else:
            self.close()
