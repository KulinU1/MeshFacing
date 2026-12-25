"""Reusable pieces of the main window. None of them know about jobs or files on disk."""
from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPixmapCache, QPolygon, QTransform
from PySide6.QtWidgets import QFrame, QLabel, QLayout, QSizePolicy, QWidget

from theme import ACCENT, box, button, label, restyle


def load_pixmap(file):
    """Screenshots never change once written, so decoded images can be shared."""
    pix = QPixmapCache.find(file)
    if pix is None or pix.isNull():
        pix = QPixmap(file)
        if not pix.isNull():
            QPixmapCache.insert(file, pix)
    return pix


def roll_button(sign, callback):
    text = '左旋 90°' if sign == 1 else '右旋 90°'
    b = button('', callback, tip=text + '（仅预览，点“设为正面”后才写回）')
    b.setFixedSize(32, 32)
    b.setStyleSheet('padding:0')
    b.setAccessibleName(text)
    icon = QPixmap(72, 72)
    icon.fill(Qt.transparent)
    p = QPainter(icon)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(3, 3)
    if sign < 0:
        p.translate(24, 0)
        p.scale(-1, 1)
    p.setPen(QPen(QColor('#3d4a5a'), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawArc(4, 4, 16, 16, 165 * 16, -282 * 16)
    p.drawPolyline(QPolygon([QPoint(3, 4), QPoint(4, 10), QPoint(10, 9)]))
    p.end()
    b.setIcon(QIcon(icon))
    b.setIconSize(QSize(18, 18))
    return b


class Preview(QLabel):
    tapped = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName('preview')
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumSize(130, 130)
        self.src = None

    def load(self, file, turns=0):
        self.show_pixmap(load_pixmap(file) if file else None, turns)

    def show_pixmap(self, pix, turns=0):
        if turns and pix:
            pix = pix.transformed(QTransform().rotate(-90 * turns))
        self.src = pix
        self.setCursor(Qt.PointingHandCursor if pix and not pix.isNull() else Qt.ArrowCursor)
        self.redraw()

    def redraw(self):
        if self.src and not self.src.isNull():
            # Scale in physical pixels to stay sharp on scaled displays.
            ratio = self.devicePixelRatioF()
            pix = self.src.scaled((self.size() - QSize(20, 20)) * ratio, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pix.setDevicePixelRatio(ratio)
            self.setPixmap(pix)
        else:
            self.setText('暂无截图')

    def resizeEvent(self, event):
        self.redraw()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.src and not self.src.isNull():
            self.tapped.emit()


class FlowLayout(QLayout):
    """Left to right, wrapping onto new lines."""

    def __init__(self, gap=6):
        super().__init__()
        self.rows = []
        self.gap = gap
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self.rows.append(item)

    def count(self):
        return len(self.rows)

    def itemAt(self, i):
        return self.rows[i] if 0 <= i < len(self.rows) else None

    def takeAt(self, i):
        return self.rows.pop(i) if 0 <= i < len(self.rows) else None

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.arrange(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self.arrange(rect, True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self.rows:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        return size

    def arrange(self, rect, move):
        x, y, line = rect.x(), rect.y(), 0
        for item in self.rows:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            if line and x + hint.width() > rect.right() + 1:
                x, y, line = rect.x(), y + line + self.gap, 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self.gap
            line = max(line, hint.height())
        return y + line - rect.y()


class ScopeBar(QWidget):
    """Status filter. Only states that occur are offered, each with its count."""
    currentIndexChanged = Signal(int)

    def __init__(self, names):
        super().__init__()
        self.names = names
        self.index = 0
        flow = FlowLayout()
        self.setLayout(flow)
        self.chips = []
        for i, name in enumerate(names):
            chip = button(name, lambda i=i: self.setCurrentIndex(i), 'chip')
            chip.setCheckable(True)
            flow.addWidget(chip)
            self.chips.append(chip)
        self.set_counts({}, 0)

    def currentIndex(self):
        return self.index

    def currentText(self):
        return self.names[self.index]

    def setCurrentText(self, name):
        self.setCurrentIndex(self.names.index(name))

    def setCurrentIndex(self, i):
        changed = i != self.index
        self.index = i
        self.sync()
        if changed:
            self.currentIndexChanged.emit(i)

    def set_counts(self, counts, total):
        self.counts = [total] + [counts.get(n, 0) for n in self.names[1:]]
        self.sync()

    def sync(self):
        for i, chip in enumerate(self.chips):
            chip.setText(f'{self.names[i]} {self.counts[i]}')
            chip.setChecked(i == self.index)
            chip.setVisible(bool(i == 0 or self.counts[i] or i == self.index))
        self.updateGeometry()


class Banner(QFrame):
    """What is wrong with the selected asset, and the one action that fixes it."""

    def __init__(self):
        super().__init__()
        self.setObjectName('banner')
        line = box(margins=(12, 7, 7, 7))
        self.setLayout(line)
        self.text = label()
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        line.addWidget(self.text, 1)
        self.action = button('', lambda: self.callback())
        line.addWidget(self.action)
        self.callback = lambda: None
        self.hide()

    def present(self, kind, text, title='', callback=None, enabled=True):
        restyle(self, kind=kind)
        self.text.setText(text)
        self.action.setText(title)
        self.action.setVisible(bool(title))
        self.action.setEnabled(enabled)
        self.callback = callback or (lambda: None)
        self.show()


class DropZone(QFrame):
    def __init__(self, choose_dir, choose_files):
        super().__init__()
        self.setObjectName('drop')
        col = box(True, 10, (40, 40, 40, 40))
        self.setLayout(col)
        col.addStretch()
        for text, style in (('把模型文件夹、FBX 或 ZIP 拖到这里', 'title'),
                            ('会自动包含子目录。此时只扫描，不会改动文件。', 'muted')):
            line = label(text, style)
            line.setAlignment(Qt.AlignCenter)
            col.addWidget(line)
        col.addSpacing(8)
        row = box()
        col.addLayout(row)
        row.addStretch()
        self.buttons = [button('选择文件夹', choose_dir, 'main'), button('选择文件', choose_files)]
        for b in self.buttons:
            row.addWidget(b)
        row.addStretch()
        col.addStretch()

    def highlight(self, on):
        restyle(self, active='true' if on else 'false')
