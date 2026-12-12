"""Native workbench for local computations, parameter drafts and saved sessions."""

import argparse
import copy
from pathlib import Path
from threading import Event
import time

import jsonschema
from PySide6.QtCore import Qt, QObject, QThread, Signal, QTimer
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QSplitter,
    QProgressBar,
)

from graph_research.assistant.offline import read_arguments, validation_message
from graph_research.rendering.results import TITLES
from graph_research.tools.input_guides import input_guide
from .graph_text import graph_summary, mapping_text
from .i18n import UiText
from .parameters import ParameterEditor, ParameterField as ParameterField
from .result_view import ResultWindow
from .service import DesktopWorkspace
from .theme import STYLE, app_icon, desktop_palette
from .tool_sidebar import ToolSidebar, argument_summary
from .widgets import (
    QPushButton,
    QPlainTextEdit,
    QComboBox,
    QFileDialog,
    QMessageBox,
    QToolButton,
    label,
)


class CalculationWorker(QObject):
    done = Signal(object)

    def __init__(self, session, name, arguments, graph_inputs=None):
        super().__init__()
        self.session = session
        self.name = name
        self.arguments = copy.deepcopy(arguments)
        self.cancel_event = Event()
        self.graph_inputs = graph_inputs

    def run(self):
        try:
            function = getattr(self.session, "call_tool", None) or self.session.present_graph
            result = function(
                self.name,
                self.arguments,
                cancel_event=self.cancel_event,
                **({"graph_inputs": self.graph_inputs} if self.graph_inputs else {}),
            )
        except Exception as exc:
            result = {
                "tool": self.name,
                "arguments": self.arguments,
                "ok": False,
                "error": str(exc),
                "not_recorded": True,
            }
        self.done.emit(result)


