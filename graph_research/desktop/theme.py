"""Shared native palette, stylesheet and application icon."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap

STYLE = """
QMainWindow,QDialog{background:#f3f6f8;color:#20353f;font-family:"Microsoft YaHei";font-size:13px}
QWidget{font-family:"Microsoft YaHei";font-size:13px}
QLabel{color:#263e47}
QLabel#brand{color:#eef7f7;font-size:19px;font-weight:600}
QFrame#sidebar{background:#18323c;border-radius:0}
QFrame#sidebar QLabel{color:#b5cbd2}
QFrame#sidebar QLabel#brand{color:#f3fcfb;font-weight:600}
QTreeWidget#tools{background:transparent;border:none;color:#e5eff1;font-size:13px;outline:0}
QTreeWidget#tools::item{padding:7px 4px;border:none}
QTreeWidget#tools::item:selected{background:#30535d;color:white}
QTreeWidget#tools::item:hover{background:#25464f}
QListWidget#recent{background:transparent;color:#d5e5e9;border:none;outline:0}
QListWidget#recent::item{padding:7px 4px;border-radius:4px}
QListWidget#recent::item:selected{background:#30535d;color:white}
QFrame#panel,QFrame#metric{background:white;border:1px solid #dfe8eb;border-radius:10px}
QFrame#metric{background:#f5f9f9}
QLabel#title{font-size:22px;font-weight:600;color:#19363c}
QLabel#sectionTitle{font-size:17px;font-weight:600}
QLabel#muted{color:#647c85;font-size:12px}
QLabel#value{font-size:24px;color:#126c62;font-weight:600}
QToolButton{border:none;background:transparent;color:#617b84;padding:3px 0;text-align:left}
QToolButton:hover{color:#176f65}
QPushButton{background:white;border:1px solid #ccdce1;border-radius:6px;padding:7px 10px;color:#27434d}
QPushButton:hover{background:#eaf3f2}
QPushButton:disabled{color:#99aaaf;background:#f0f3f4;border-color:#e1e6e8}
QPushButton#primary{background:#176f65;color:white;border-color:#176f65;font-weight:600}
QPushButton#primary:hover{background:#115e56}
QPushButton#stop{color:#aa483e;border-color:#dcbfb9}
QLineEdit,QComboBox,QPlainTextEdit{background:white;border:1px solid #cddce1;border-radius:5px;padding:7px;color:#243e49;selection-background-color:#c0e0d6}
QPushButton#primary:disabled{background:#b5cbc5;color:#f8fbfa;border-color:#b5cbc5}
QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus{border-color:#248d7e}
QLineEdit:disabled,QComboBox:disabled,QPlainTextEdit:disabled{color:#8a9ca3;background:#f1f4f5}
QFrame#sidebar QScrollBar:vertical{background:#18323c;width:8px;margin:0}
QFrame#sidebar QScrollBar::handle:vertical{background:#54727c;border-radius:4px;min-height:28px}
QFrame#sidebar QScrollBar::add-line:vertical,QFrame#sidebar QScrollBar::sub-line:vertical{height:0}
QFrame#sidebar QScrollBar::add-page:vertical,QFrame#sidebar QScrollBar::sub-page:vertical{background:none}
QFrame#sidebar QLineEdit:focus{border:1px solid #8ad6c4}
QFrame#sidebar QPushButton{background:#25464f;color:white;border:1px solid #45626a}
QFrame#sidebar QPushButton:hover{background:#30535d}
QFrame#sidebar QPushButton:disabled{color:#91a9ae}
QFrame#sidebar QLineEdit{background:#25464f;color:white;border:1px solid #3c5f68}
QScrollArea{background:transparent;border:none}
QTabWidget::pane{border:1px solid #dee7eb;background:white;border-radius:7px}
QTabBar::tab{padding:8px 11px;margin-right:3px;color:#5a737d;background:#e9f0f3;border-top-left-radius:5px;border-top-right-radius:5px}
QTabBar::tab:selected{background:white;color:#126e63;font-weight:600}
QTableView{background:white;border:1px solid #e0e8ec;gridline-color:#e4ebee;selection-background-color:#ddf0e9;selection-color:#183d35}
QHeaderView::section{background:#f0f5f7;padding:7px;border:none;border-bottom:1px solid #dce6ea;color:#536d79}
QProgressBar{border:none;background:#e4eeed;height:5px;border-radius:2px}
QProgressBar::chunk{background:#3d9988;border-radius:2px}
QLabel#notice{color:#98432d;background:#fff3e9;padding:6px;border-radius:4px}
QPlainTextEdit#json{font-family:Consolas,"Microsoft YaHei";font-size:14px}
QWidget#paper{background:#ffffff}
QMenuBar{background:#f7fafb;padding:4px;color:#344f5a}
QStatusBar{background:#eef3f5;color:#5b747f}
QSplitter::handle{background:transparent;width:8px}

"""


def app_icon():
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor("#183c43"))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#a7e3cc"), 3))
    points = [(16, 46), (17, 18), (45, 15), (47, 45), (31, 32)]
    for a, b in [(0, 1), (1, 2), (2, 3), (3, 0), (0, 4), (2, 4)]:
        painter.drawLine(*points[a], *points[b])
    painter.setBrush(QColor("#e8fff5"))
    painter.setPen(Qt.PenStyle.NoPen)
    for x, y in points:
        painter.drawEllipse(x - 4, y - 4, 8, 8)
    painter.end()
    return QIcon(pixmap)


def desktop_palette():
    palette = QPalette()
    for role, color in [
        (QPalette.ColorRole.Window, "#f3f6f8"),
        (QPalette.ColorRole.WindowText, "#20353f"),
        (QPalette.ColorRole.Base, "#ffffff"),
        (QPalette.ColorRole.AlternateBase, "#f2f7f8"),
        (QPalette.ColorRole.Text, "#243e49"),
        (QPalette.ColorRole.Button, "#f5f8fa"),
        (QPalette.ColorRole.ButtonText, "#27434d"),
        (QPalette.ColorRole.Highlight, "#b7ddcf"),
        (QPalette.ColorRole.HighlightedText, "#173f35"),
        (QPalette.ColorRole.ToolTipBase, "#ffffff"),
        (QPalette.ColorRole.ToolTipText, "#20353f"),
    ]:
        palette.setColor(role, QColor(color))
    return palette
