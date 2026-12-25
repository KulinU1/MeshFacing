"""Colours, stylesheet and small widget factories shared by every window."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout

ASSETS = (Path(__file__).resolve().parent / 'assets').as_posix()

INK = '#1b2430'
MUTED = '#647184'
LINE = '#e1e5eb'
ACCENT = '#2563db'
# The renderer paints screenshots on this exact colour, so images blend in.
CANVAS = '#f4f6f8'

STATUS = {
    '未处理': '#647184', '排队中': '#7a5bc0', '处理中': '#2563db', '本批完成': '#12805c',
    '已处理': '#12805c', '历史已处理': '#647184', '人工校正': '#2563db',
    '文件变更': '#a85b00', '处理失败': '#c2371f',
}

CSS = """
QWidget {font-family:'Microsoft YaHei UI'; font-size:13px; color:%(INK)s}
QMainWindow, QDialog, QMessageBox {background:white}
QToolTip {background:%(INK)s; color:white; border:0; padding:5px 7px}

QFrame#header {background:white; border:0; border-bottom:1px solid %(LINE)s}
QFrame#sidebar {background:#fafbfc; border:0; border-right:1px solid %(LINE)s}
QFrame#footer {background:#fafbfc; border:0; border-top:1px solid %(LINE)s}
QFrame#panel {background:#fafbfc; border:1px solid %(LINE)s; border-radius:8px}
QFrame#selection {background:#e9f0fd; border:0; border-radius:6px}
QFrame#drop {background:#fafbfc; border:2px dashed #c5cdd8; border-radius:10px}
QFrame#drop[active="true"] {background:#e9f0fd; border-color:%(ACCENT)s}

QLabel#title {font-weight:700; font-size:17px}
QLabel#section {font-weight:700}
QLabel#muted {color:%(MUTED)s; font-size:12px}
QLabel#preview {background:%(CANVAS)s; border-radius:8px; color:%(MUTED)s}

QFrame#banner {border:0; border-radius:6px; background:#eef2f7}
QFrame#banner[kind="danger"] {background:#fdeeea}
QFrame#banner[kind="warn"] {background:#fff3de}
QFrame#banner[kind="danger"] QLabel {color:#9c2a16}
QFrame#banner[kind="warn"] QLabel {color:#7d4400}

