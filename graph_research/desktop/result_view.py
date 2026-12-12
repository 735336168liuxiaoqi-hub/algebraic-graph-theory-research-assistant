"""Result presentation shared by local tools and research conversations."""

import copy
import json

import jsonschema
from PySide6.QtCore import Qt, QSignalBlocker, QUrl
from PySide6.QtGui import QPixmap, QDesktopServices
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from graph_research.rendering.results import TITLES, LABELS, METRIC_KEYS, display_field, display_error
from graph_research.runtime.storage import staged_file, safe_path, read_json
from .graph_text import graph_summary, preview_title, mapping_text
from .result_table import ResultTable
from .i18n import UiText
from .widgets import (
    QMainWindow,
    QLabel,
    QPushButton,
    QPlainTextEdit,
    QComboBox,
    QTabWidget,
    QFileDialog,
    QMessageBox,
    label,
    scroll_panel,
)


class ImagePreview(QLabel):
    def __init__(self):
        super().__init__("选择图像文件后在这里预览")
        self.original = None
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(220)
        self.setStyleSheet(
            "background:white;border:1px solid #e0e8ed;border-radius:7px;color:#6c8088;padding:12px"
        )

    def show_image(self, path):
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            self.original = None
            self.setText("此文件不是可预览图像，可通过“保存附件”导出。")
            return
        self.original = pixmap
        self._fit()

    def _fit(self):
        if self.original is not None:
            self.setPixmap(
                self.original.scaled(
                    max(40, self.width() - 28),
                    max(40, self.height() - 28),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


class ResultWindow(QMainWindow):
    """Common results panel, graph actions, previews and verified file exports."""

    def _build_result_panel(self):
        result_panel = QFrame()
        result_panel.setObjectName("panel")
        result_layout = QVBoxLayout(result_panel)
        result_layout.setContentsMargins(14, 14, 14, 14)
        header = QHBoxLayout()
        self.result_title = label("计算结果", "sectionTitle")
        header.addWidget(self.result_title)
        header.addStretch()
        self.result_graph_button = QPushButton(UiText("接着用此图", "Use graph"))
        self.result_graph_button.clicked.connect(self.use_result_graph)
        self.result_graph_button.setEnabled(False)
        header.addWidget(self.result_graph_button)
        self.save_json = QPushButton("保存JSON")
        self.save_json.clicked.connect(self.save_json_record)
        header.addWidget(self.save_json)
        self.export = QPushButton(UiText("导出结果包", "Export ZIP"))
        self.export.setToolTip(UiText("导出整个会话的结果包", "Export all results in the current session"))
        self.export.clicked.connect(self.export_bundle)
        header.addWidget(self.export)
        result_layout.addLayout(header)
        self.graph_result_actions = QWidget()
        graph_actions = QHBoxLayout(self.graph_result_actions)
        graph_actions.setContentsMargins(0, 0, 0, 0)
        self.preview_graph_button = QPushButton(UiText("查看结构图", "Preview"))
        self.preview_graph_button.clicked.connect(self.preview_result_graph)
        graph_actions.addWidget(self.preview_graph_button)
        self.result_drawing_button = QPushButton(UiText("绘图 / 布局 / LaTeX", "Draw / Layout / LaTeX"))
        self.result_drawing_button.clicked.connect(self.open_result_drawing)
        graph_actions.addWidget(self.result_drawing_button)
        self.result_graph_note = label("", "muted")
        graph_actions.addWidget(self.result_graph_note, 1)
        result_layout.addWidget(self.graph_result_actions)
        self.graph_result_actions.hide()
        self.result_tabs = QTabWidget()
        self.overview = QWidget()
        self.overview_layout = QVBoxLayout(self.overview)
        self.overview_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.overview_layout.setContentsMargins(12, 14, 12, 12)
        self.result_tabs.addTab(scroll_panel(self.overview), "概览")
        self.result_table = ResultTable()
        self.table_selector = self.result_table.selector
        self.table = self.result_table.table
        self.table_note = self.result_table.note
        self.result_tabs.addTab(self.result_table, UiText("数据表", "Tables"))
        figures = QWidget()
        fig_layout = QVBoxLayout(figures)
        self.file_selector = QComboBox()
        self.file_selector.currentIndexChanged.connect(self.show_file)
        fig_layout.addWidget(self.file_selector)
        from .graph_canvas import GraphCanvas

        self.result_canvas = GraphCanvas()
        self.result_canvas.set_editable(False)
        self.result_canvas.hide()
        fig_layout.addWidget(self.result_canvas, 1)
        self.image = ImagePreview()
        fig_layout.addWidget(self.image, 1)
        self.file_text = QPlainTextEdit()
        self.file_text.setReadOnly(True)
        self.file_text.setMaximumHeight(200)
        fig_layout.addWidget(self.file_text)
        self.file_text.hide()
        file_buttons = QHBoxLayout()
        self.save_attachment = QPushButton("保存附件")
        self.save_attachment.clicked.connect(self.save_file)
        file_buttons.addWidget(self.save_attachment)
        self.layout_button = QPushButton("调整布局")
        self.layout_button.clicked.connect(self.open_layout)
        file_buttons.addWidget(self.layout_button)
        fig_layout.addLayout(file_buttons)
        self.result_tabs.addTab(figures, UiText("图形与文件", "Plots and files"))
        self.raw = QPlainTextEdit()
        self.raw.setObjectName("json")
        self.raw.setReadOnly(True)
        self.result_tabs.addTab(self.raw, UiText("原始数据", "JSON"))
        self._pending_preview = False
        self.result_tabs.currentChanged.connect(self._show_prepared_graph)
        result_layout.addWidget(self.result_tabs, 1)
        return result_panel

    def use_result_graph(self):
        try:
            graphs = self._result_graphs()
            if len(graphs) == 1:
                self.open_graph_input(graphs[0][1])
            elif graphs:
                from .widgets import QInputDialog

                captions = [graph_summary(graph, role=title) for title, graph in graphs]
                titles = [
                    UiText(str(i + 1) + " · " + caption, str(i + 1) + " · " + caption.english)
                    for i, caption in enumerate(captions)
                ]
                selected, accepted = QInputDialog.getItem(
                    self, "继续使用图", "选择图对象", titles, 0, False
                )
                if accepted:
                    self.open_graph_input(graphs[titles.index(selected)][1])
        except ValueError as error:
            QMessageBox.warning(self, "此结果不能继续构图", str(error))

    def _result_graphs(self):
        from .graph_actions import observation_graphs

        if self.observation is None:
            return []
        if getattr(self, "_preview_source", None) is not self.observation:
            try:
                graphs = observation_graphs(self.observation, self.workspace.registry)
            except (ValueError, KeyError, TypeError, jsonschema.ValidationError):
                graphs = []
            self._preview_source = self.observation
            self._preview_graphs = graphs
        return self._preview_graphs

    def open_result_drawing(self):
        if self.thread is not None:
            return
        graphs = self._result_graphs()
        if graphs:
            self.open_graph_actions(graphs)

    def preview_result_graph(self):
        graphs = self._result_graphs()
        if graphs:
            index = self.file_selector.currentIndex()
            index = index if 0 <= index < len(graphs) else 0
            if self.file_selector.currentIndex() != index:
                with QSignalBlocker(self.file_selector):
                    self.file_selector.setCurrentIndex(index)
                self._pending_preview = True
            self.result_tabs.setCurrentIndex(2)
            self._show_prepared_graph(2)

    def _show_prepared_graph(self, tab):
        if tab == 2 and self._pending_preview:
            self.show_file(self.file_selector.currentIndex())

    def open_graph_actions(self, graphs):
        if self.thread is not None:
            return
        from .graph_actions import GraphActionsDialog

        try:
            dialog = GraphActionsDialog(graphs, self.workspace.registry, self)
            if dialog.exec() == dialog.DialogCode.Accepted and dialog.request:
                self._dispatch_graph_call(dialog.request)
        except (ValueError, KeyError, TypeError) as error:
            QMessageBox.warning(self, "图形面板未打开", str(error))
        finally:
            if "dialog" in locals():
                dialog.deleteLater()

    def _clear_overview(self):
        # Hide retired children immediately, even if the event loop is still busy.
        while self.overview_layout.count():
            item = self.overview_layout.takeAt(0)
            if item.layout():
                grid = item.layout()
                while grid.count():
                    cell = grid.takeAt(0)
                    if cell.widget():
                        cell.widget().hide()
                        cell.widget().deleteLater()
                grid.deleteLater()
            elif item.widget():
                item.widget().hide()
                item.widget().deleteLater()

    def show_observation(self, observation):
        self.save_json.setEnabled(True)
        from .graph_actions import presentation_title

        self.observation = copy.deepcopy(observation)
        observation = self.observation
        graphs = self._result_graphs()
        self.result_title.setText(
            presentation_title(observation, self.workspace.registry, graphs=graphs)
            or TITLES.get(observation.get("tool"), "计算结果")
        )
        self.result_canvas.hide()
        self.image.show()
        self.raw.setPlainText(json.dumps(observation, ensure_ascii=False, indent=2, allow_nan=False))
        self._table_fields = {}
        self._clear_overview()
        if not observation.get("ok"):
            self.overview_layout.addWidget(label("此次计算未完成", "sectionTitle"))
            self.overview_layout.addWidget(label(display_error(observation.get("error", "没有有效结果"))))
        else:
            data = observation.get("result")
            data = data if isinstance(data, dict) else {"result": data}
            grid = QGridLayout()
            row = 0
            for key in METRIC_KEYS:
                value = data.get(key)
                if key not in data or not (value is None or isinstance(value, (str, bool, int, float))):
                    continue
                card = QFrame()
                card.setObjectName("metric")
                card_layout = QVBoxLayout(card)
                card_layout.addWidget(label(LABELS.get(key, key), "muted"))
                card_layout.addWidget(label(display_field(key, value), "value"))
                grid.addWidget(card, row // 2, row % 2)
                row += 1
            self.overview_layout.addLayout(grid)
            if observation.get("graph_inputs"):
                source = QPlainTextEdit()
                source.setReadOnly(True)
                source.setMaximumHeight(120)
                from .i18n import tr

                source.setLocalizedRenderer(
                    lambda: tr("输入图与顶点编号对照\n") + mapping_text(observation["graph_inputs"])
                )
                self.overview_layout.addWidget(source)
            for key, value in data.items():
                if isinstance(value, list):
                    self._table_fields[key] = value
            from .result_text import result_text

            details = QPlainTextEdit()
            details.setReadOnly(True)
            details.setLocalizedRenderer(lambda: result_text(observation))
            details.setMinimumHeight(230)
            self.overview_layout.addWidget(details, 1)
            if observation.get("tool_status") == "fixture_tested_experimental":
                self.overview_layout.addWidget(label("实验工具：只通过登记的样例，需要独立复核。", "muted"))
        self.result_table.set_fields(self._table_fields)
        try:
            self._files = self.workspace.artifacts(observation)
        except Exception as exc:
            self._files = []
            self.statusBar().showMessage("附件验证未通过：" + str(exc))
        self.file_selector.blockSignals(True)
        self.file_selector.clear()
        self.file_selector.addItems([path.name for path in self._files])
        if not self._files:
            self.image.original = None
            self.image.setText("本次没有图形附件")
            self.file_text.hide()
        if graphs:
            for i, (title, _) in enumerate(graphs):
                self.file_selector.insertItem(i, preview_title(title))
            self.file_selector.setCurrentIndex(0)
        image_index = next(
            (
                i + len(graphs)
                for i, path in enumerate(self._files)
                if path.suffix.lower() in (".png", ".svg", ".jpg", ".jpeg")
            ),
            None,
        )
        if image_index is not None:
            self.file_selector.setCurrentIndex(image_index)
        self.file_selector.blockSignals(False)
        # Avoid the force-directed layout while a user is browsing numerical results.
        selected = self.file_selector.currentIndex()
        self._pending_preview = 0 <= selected < len(graphs)
        if selected >= 0 and not self._pending_preview:
            self.show_file(selected)
        self._refresh_result_actions()
        self.result_tabs.setCurrentIndex(
            2
            if observation.get("tool")
            in ("hypergraph_plot", "hypergraph_editor", "combinatorial_plot", "graph_layout")
            else 0
        )

        self._show_prepared_graph(self.result_tabs.currentIndex())

    def _refresh_result_actions(self):
        graphs = self._result_graphs()
        ready = self.thread is None
        self.graph_result_actions.setVisible(bool(graphs))
        self.preview_graph_button.setEnabled(bool(graphs) and ready)
        self.result_graph_button.setEnabled(bool(graphs) and ready)
        self.result_drawing_button.setEnabled(bool(graphs) and ready)
        if graphs:
            self.result_graph_note.setText(
                graphs[0][0]
                + " · "
                + ("普通图" if graphs[0][1].graph_type == "graph" else "超图")
                + (" · 共" + str(len(graphs)) + "幅" if len(graphs) > 1 else "")
            )
        schematic = bool(
            self.observation
            and self.observation.get("ok")
            and self.observation.get("tool") == "hypergraph_schematic"
        )
        self.layout_button.setVisible(schematic)
        self.layout_button.setText("编辑论文示意图")
        self.layout_button.setEnabled(schematic and ready)
        if self.file_selector.count():
            self.save_attachment.setEnabled(self.file_selector.currentIndex() >= len(graphs))
        else:
            self.save_attachment.setEnabled(False)

    def show_file(self, index):
        self._pending_preview = False
        graphs = self._result_graphs()
        if 0 <= index < len(graphs):
            try:
                self.result_canvas.set_graph(graphs[index][1])
                for vertex in self.result_canvas.vertices:
                    vertex.setFlag(vertex.GraphicsItemFlag.ItemIsMovable, False)
                self.result_canvas.show()
                self.image.hide()
                self.file_text.hide()
                self.save_attachment.setEnabled(False)
            except (ValueError, TypeError) as error:
                self.result_canvas.hide()
                self.image.show()
                self.image.original = None
                self.image.setText("结构预览未生成：" + str(error))
            return
        index -= len(graphs)
        self.result_canvas.hide()
        self.image.show()
        self.save_attachment.setEnabled(0 <= index < len(self._files))
        if not 0 <= index < len(self._files):
            return
        path = self._files[index]
        try:
            if path not in self.workspace.artifacts(self.observation):
                raise ValueError("附件不属于当前计算")
        except Exception as exc:
            self.image.original = None
            self.image.setText("附件验证未通过：" + str(exc))
            self.file_text.hide()
            return
        self.file_text.hide()
        if path.suffix.lower() in (".png", ".svg", ".jpg", ".jpeg"):
            self.image.show_image(path)
        elif path.suffix.lower() in (".tex", ".json", ".txt"):
            self.image.original = None
            self.image.setRawText(path.name)
            with path.open("r", encoding="utf-8") as stream:
                text = stream.read(100000)
            self.file_text.setPlainText(text)
            self.file_text.show()
        elif path.suffix.lower() == ".html":
            self.image.original = None
            self.image.setText(
                "可点击下方“桌面布局编辑器”直接拖动顶点。\n已有HTML文件也可保存；桌面版不会自动打开浏览器。"
            )
        else:
            self.image.original = None
            self.image.setText("可保存此附件后使用相应程序查看。")

    def save_file(self):
        index = self.file_selector.currentIndex() - len(self._result_graphs())
        if not 0 <= index < len(self._files):
            return
        source = self._files[index]
        path, _ = QFileDialog.getSaveFileName(self, "保存附件", source.name)
        if not path:
            return
        try:
            if source not in self.workspace.artifacts(self.observation):
                raise ValueError("附件验证未通过")
            target = safe_path(path)
            if target == source.resolve():
                return
            with staged_file(target, overwrite=True) as temporary:
                temporary.write_bytes(source.read_bytes())
            self.statusBar().showMessage("已保存：" + str(target))
        except Exception as exc:
            QMessageBox.warning(self, "保存未完成", str(exc))

    def open_layout(self):
        if not self.observation:
            return
        try:
            if self.observation.get("tool") == "hypergraph_schematic":
                from graph_research.schematics import SchematicDocument

                self.open_schematic(SchematicDocument(self.observation["arguments"]["diagram"]))
                return
            from .layout import LayoutDialog

            arguments = copy.deepcopy(self.observation["arguments"])
            result = self.observation.get("result")
            if self.observation.get("tool") == "graph_layout":
                arguments = {
                    "edges": copy.deepcopy(result["edges"]),
                    "vertices": copy.deepcopy(result["vertices"]),
                    "positions": copy.deepcopy(result["positions"]),
                    "seed": arguments.get("seed", 42),
                }
            if "positions" not in arguments and isinstance(result, dict) and "positions" in result:
                arguments["positions"] = copy.deepcopy(result["positions"])
            dialog = LayoutDialog(arguments, self)
            dialog.positions_ready.connect(self.use_layout)
            dialog.exec()
        except Exception as exc:
            QMessageBox.warning(self, "布局编辑器未打开", str(exc))

    def use_layout(self, arguments):
        target = "graph_tikz" if all(len(edge) == 2 for edge in arguments["edges"]) else "hypergraph_tikz"
        self._dispatch_graph_call((target, arguments, []))

    def save_json_record(self):
        if self.observation is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存完整结果", "计算结果.json", "JSON (*.json)")
        if path:
            try:
                self.workspace.save_record(self.observation, path)
                self.statusBar().showMessage("结果已保存：" + path)
            except Exception as exc:
                QMessageBox.warning(self, "保存未完成", str(exc))

    def clear_result(self):
        self._pending_preview = False
        self.observation = None
        self.raw.clear()
        self.result_title.setText("计算结果")
        self.result_graph_button.setEnabled(False)
        self.result_canvas.hide()
        self.image.show()
        self.result_drawing_button.setEnabled(False)
        self.graph_result_actions.hide()
        self._clear_overview()
        self._preview_source = None
        self._preview_graphs = []
        self.result_tabs.setCurrentIndex(0)
        self.save_json.setEnabled(False)
        self.save_attachment.setEnabled(False)
        self.overview_layout.addWidget(label("开始你的第一次计算", "sectionTitle"))
        self.overview_layout.addWidget(
            label(
                "从左侧选择工具，填写参数或填入示例，点击“开始计算”。\n完成后可在这里查看指标、数据表、图像与原始记录。",
                "muted",
            )
        )
        self._table_fields = {}
        self.result_table.set_fields({})
        self._files = []
        self.file_selector.clear()
        self.image.original = None
        self.image.setText("计算图形会在这里显示")
        self.file_text.hide()
        self.layout_button.setEnabled(False)

    def open_results_center(self):
        from .results_center import ResultsCenter

        dialog = ResultsCenter(self.workspace, self)
        dialog.exec()
        dialog.deleteLater()

    def results_updated(self):
        if self.thread is not None:
            return
        try:
            path = self.workspace.session.directory
            if not (path / "session.json").is_file():
                return
            document, _ = read_json(path / "session.json", max_bytes=16 * 1024 * 1024)
            if document.get("cleared"):
                self.workspace.new_session()
            else:
                self.workspace.open_session(path)
            self._restore_results()
        except (OSError, ValueError, RuntimeError) as error:
            self.statusBar().showMessage(str(error))

    def open_schematic(self, scene=None):
        if self.thread is not None:
            return
        from .schematic import SchematicDialog
        from graph_research.schematics import SchematicDocument, template, from_graph

        try:
            if scene is None and getattr(self, "current_tool", None) == "hypergraph_schematic":
                try:
                    scene = SchematicDocument(self.collect_arguments()["diagram"])
                except (ValueError, jsonschema.ValidationError):
                    scene = template("blank")
            if scene is None and getattr(self, "input_graph", None) is not None:
                try:
                    scene = from_graph(self.input_graph)
                except ValueError:
                    scene = template("blank")
            dialog = SchematicDialog(scene or template("blank"), self)

            def prepared(value):
                self._dispatch_graph_call(
                    (
                        "hypergraph_schematic",
                        {
                            "diagram": value.to_dict(),
                            "vertex_labels": dialog.canvas.vertex_labels.isChecked(),
                        },
                        [],
                    )
                )

            def expanded(graph):
                self.workspace.graph_library.set_current(graph)
                self.input_graph = graph
                self._schematic_graph_ready(graph)

            dialog.diagram_ready.connect(prepared)
            dialog.graph_ready.connect(expanded)
            dialog.exec()
            dialog.deleteLater()
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "示意图尚未应用", str(error))

    def open_folder(self):
        self.workspace.session.directory.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.workspace.session.directory)))

    def closeEvent(self, event):
        if self.thread is not None:
            self.close_after = True
            self.cancel_calculation()
            event.ignore()
        else:
            event.accept()