class DesktopWindow(ResultWindow):
    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        self.current_tool = None
        self.drafts = {}
        self.observation = None
        self.thread = None
        self.worker = None
        self.started = 0
        self.close_after = False
        self._files = []
        self._table_fields = {}
        self.graph_bindings = {}
        self.input_graph = None
        from .english import register_registry

        register_registry(workspace.registry)
        self.setWindowTitle("图论科研助手 · 桌面版")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(1020, 650)
        geometry = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1480, geometry.width() - 40), min(940, geometry.height() - 60))
        self._build()
        self._menus()
        self._fill_tools()
        self._shortcuts()
        from .results_center import RESULT_EVENTS

        RESULT_EVENTS.changed.connect(self.results_updated)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        first = (
            "graph_invariants"
            if "graph_invariants" in self.workspace.registry.tools
            else next(iter(self.workspace.registry.tools))
        )
        self.select_tool(first)
        self._restore_results()
        if self.workspace.session.state.get("status") in ("running", "execution_error"):
            self.statusBar().showMessage("上次计算未完成；已有结果已保留。未自动重新计算。")
        if self.workspace.recovery_warning:
            self.statusBar().showMessage(self.workspace.recovery_warning)

    def _build(self):
        shell = QWidget()
        outer = QHBoxLayout(shell)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.setCentralWidget(shell)
        self.sidebar = ToolSidebar()
        self.search = self.sidebar.search
        self.tool_tree = self.sidebar.tree
        self.items = self.sidebar.items
        self.recent = self.sidebar.recent
        self.sidebar.selected.connect(self.select_tool)
        self.sidebar.preview_requested.connect(self.preview_record)
        self.sidebar.reuse_requested.connect(self.reuse_record)
        outer.addWidget(self.sidebar)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(16, 12, 16, 12)
        body_layout.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(label("本地工具", "title"))
        top.addStretch()
        self.graph_summary = label("", "muted")
        self.graph_summary.setMaximumWidth(420)
        top.addWidget(self.graph_summary)
        self.graph_button = QPushButton("图输入")
        self.graph_button.clicked.connect(lambda: self.open_graph_input())
        top.addWidget(self.graph_button)
        body_layout.addLayout(top)
        self.paper_button = QPushButton("论文示意图")
        self.paper_button.clicked.connect(lambda: self.open_schematic())
        top.addWidget(self.paper_button)
        self.input_drawing_button = QPushButton("绘图与导出")
        self.input_drawing_button.clicked.connect(self.open_input_drawing)
        top.addWidget(self.input_drawing_button)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(10)
        parameter_panel = QFrame()
        parameter_panel.setObjectName("panel")
        parameter_layout = QVBoxLayout(parameter_panel)
        parameter_layout.setContentsMargins(14, 14, 14, 14)
        header = QHBoxLayout()
        self.tool_title = label("选择工具", "sectionTitle")
        header.addWidget(self.tool_title, 1)
        self.help_toggle = QToolButton()
        self.help_toggle.setText(UiText("工具说明", "Tool help"))
        self.help_toggle.setCheckable(True)
        header.addWidget(self.help_toggle)
        parameter_layout.addLayout(header)
        self.tool_description = label("", "muted")
        self.tool_description.hide()
        self.help_toggle.toggled.connect(self.tool_description.setVisible)
        parameter_layout.addWidget(self.tool_description)
        actions = QHBoxLayout()
        self.example = QPushButton(UiText("填入示例", "Example"))
        self.example.clicked.connect(self.apply_example)
        actions.addWidget(self.example)
        self.more_examples = QToolButton()
        self.more_examples.setArrowType(Qt.ArrowType.DownArrow)
        self.more_examples.setToolTip(UiText("选择其他示例", "Choose another example"))
        self.more_examples.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        from .widgets import QMenu

        self.examples_menu = QMenu(self.more_examples)
        self.more_examples.setMenu(self.examples_menu)
        actions.addWidget(self.more_examples)
        self.import_button = QPushButton(UiText("导入参数", "Import JSON"))
        self.import_button.clicked.connect(self.import_parameters)
        actions.addWidget(self.import_button)
        self.reset_button = QPushButton("重置")
        self.reset_button.clicked.connect(self.reset_parameters)
        actions.addWidget(self.reset_button)
        parameter_layout.addLayout(actions)
        graph_actions = QHBoxLayout()
        self.graph_target = QComboBox()
        graph_actions.addWidget(self.graph_target)
        self.graph_target.currentIndexChanged.connect(
            lambda i: self.graph_target.setToolTip(
                self.graph_target.itemData(i, Qt.ItemDataRole.ToolTipRole) or ""
            )
        )
        self.graph_target.view().setMouseTracking(True)
        self.apply_graph_button = QPushButton("应用当前图")
        self.apply_graph_button.clicked.connect(self.apply_current_graph)
        graph_actions.addWidget(self.apply_graph_button, 1)
        parameter_layout.addLayout(graph_actions)
        self.mapping_note = label("", "muted")
        self.mapping_note.hide()
        parameter_layout.addWidget(self.mapping_note)
        self.mapping_view = QPlainTextEdit()
        self.mapping_view.setReadOnly(True)
        self.mapping_view.setMaximumHeight(85)
        self.mapping_view.hide()
        self.mapping_toggle = QToolButton()
        self.mapping_toggle.setText("查看输入图与编号对照")
        self.mapping_toggle.setCheckable(True)
        self.mapping_toggle.toggled.connect(self.mapping_view.setVisible)
        self.mapping_toggle.hide()
        parameter_layout.addWidget(self.mapping_toggle)
        parameter_layout.addWidget(self.mapping_view)
        self.input_tabs = ParameterEditor()
        self.json_editor = self.input_tabs.json_editor
        self.input_tabs.notice.connect(self._show_notice)
        self.input_tabs.form_loaded.connect(self._sync_bindings)
        parameter_layout.addWidget(self.input_tabs, 1)
        self.notice = label("", "notice")
        self.notice.hide()
        parameter_layout.addWidget(self.notice)
        self.compute = QPushButton("开始计算")
        self.compute.setObjectName("primary")
        self.compute.clicked.connect(self.start_calculation)
        self.compute.setToolTip(UiText("开始计算  Ctrl+Enter", "Run calculation  Ctrl+Enter"))
        self.cancel = QPushButton("取消")
        self.cancel.setObjectName("stop")
        self.cancel.setEnabled(False)
        self.cancel.clicked.connect(self.cancel_calculation)
        row = QHBoxLayout()
        row.addWidget(self.compute, 1)
        row.addWidget(self.cancel)
        parameter_layout.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(5)
        parameter_layout.addWidget(self.progress)
        self.progress_text = label("就绪", "muted")
        parameter_layout.addWidget(self.progress_text)
        self.progress_text.setToolTip("计算结果自动保存")
        self.splitter.addWidget(parameter_panel)
        result_panel = self._build_result_panel()
        self.splitter.addWidget(result_panel)
        self.splitter.setSizes([480, 650])
        body_layout.addWidget(self.splitter, 1)
        outer.addWidget(body, 1)
        self.statusBar().setSizeGripEnabled(False)

    def _menus(self):
        self.file_menu = menu = self.menuBar().addMenu("文件")
        for title, action in [
            ("新建会话", self.new_session),
            ("打开已有会话", self.open_session),
            ("打开会话文件夹", self.open_folder),
            ("导出结果包", self.export_bundle),
        ]:
            menu.addAction(title, action)
        menu.addAction("成果中心", self.open_results_center)
        self.menuBar().addMenu("工具").addAction("扩展工具库", self.open_tool_library)
        menu.addSeparator()
        menu.addAction("退出", lambda: self.window().close())
        self.help_menu = self.menuBar().addMenu("帮助")
        self.help_menu.addAction(
            "使用说明",
            lambda: QMessageBox.information(
                self,
                "如何使用",
                "选择左侧工具 → 填写参数或点击“填入示例” → 开始计算。\n右侧查看概览、数据表、图像和原始数据。\n计算自动保存，可导出整个会话的结果ZIP。\n此桌面版默认使用本地已有工具，不需要模型API或浏览器。",
            ),
        )

    def open_tool_library(self):
        from .tool_library import ToolLibraryDialog

        dialog = ToolLibraryDialog(self.workspace, self)
        dialog.exec()
        dialog.deleteLater()
        self.refresh_tool_catalog()

    def refresh_tool_catalog(self):
        if self.thread is not None:
            return
        self.workspace.refresh_tools()
        if getattr(self, "_displayed_tool_groups", None) == self.workspace.groups:
            return
        current = self.current_tool
        self._fill_tools()
        self.select_tool(current if current in self.items else "graph_invariants", refresh=True)

    def _shortcuts(self):
        for sequence, action in (
            ("Ctrl+K", self.focus_search),
            ("Ctrl+Return", self.compute.click),
            ("Ctrl+Enter", self.compute.click),
        ):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(action)

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _fill_tools(self):
        self._displayed_tool_groups = self.workspace.groups
        self.sidebar.populate(self.workspace.groups)

    def filter_tools(self, text):
        self.sidebar.filter(text)

    @property
    def fields(self):
        return self.input_tabs.fields

    def _show_notice(self, message):
        self.notice.setText(message or "")
        self.notice.setVisible(bool(message))

    def _sync_bindings(self, arguments):
        from graph_research.graph_input.adapters import bound_inputs

        if self.graph_bindings:
            self.graph_bindings = self._index_bindings(bound_inputs(self.graph_bindings, arguments))
            self._show_graph_mapping()

    @staticmethod
    def _index_bindings(bindings):
        return {
            "case" + str(item["case_index"]) if item["target"] == "case" else item["target"]: item
            for item in bindings
        }

    def select_tool(self, name, *, refresh=False):
        if self.thread is not None:
            return
        if name == "hypergraph_editor":
            name = "hypergraph_plot"
        if name == self.current_tool and not refresh:
            self.sidebar.select(name)
            return
        definition = self.workspace.registry.describe(name)
        guide = input_guide(definition)
        if self.current_tool:
            self.drafts[self.current_tool] = self.input_tabs.draft(self.graph_bindings)
        draft = self.drafts.pop(name, None)
        if draft and draft.schema != definition["parameters"]:
            draft = None
            self.statusBar().showMessage(
                UiText(
                    "工具的参数定义已更新，已载入新表单。",
                    "This tool has a new parameter schema. A fresh form has been loaded.",
                )
            )
        self.current_tool = name
        self.definition = definition
        self.graph_bindings = draft.bindings if draft else {}
        self.tool_title.setText(TITLES.get(name, definition.get("documentation", {}).get("title", name)))
        self.tool_description.setText("\n".join([guide["summary"], *guide["notes"]]))
        self.tool_title.setToolTip(guide["summary"])
        self.help_toggle.setChecked(False)
        self.input_tabs.load(definition, guide, draft)
        self.sidebar.select(name)
        self._refresh_examples()
        available = definition["availability"]["available"]
        self.compute.setEnabled(available)
        self.progress_text.setText("就绪" if available else "此工具缺少可选依赖，尚不能计算。")
        self.refresh_graph_input()

    def _refresh_examples(self):
        examples = self.definition["documentation"].get("examples", [])
        self.example.setEnabled(bool(examples))
        self.more_examples.setVisible(len(examples) > 1)
        self.examples_menu.clear()
        if len(examples) > 1:
            for i, example in enumerate(examples, start=1):
                arguments = example["arguments"]
                summary = argument_summary(arguments)
                caption = f"{i}   {summary}".replace("&", "&&")
                action = self.examples_menu.addAction(UiText(caption, caption))
                action.triggered.connect(lambda checked=False, args=arguments: self._load_example(args))

    def collect_arguments(self):
        return self.input_tabs.collect()

    def fill_arguments(self, arguments, *, include_defaults=True):
        self.input_tabs.fill(arguments, include_defaults=include_defaults)
        self.graph_bindings = {}
        self._show_graph_mapping()

    def _load_example(self, arguments):
        if self.thread is None:
            self.fill_arguments(arguments)
            self.statusBar().showMessage("已填入示例；点击“开始计算”才会运行。")

    def apply_example(self):
        examples = self.definition["documentation"].get("examples", [])
        if examples:
            self._load_example(examples[0]["arguments"])

    def reset_parameters(self):
        self.input_tabs.reset()
        self.graph_bindings = {}
        self._show_graph_mapping()

    def refresh_history(self, *, select_latest=True):
        records = self.workspace.recent_records()
        self.sidebar.set_history(records, self.workspace.registry, select_latest=select_latest)
        self.export.setEnabled(bool(records) and self.thread is None)

    def _restore_results(self):
        self.refresh_history()
        records = self.workspace.recent_records(1)
        if records:
            self.show_observation(records[0][1])
        else:
            self.clear_result()
            self._show_quick_tools()

    def _show_quick_tools(self):
        self.overview_layout.addSpacing(14)
        self.overview_layout.addWidget(label(UiText("常用计算", "Quick access"), "sectionTitle"))
        tools = {
            "graph_spectrum": "Graph spectrum",
            "hypergraph_spectrum": "Hypergraph radius",
            "graph_characteristic_polynomial": "Characteristic polynomial",
            "graph_batch_study": "Batch study",
        }
        grid = QGridLayout()
        for i, name in enumerate(tools):
            if name not in self.items:
                continue
            button = QPushButton(UiText(TITLES[name], tools[name]))
            button.clicked.connect(lambda checked=False, key=name: self.select_tool(key))
            grid.addWidget(button, i // 2, i % 2)
        self.overview_layout.addLayout(grid)
        self.overview_layout.addSpacing(12)
        self.overview_layout.addWidget(
            label(
                UiText(
                    "Ctrl+K   搜索工具或参数，回车选择\nCtrl+Enter   运行当前工具",
                    "Ctrl+K   Search tools or parameters, Enter to select\nCtrl+Enter   Run the current tool",
                ),
                "muted",
            )
        )
        self.overview_layout.addStretch()

    def preview_record(self, index):
        if self.thread is not None:
            return
        record = self.workspace.record_at(index)
        if record is not None:
            self.show_observation(record)

    def reuse_record(self, index):
        if self.thread is not None:
            return
        record = self.workspace.record_at(index)
        if not record or record.get("tool") not in self.items:
            return
        name = record["tool"]
        definition = self.workspace.registry.describe(name)
        try:
            arguments = record["arguments"]
            jsonschema.validate(arguments, definition["parameters"])
            bindings = {}
            if record.get("graph_inputs"):
                from graph_research.graph_input.adapters import bindings_from_sources

                sources = bindings_from_sources(definition, arguments, record["graph_inputs"])
                bindings = self._index_bindings(sources)
            self.select_tool(name)
            self.fill_arguments(arguments, include_defaults=False)
            self.graph_bindings = bindings
            self._show_graph_mapping()
        except jsonschema.ValidationError as error:
            QMessageBox.warning(self, "请核对参数", validation_message(error))
            return
        except (ValueError, TypeError, KeyError) as error:
            QMessageBox.warning(self, "请核对参数", str(error))
            return
        self.statusBar().showMessage(
            UiText(
                "已载入历史参数。核对或修改后，按 Ctrl+Enter 计算。",
                "Saved inputs loaded. Review or edit them, then press Ctrl+Enter to run.",
            )
        )

    def refresh_graph_input(self):
        from graph_research.graph_input.adapters import graph_targets

        targets = graph_targets(self.definition)
        current = self.graph_target.currentData()
        self.graph_target.clear()
        for target in targets:
            self.graph_target.addItem(
                {
                    "graph": "当前工具的图",
                    "left": "左侧图",
                    "right": "右侧图",
                    "case": "追加批量项目",
                    "base": "配方初始图",
                }[target],
                target,
            )
            self.graph_target.setItemData(
                self.graph_target.count() - 1,
                {
                    "graph": "填入当前计算工具的图参数。",
                    "left": "作为左图；子图计数时为宿主图。",
                    "right": "作为右图；子图计数时为模式图。",
                    "case": "把当前图追加为新的批量项目。",
                    "base": "作为构图配方的初始结构，后续步骤继续填写。",
                }[target],
                Qt.ItemDataRole.ToolTipRole,
            )
        self.graph_target.setToolTip(self.graph_target.currentData(Qt.ItemDataRole.ToolTipRole) or "")
        if self.graph_target.findData(current) >= 0:
            self.graph_target.setCurrentIndex(self.graph_target.findData(current))
        self.graph_target.setVisible(len(targets) > 1)
        self.apply_graph_button.setVisible(bool(targets))
        self.apply_graph_button.setEnabled(bool(targets) and self.thread is None)
        try:
            self.input_graph = self.workspace.graph_library.current()
        except (ValueError, OSError) as error:
            self.statusBar().showMessage("当前图未读取：" + str(error))
            self.input_graph = None
        self.graph_summary.setText(graph_summary(self.input_graph) if self.input_graph else "")
        self._show_graph_mapping()

    def _show_graph_mapping(self):
        self.mapping_note.setVisible(bool(self.graph_bindings))
        self.mapping_toggle.setVisible(bool(self.graph_bindings))
        if not self.graph_bindings:
            self.mapping_view.hide()
            self.mapping_toggle.setChecked(False)
            return
        self.mapping_note.setText("已应用图输入；计算使用下方对照中的0起始编号。")
        sources = copy.deepcopy(list(self.graph_bindings.values()))
        self.mapping_view.setLocalizedRenderer(lambda: mapping_text(sources))

    def open_graph_input(self, graph=None):
        if self.thread is not None:
            return
        from .graph_input import GraphInputDialog

        try:
            dialog = GraphInputDialog(
                self.workspace.graph_library, graph or self.workspace.graph_library.current(), self
            )
            if dialog.exec() != dialog.DialogCode.Accepted:
                return
            if dialog.schematic_result is not None:
                self._dispatch_graph_call(
                    ("hypergraph_schematic", {"diagram": dialog.schematic_result}, [])
                )
                return
            self.workspace.graph_library.set_current(dialog.graph)
            self.input_graph = dialog.graph
            self.graph_summary.setText(graph_summary(dialog.graph))
            if dialog.use_recipe:
                self.select_tool("graph_recipe")
                self.fill_arguments(dialog.graph.to_dict()["recipe"])
                self.graph_bindings = {}
                self._show_graph_mapping()
                self.statusBar().showMessage("已准备保存的构图配方；可修改参数后开始计算。")
                return
            from graph_research.graph_input.adapters import graph_targets

            if graph_targets(self.definition):
                self.apply_graph(dialog.graph)
            else:
                self.statusBar().showMessage("图已准备；选择接收已有图的计算工具后点击“应用当前图”。")
        except jsonschema.ValidationError as error:
            QMessageBox.warning(self, "图尚未应用", validation_message(error))
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "图尚未应用", str(error))
        finally:
            if "dialog" in locals():
                dialog.deleteLater()

    def apply_current_graph(self):
        try:
            graph = self.workspace.graph_library.current()
            if graph is None:
                self.open_graph_input()
                return
            self.apply_graph(graph)
        except jsonschema.ValidationError as error:
            QMessageBox.warning(self, "图尚未应用", validation_message(error))
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "图尚未应用", str(error))

    def _schematic_graph_ready(self, graph):
        self.graph_summary.setText(graph_summary(graph))

    def apply_graph(self, graph, target=None):
        from graph_research.graph_input.adapters import graph_patch

        if self.thread is not None:
            return
        self.input_tabs.prepare_graph_edit()
        initial = {}
        if self.current_tool == "graph_batch_study" and self.fields["cases"].enabled.isChecked():
            cases = self.fields["cases"]
            if cases.editor.toPlainText().strip():
                initial["cases"] = cases.read()
        prepared = graph_patch(graph, self.definition, target or self.graph_target.currentData(), initial)
        for key, value in prepared["patch"].items():
            self.fields[key].set_value(value)
        for key in prepared["remove"]:
            if key in self.fields:
                self.fields[key].enabled.setChecked(False)
        binding = {key: prepared[key] for key in ("target", "patch", "vertex_mapping")}
        if "case_index" in prepared:
            binding["case_index"] = prepared["case_index"]
        binding["document"] = graph.to_dict()
        key = "case" + str(prepared["case_index"]) if prepared["target"] == "case" else prepared["target"]
        self.graph_bindings[key] = binding
        self.input_graph = graph
        self.graph_summary.setText(graph_summary(graph))
        self._show_graph_mapping()
        self.input_tabs.finish_graph_edit()
        self.statusBar().showMessage(prepared["notice"])

    def open_input_drawing(self):
        if self.thread is not None:
            return
        try:
            from graph_research.graph_input.adapters import bound_inputs, validate_bindings
            from .graph_actions import input_graphs
            from graph_research.graph_input.adapters import graph_targets

            if graph_targets(self.definition):
                arguments = self.collect_arguments()
                bindings = bound_inputs(self.graph_bindings, arguments)
                sources = validate_bindings(self.definition, arguments, bindings) if bindings else []
                graphs = input_graphs(self.definition, arguments, sources)
            else:
                graphs = []
            graph = self.workspace.graph_library.current()
            if graph is not None and all(g.sha256 != graph.sha256 for _, g in graphs):
                graphs.append(("图输入中的当前图", graph))
            if not graphs:
                raise ValueError("请先通过“图输入”准备图，或填写当前工具的图参数。")
            self.open_graph_actions(graphs)
        except (ValueError, KeyError, TypeError, jsonschema.ValidationError) as error:
            QMessageBox.warning(self, "图尚未准备", str(error))

    def _dispatch_graph_call(self, request):
        if self.thread is not None:
            return
        name, arguments, inputs = request
        self._start_tool_call(name, arguments, inputs)

    def import_parameters(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入当前工具的参数", "", "JSON (*.json)")
        if not path:
            return
        try:
            self.fill_arguments(read_arguments(path))
        except jsonschema.ValidationError as exc:
            QMessageBox.warning(self, "参数未导入", validation_message(exc))
        except Exception as exc:
            QMessageBox.warning(self, "参数未导入", str(exc))

    def start_calculation(self):
        if self.thread is not None:
            return
        try:
            arguments = self.collect_arguments()
        except jsonschema.ValidationError as exc:
            QMessageBox.warning(self, "请核对参数", validation_message(exc))
            return
        except Exception as exc:
            QMessageBox.warning(self, "请核对参数", str(exc))
            return
        from graph_research.graph_input.adapters import bound_inputs

        inputs = bound_inputs(self.graph_bindings, arguments)
        self._start_tool_call(self.current_tool, arguments, inputs)

    def _start_tool_call(self, name, arguments, inputs=None):
        if self.thread is not None:
            return
        self.thread = QThread(self)
        self.worker = CalculationWorker(self.workspace.session, name, arguments, inputs)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.done.connect(self._calculation_done)
        self.worker.done.connect(self.thread.quit)
        self.worker.done.connect(self.worker.deleteLater)
        self.thread.finished.connect(self._thread_finished)
        self.started = time.monotonic()
        self.progress.setRange(0, 0)
        self.compute.setEnabled(False)
        self.cancel.setEnabled(True)
        self.input_tabs.setEnabled(False)
        self.sidebar.setEnabled(False)
        self.example.setEnabled(False)
        self.more_examples.setEnabled(False)
        self.import_button.setEnabled(False)
        self.reset_button.setEnabled(False)
        self.export.setEnabled(False)
        self.timer.start(250)
        self._tick()
        self.thread.start()
        self.graph_button.setEnabled(False)
        self.apply_graph_button.setEnabled(False)
        self.result_graph_button.setEnabled(False)
        self.result_drawing_button.setEnabled(False)
        self.input_drawing_button.setEnabled(False)
        self.paper_button.setEnabled(False)
        self.layout_button.setEnabled(False)

    def _tick(self):
        action = "正在停止计算" if self.worker and self.worker.cancel_event.is_set() else "正在计算"
        self.progress_text.setText(f"{action} · {int(time.monotonic() - self.started)} 秒")

    def cancel_calculation(self):
        if self.worker:
            self.worker.cancel_event.set()
            self.progress_text.setText("正在停止计算并保存记录……")
            self.cancel.setEnabled(False)

    def _calculation_done(self, observation):
        self.timer.stop()
        self.show_observation(observation)
        self.refresh_history(select_latest=not observation.get("not_recorded"))
        self.progress_text.setText(
            ("计算完成" if observation.get("ok") else "计算未完成")
            + f" · {time.monotonic() - self.started:.1f} 秒"
        )
        if self.workspace.session.export_error:
            self.statusBar().showMessage(
                "计算记录已保留，结果打包未完成：" + self.workspace.session.export_error
            )

    def _thread_finished(self):
        thread = self.thread
        self.thread = None
        self.worker = None
        thread.deleteLater()
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.cancel.setEnabled(False)
        self.compute.setEnabled(self.definition["availability"]["available"])
        self.input_tabs.setEnabled(True)
        self.sidebar.setEnabled(True)
        for button in (self.more_examples, self.import_button, self.reset_button):
            button.setEnabled(True)
        self.example.setEnabled(bool(self.definition["documentation"].get("examples")))
        self.export.setEnabled(bool(self.workspace.recent_records(1)))
        self.graph_button.setEnabled(True)
        self.refresh_graph_input()
        self.input_drawing_button.setEnabled(True)
        self.paper_button.setEnabled(True)
        self._refresh_result_actions()
        if self.close_after:
            self.close()

    def export_bundle(self):
        if self.thread is not None:
            return
        if not self.workspace.recent_records(1):
            QMessageBox.information(self, "暂无结果", "请先选择工具并完成一次计算。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出整个会话的结果包", "科研计算结果.zip", "ZIP (*.zip)"
        )
        if path:
            try:
                self.workspace.export_bundle(path)
                self.statusBar().showMessage("结果包已导出：" + path)
            except Exception as exc:
                QMessageBox.warning(self, "导出未完成", str(exc))

    def _reset_session_view(self):
        self.current_tool = None
        self.drafts.clear()
        self.search.clear()
        self._fill_tools()
        self.select_tool("graph_invariants")
        self._restore_results()

    def new_session(self):
        if self.thread is not None:
            return
        self.workspace.new_session()
        self._reset_session_view()
        self.statusBar().showMessage("已新建会话；此前结果保留在原目录。")

    def open_session(self):
        if self.thread is not None:
            return
        file, _ = QFileDialog.getOpenFileName(
            self,
            "选择已有无API会话的session.json",
            str(self.workspace.directory),
            "会话文件 (session.json)",
        )
        if file:
            try:
                self.workspace.open_session(Path(file).parent)
                self._reset_session_view()
            except Exception as error:
                QMessageBox.warning(self, "会话未打开", str(error))


def desktop_command(arguments):
    from .native_diagnostics import install

    parser = argparse.ArgumentParser(
        description="独立桌面科研助手：本地工具、参数表单、计算及结果，无需浏览器"
    )
    parser.add_argument("--workspace", default="outputs/desktop")
    parser.add_argument("--session")
    parser.add_argument("--tool-dir")
    parser.add_argument(
        "--language", choices=("zh", "en"), help="Desktop language; defaults to the saved selection"
    )
    options = parser.parse_args(arguments)
    install()
    from .i18n import initialize

    initialize(options.language)
    application = QApplication.instance() or QApplication([])
    application.setApplicationName("GraphResearchAssistant")
    application.setStyle("Fusion")
    application.setPalette(desktop_palette())
    application.setStyleSheet(STYLE)
    from .widgets import QtLanguageController

    application._language_controller = QtLanguageController(application)
    application.setWindowIcon(app_icon())
    from graph_research.assistant.result_catalog import ResultPreferences

    workspace = DesktopWorkspace(
        options.workspace,
        session_directory=options.session,
        tool_directory=options.tool_dir,
        results_preferences=ResultPreferences(),
    )
    from .shell import IntegratedWindow

    window = IntegratedWindow(workspace)
    window.show()
    return application.exec()