QPushButton {background:white; border:1px solid #cfd6df; border-radius:6px; padding:6px 12px}
QPushButton:hover {background:#f3f6fa; border-color:#aab5c3}
QPushButton:pressed {background:#e6ebf2}
QPushButton:focus {border-color:%(ACCENT)s}
QPushButton:disabled {background:#f5f6f8; color:#9aa4b1; border-color:#e6e9ee}
QPushButton#main {background:%(ACCENT)s; color:white; border-color:%(ACCENT)s; font-weight:600}
QPushButton#main:hover {background:#1d53bd; border-color:#1d53bd}
QPushButton#main:pressed {background:#17459f}
QPushButton#main:focus {border-color:#0f3278}
QPushButton#main:disabled {background:#e4e8ee; color:#8f9aa8; border-color:#e4e8ee}
QPushButton#quiet {background:transparent; border-color:transparent; padding:5px 8px; color:#3d4a5a}
QPushButton#quiet:hover {background:#e9edf2}
QPushButton#quiet:checked {background:#e2e7ee}
QPushButton#quiet:focus {border-color:%(ACCENT)s}
QPushButton#quiet:disabled {color:#a9b2bd}
QPushButton#menu::menu-indicator {image:url(%(ASSETS)s/down.svg); width:10px; height:10px;
    subcontrol-origin:padding; subcontrol-position:right center; right:6px}
QPushButton#menu {background:transparent; border-color:transparent; padding:5px 22px 5px 8px; color:#3d4a5a}
QPushButton#menu:hover {background:#e9edf2}
QPushButton#menu:focus {border-color:%(ACCENT)s}
QPushButton#tab {background:transparent; border:0; border-bottom:2px solid transparent; border-radius:0;
                 padding:6px 2px; margin-right:16px; color:%(MUTED)s}
QPushButton#tab:hover {color:%(INK)s}
QPushButton#tab:checked {color:%(INK)s; font-weight:600; border-bottom-color:%(ACCENT)s}
QPushButton#tab:focus {color:%(ACCENT)s}
QPushButton#chip {background:transparent; border:1px solid #d5dbe3; border-radius:9px; padding:3px 10px; font-size:12px}
QPushButton#chip:hover {background:#eef1f5}
QPushButton#chip:checked {background:%(INK)s; border-color:%(INK)s; color:white}
QPushButton#chip:focus {border-color:%(ACCENT)s}
QPushButton#choice:checked {background:#e9f0fd; color:#1b50b8; border-color:#7ea4ec; font-weight:600}

QLineEdit, QComboBox, QDoubleSpinBox {background:white; border:1px solid #cfd6df; border-radius:6px; padding:6px 8px;
    selection-background-color:%(ACCENT)s; selection-color:white}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus {border-color:%(ACCENT)s}
QLineEdit:disabled, QComboBox:disabled, QDoubleSpinBox:disabled {background:#f5f6f8; color:#9aa4b1}
QComboBox::drop-down {border:0; width:24px}
QComboBox::down-arrow {image:url(%(ASSETS)s/down.svg); width:12px; height:12px}
QComboBox QAbstractItemView {background:white; border:1px solid #cfd6df; outline:0; padding:3px;
    selection-background-color:#e9f0fd; selection-color:%(INK)s}
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {subcontrol-origin:border; width:20px; border:0; background:transparent}
QDoubleSpinBox::up-button {subcontrol-position:top right}
QDoubleSpinBox::down-button {subcontrol-position:bottom right}
QDoubleSpinBox::up-arrow {image:url(%(ASSETS)s/up.svg); width:10px; height:10px}
QDoubleSpinBox::down-arrow {image:url(%(ASSETS)s/down.svg); width:10px; height:10px}

QMenu {background:white; border:1px solid #cfd6df; padding:4px}
QMenu::item {padding:6px 26px 6px 12px; border-radius:4px}
QMenu::item:selected {background:#e9f0fd}
QMenu::item:disabled {color:#a0a9b5}
QMenu::separator {height:1px; background:%(LINE)s; margin:4px 6px}
QMenu::indicator {width:14px; height:14px; margin-left:6px}

/* Opaque, as Fusion derives the checkbox colours from this background. */
QTreeWidget {background:#fafbfc; border:0; outline:none}
QTreeWidget::item {padding:6px 2px}
QTreeWidget::item:hover {background:#eff2f6}
QTreeWidget::item:selected {background:#dfe9fc; color:%(INK)s}
QHeaderView {background:transparent}
QHeaderView::section {background:transparent; color:%(MUTED)s; border:0; border-bottom:1px solid %(LINE)s; padding:5px 4px; font-size:12px}
QPlainTextEdit {background:white; border:1px solid %(LINE)s; border-radius:6px; font-size:12px}

QProgressBar {border:0; background:#dde3ea; border-radius:2px}
QProgressBar::chunk {background:%(ACCENT)s; border-radius:2px}
QSplitter::handle {background:transparent}
QScrollBar:vertical {background:transparent; width:10px; margin:0}
QScrollBar::handle:vertical {background:#c6ced8; border-radius:4px; min-height:28px; margin:1px}
QScrollBar::handle:vertical:hover {background:#a3aebb}
QScrollBar::add-line, QScrollBar::sub-line {width:0; height:0}
QScrollBar::add-page, QScrollBar::sub-page {background:transparent}
""" % globals()


def apply_theme(app):
    """Use the light design even when Windows is in dark mode, as previews are light."""
    app.setStyle('Fusion')
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    palette = app.palette()
    palette.setColor(QPalette.PlaceholderText, QColor('#8a95a3'))
    palette.setColor(QPalette.Highlight, QColor(ACCENT))
    app.setPalette(palette)
    app.setStyleSheet(CSS)


def box(vertical=False, gap=8, margins=(0, 0, 0, 0)):
    layout = QVBoxLayout() if vertical else QHBoxLayout()
    layout.setSpacing(gap)
    layout.setContentsMargins(*margins)
    return layout


def label(text='', style=''):
    obj = QLabel(text)
    obj.setObjectName(style)
    obj.setTextFormat(Qt.PlainText)
    return obj


def button(text, fn, style='', tip=''):
    b = QPushButton(text)
    b.setObjectName(style)
    b.setToolTip(tip)
    b.clicked.connect(lambda checked=False: fn())
    return b


def restyle(widget, **properties):
    """Set dynamic properties or the object name and re-evaluate the stylesheet."""
    name = properties.pop('name', widget.objectName())
    if name == widget.objectName() and all(widget.property(k) == v for k, v in properties.items()):
        return
    widget.setObjectName(name)
    for key, value in properties.items():
        widget.setProperty(key, value)
    for w in [widget, *widget.findChildren(QLabel)]:
        w.style().unpolish(w)
        w.style().polish(w)
