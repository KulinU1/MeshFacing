"""MeshFacing desktop window. Every file operation runs in a separate worker process."""
import json, os, shutil, sys, time, uuid
from pathlib import Path

os.environ.update(MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
if __name__ == '__main__' and sys.argv[1:2] == ['--worker']:
    # Leave before importing Qt, which the worker does not need.
    from desktop_worker import worker
    sys.exit(worker(Path(sys.argv[2])))

from collections import Counter
from contextlib import closing
from copy import deepcopy

from PySide6.QtCore import QDir, QProcess, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QIcon, QImage, QKeySequence, QPainter,
    QPixmapCache, QShortcut)
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFileDialog, QFrame, QHeaderView, QLineEdit,
    QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QSizePolicy, QSplitter, QStackedWidget,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from catalog import database, lookup, migrate, put
from size_panel import SizePanel
from theme import CSS, STATUS, apply_theme, box, button, label, restyle
from version import VERSION
from view_axes import FACES, front_matrix
from widgets import Banner, DropZone, Preview, ScopeBar, roll_button

DONE = ('已处理', '人工校正')
BUSY = ('处理中', '排队中')
EDITS = ('rotate', 'resize')
ACTIONS = {'sync': '同步各档', 'auto': '自动校正', 'retry': '重新识别', 'rotate': '写回朝向',
           'resize': '写回尺寸', 'capture': '恢复截图'}


def launch(path):
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def duration(seconds):
    if seconds < 60:
        return '不到 1 分钟'
    minutes = round(seconds / 60)
    return f'{minutes} 分钟' if minutes < 60 else f'{minutes // 60} 小时 {minutes % 60} 分钟'


def levels_of(record):
    return record.get('levels') or [record]


class Window(QMainWindow):
    states = ['全部', '未处理', '本批完成', '历史已处理', '人工校正', '文件变更', '处理失败', '处理中', '排队中']

    def __init__(self, storage=None):
        super().__init__()
        self.setWindowTitle(f'MeshFacing {VERSION}')
        self.resize(1330, 840)
        self.setMinimumSize(1000, 680)
        self.setAcceptDrops(True)
        QPixmapCache.setCacheLimit(128 * 1024)

        self.home = storage or Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
        self.home.mkdir(parents=True, exist_ok=True)
        self.logfile = self.home / '处理日志.txt'
        self.index = self.home / 'last.json'
        self.source = self.home / 'selection.json'
        self.batchfile = self.home / 'latest_batch.txt'
        self.settingsfile = self.home / 'settings.json'
        self.settings = self.read_json(self.settingsfile, {})
        self.latest = self.batchfile.read_text(encoding='utf8') if self.batchfile.exists() else ''

        # Writer: one process at a time, fed from the queue.
        self.queue = []
        self.process = None
        self.running = (None, '')
        self.batch_id = None
        self.write_after_scan = False
        self.closing = False
        self.total = self.done = self.failed = 0
        # Read-only helpers that may run beside the writer.
        self.preview_proc = None
        self.preview_item = None
        self.measuring = None
        self.measure_error = None

        self.filelist = []
        self.edited_rows = set()
        self.problems = {}
        self.flips = [0] * 3
        self.turns = [0] * len(FACES)
        self.last_face = 0

        self.measure_timer = QTimer(self, singleShot=True)
        self.measure_timer.timeout.connect(self.measure)
        self.progress_timer = QTimer(self, interval=300)
        self.progress_timer.timeout.connect(self.scan_progress)
        self.tick_timer = QTimer(self, singleShot=True)
        self.tick_timer.timeout.connect(self.show_selection)

        base = QWidget()
        self.setCentralWidget(base)
        outer = box(True, 0)
        base.setLayout(outer)
        outer.addWidget(self.build_header())
        self.body = QStackedWidget()
        outer.addWidget(self.body, 1)
        empty = QWidget()
        page = box(True, margins=(28, 24, 28, 24))
        empty.setLayout(page)
        self.drop = DropZone(self.choose_dir, self.choose_files)
        page.addWidget(self.drop)
        self.body.addWidget(empty)
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(5)
        split.addWidget(self.build_sidebar())
        split.addWidget(self.build_review())
        split.setStretchFactor(1, 1)
        split.setSizes([360, 970])
        self.body.addWidget(split)
        outer.addWidget(self.build_footer())
        self.controls = [self.path, self.pickdir, self.pickfiles, self.scan, self.start, self.run_checked,
                         self.force_checked, self.retry_failed, *self.drop.buttons]

        for keys, fn in (('Ctrl+O', self.pickdir.click), ('F5', self.scan.click), ('Ctrl+F', self.focus_search),
                         ('Ctrl+L', self.logtoggle.click), ('Ctrl+E', self.pose.click),
                         ('Ctrl+Up', lambda: self.step(-1)), ('Ctrl+Down', lambda: self.step(1))):
            QShortcut(QKeySequence(keys), self, activated=fn)

        self.refresh()
        self.restore_session()
        self.show_body()

    # ---- layout -------------------------------------------------------------

    def build_header(self):
        frame = QFrame(objectName='header')
        line = box(margins=(18, 11, 18, 11))
        frame.setLayout(line)
        line.addWidget(label('MeshFacing', 'title'))
        line.addSpacing(10)
        self.path = QLineEdit(placeholderText='模型文件夹，或把文件夹、FBX、ZIP 拖进窗口')
        self.path.textEdited.connect(lambda _: self.filelist.clear())
        self.path.returnPressed.connect(lambda: self.batch(False))
        self.pickdir = button('选择文件夹', self.choose_dir, tip='Ctrl+O')
        self.pickfiles = button('选择文件', self.choose_files)
        self.scan = button('重新扫描', lambda: self.batch(False), tip='只读取，不改动文件（F5）')
        self.start = button('处理新增', self.batch, 'main',
                            '重新扫描，然后处理全部未处理的资产，不受列表筛选影响。写回前会再次确认。')
        line.addWidget(self.path, 1)
        for w in (self.pickdir, self.pickfiles, self.scan, self.start):
            line.addWidget(w)
        return frame

    def build_sidebar(self):
        frame = QFrame(objectName='sidebar')
        frame.setMinimumWidth(290)
        col = box(True, 9, (14, 14, 10, 12))
        frame.setLayout(col)
        self.search = QLineEdit(placeholderText='搜索名称、路径或状态', clearButtonEnabled=True)
        self.search.setToolTip('Ctrl+F')
        self.search.textChanged.connect(self.filter)
        col.addWidget(self.search)
        self.scope = ScopeBar(self.states)
        self.scope.currentIndexChanged.connect(self.filter)
        col.addWidget(self.scope)
        self.retry_failed = button('重试全部失败项', lambda: self.subset('failed'))
        self.retry_failed.hide()
        col.addWidget(self.retry_failed)

        line = box()
        col.addLayout(line)
        self.tick_all = QCheckBox('全选')
        self.tick_all.setToolTip('勾选当前列表中显示的全部物品')
        self.tick_all.clicked.connect(self.tick)
        line.addWidget(self.tick_all)
        line.addStretch()
        self.count = label('', 'muted')
        line.addWidget(self.count)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['物品 / 档次', '状态'])
        self.tree.setUniformRowHeights(True)
        self.tree.setTextElideMode(Qt.ElideMiddle)
        head = self.tree.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        head.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.currentItemChanged.connect(self.select)
        self.tree.itemChanged.connect(lambda *_: self.tick_timer.start(0))
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.context_menu)
        col.addWidget(self.tree, 1)

        self.selection = QFrame(objectName='selection')
        line = box(gap=6, margins=(10, 6, 6, 6))
        self.selection.setLayout(line)
        self.selected = label()
        line.addWidget(self.selected, 1)
        self.run_checked = button('处理', lambda: self.subset('checked'), 'main',
                                  '处理勾选的未处理、失败和变更项，跳过已处理与人工校正')
        self.force_checked = button('强制重算', lambda: self.subset('force'),
                                    tip='重新识别全部勾选项，会覆盖人工校正')
        line.addWidget(self.run_checked)
        line.addWidget(self.force_checked)
        line.addWidget(button('取消', lambda: self.tick(False), 'quiet'))
        self.selection.hide()
        col.addWidget(self.selection)
        return frame

    def build_review(self):
        frame = QWidget()
        frame.setMinimumWidth(560)
        col = box(True, 10, (18, 12, 18, 12))
        frame.setLayout(col)

        line = box(gap=6)
        col.addLayout(line)
        self.previous = button('‹', lambda: self.step(-1), 'quiet', '上一个（Ctrl+↑）')
        self.following = button('›', lambda: self.step(1), 'quiet', '下一个（Ctrl+↓）')
        for b in (self.previous, self.following):
            b.setFixedSize(28, 30)
            b.setStyleSheet('font-size:20px; padding:0 0 4px 0')
            line.addWidget(b)
        self.title = label('', 'title')
        self.title.setMinimumWidth(80)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        line.addWidget(self.title, 1)
        self.sync = button('同步各档', lambda: self.change('sync'),
                           tip='以当前档的姿态、轴心与尺寸为准，写回本物品其余档次')
        self.retry = button('重新识别', lambda: self.change('retry'), tip='重新自动判断朝向，保留当前大小')
        self.pose = button('三维调整', lambda: self.change('preview'), 'main', 'Ctrl+E')
        self.more = button('更多', lambda: None, 'menu')
        menu = QMenu(self.more)
        self.export = menu.addAction('保存三视图截图…', self.save)
        self.reveal_action = menu.addAction('在资源管理器中显示', self.reveal)
        self.more.setMenu(menu)
        for b in (self.more, self.sync, self.retry, self.pose):
            line.addWidget(b)

        self.banner = Banner()
        col.addWidget(self.banner)

        line = box(gap=0)
        col.addLayout(line)
        self.tabs = [button('朝向', lambda: self.show_page(0), 'tab'), button('尺寸', lambda: self.show_page(1), 'tab')]
        for i, tab in enumerate(self.tabs):
            tab.setCheckable(True)
            tab.setChecked(not i)
            line.addWidget(tab)
        line.addStretch()
        self.info = label('', 'muted')
        line.addWidget(self.info)

        self.pages = QStackedWidget()
        col.addWidget(self.pages, 1)
        views = QWidget()
        inner = box(True)
        views.setLayout(inner)
        row = box(gap=14)
        inner.addLayout(row, 1)
        self.cards = []
        self.rolls = []
        for i in range(3):
            cell = box(True, 7)
            row.addLayout(cell, 1)
            top = box(gap=5)
            cell.addLayout(top)
            name = label('', 'section')
            flip = button('看对面', lambda i=i: self.flip(i), 'quiet')
            top.addWidget(name, 1)
            top.addWidget(flip)
            pic = Preview()
            pic.tapped.connect(lambda i=i: self.zoom(i))
            cell.addWidget(pic, 1)
            low = box(gap=5)
            cell.addLayout(low)
            rolls = [roll_button(s, lambda s=s, i=i: self.roll_preview(i, s)) for s in (1, -1)]
            apply = button('设为正面', lambda i=i: self.apply_face(i))
            for b in rolls:
                low.addWidget(b)
            low.addWidget(apply, 1)
            self.rolls.append(rolls)
            self.cards.append((name, flip, pic, apply))
        hint = label('旋转按钮只改预览，“设为正面”才写回。切换资产会放弃未应用的旋转。点击图片可放大。', 'muted')
        hint.setWordWrap(True)
        inner.addWidget(hint)
        self.pages.addWidget(views)
        self.sizing = SizePanel()
        self.sizing.requested.connect(self.submit_size)
        self.pages.addWidget(self.sizing)
        return frame

    def build_footer(self):
        frame = QFrame(objectName='footer')
        col = box(True, 8, (18, 7, 12, 7))
        frame.setLayout(col)
        line = box(gap=10)
        col.addLayout(line)
        self.status = label('就绪')
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        line.addWidget(self.status, 3)
        self.bar = QProgressBar(textVisible=False)
        self.bar.setFixedHeight(4)
        self.bar.hide()
        line.addWidget(self.bar, 2)
        self.stop = button('停止', self.cancel)
        self.stop.hide()
        line.addWidget(self.stop)
        line.addWidget(label('写回会直接覆盖源文件，请先备份', 'muted'))
        self.logtoggle = button('日志', self.toggle_log, 'quiet', 'Ctrl+L')
        self.logtoggle.setCheckable(True)
        line.addWidget(self.logtoggle)
        self.logpane = QWidget()
        inner = box(True, 6)
        self.logpane.setLayout(inner)
        self.logbox = QPlainTextEdit(readOnly=True, maximumBlockCount=5000)
        self.logbox.setFixedHeight(150)
        inner.addWidget(self.logbox)
        row = box()
        inner.addLayout(row)
        row.addStretch()
        row.addWidget(button('打开完整日志文件', self.openlog, 'quiet'))
        self.logpane.hide()
        col.addWidget(self.logpane)
        return frame

    def show_body(self):
        self.body.setCurrentIndex(int(self.tree.topLevelItemCount() > 0))

    def toggle_log(self):
        self.logpane.setVisible(self.logtoggle.isChecked())

    # ---- persistence and messages -------------------------------------------

    @staticmethod
    def read_json(path, default):
        try:
            return json.loads(path.read_text(encoding='utf8'))
        except (OSError, ValueError):
            return default

    @staticmethod
    def write_json(path, data):
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
        os.replace(tmp, path)

    def restore_session(self):
        try:
            if self.source.exists():
                previous = json.loads(self.source.read_text(encoding='utf8'))
                self.filelist = list(map(Path, previous['files']))
                self.path.setText(previous['text'])
            if not self.index.exists():
                return
            old = json.loads(self.index.read_text(encoding='utf8'))
            migrate(self.home, [x for a in old for x in levels_of(a) if x.get('prefix')])
            if any(not a.get('levels') and 'output' in a['path'].lower() for a in old):
                from variants import grouped
                old = grouped([b for a in old for b in levels_of(a)])
            for entry in old:
                self.add(entry, entry['status'])
            self.filter()
            if self.items():
                self.tree.setCurrentItem(self.items()[0])
                self.status.setText('已恢复上次的列表。文件如有外部改动，请重新扫描。')
        except Exception as e:
            self.log('无法恢复上次的列表  ' + str(e))

    def save_list(self):
        self.write_json(self.index, [it.data(0, Qt.UserRole) for it in self.items()])

    def log(self, msg):
        self.logbox.appendPlainText(time.strftime('%H:%M:%S') + '   ' + msg)
        with self.logfile.open('a', encoding='utf8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S') + '   ' + msg + '\n')

    def say(self, msg):
        self.status.setText(msg)
        self.log(msg)

    def openlog(self):
        self.logfile.touch(exist_ok=True)
        launch(self.logfile)

    def confirm(self, title, text, action, key=None):
        """Ask before overwriting files. A key lets the user silence routine questions."""
        if key and key in self.settings.get('skip', []):
            return True
        note = QMessageBox(QMessageBox.Question, 'MeshFacing', title, parent=self)
        note.setInformativeText(text)
        go = note.addButton(action, QMessageBox.AcceptRole)
        note.setDefaultButton(note.addButton('取消', QMessageBox.RejectRole))
        # Keep the PySide wrapper alive across exec() and read it before disposal.
        remember = QCheckBox('以后不再提示', note) if key else None
        if remember is not None:
            note.setCheckBox(remember)
        note.exec()
        agreed = note.clickedButton() is go
        skip = agreed and remember is not None and remember.isChecked()
        note.deleteLater()
        if skip:
            self.settings.setdefault('skip', []).append(key)
            self.write_json(self.settingsfile, self.settings)
        return agreed

    # ---- choosing files -----------------------------------------------------

    def choose_dir(self):
        folder = QFileDialog.getExistingDirectory(self, '选择模型文件夹（包含子目录中的 FBX 与 ZIP）', self.path.text())
        if folder:
            self.use_paths([Path(folder)])

    def choose_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, '选择模型', '', '模型 (*.fbx *.zip)')
        if files:
            self.use_paths(list(map(Path, files)))

    def use_paths(self, paths):
        self.filelist = paths if len(paths) > 1 or paths[0].is_file() else []
        self.path.setText(str(paths[0]) if len(paths) == 1 else f'已选 {len(paths)} 项，位于 {paths[0].parent}')
        self.batch(False)

    def dropped(self, event):
        if self.process is not None or self.preview_proc is not None:
            return []
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        return [p for p in paths if p.is_dir() or p.suffix.lower() in ('.fbx', '.zip')]

    def dragEnterEvent(self, event):
        if self.dropped(event):
            event.acceptProposedAction()
            self.drop.highlight(True)

    def dragLeaveEvent(self, event):
        self.drop.highlight(False)

    def dropEvent(self, event):
        self.drop.highlight(False)
        paths = self.dropped(event)
        if paths:
            event.acceptProposedAction()
            self.use_paths(paths)

    def reveal(self):
        a = self.current()
        if a.get('path'):
            QProcess.startDetached('explorer.exe', ['/select,', QDir.toNativeSeparators(a['path'])])

    # ---- asset list ---------------------------------------------------------

    def items(self):
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def root_item(self, it):
        return (it.parent() or it) if it is not None else None

    def current(self):
        it = self.tree.currentItem()
        return it.data(0, Qt.UserRole) if it else {}

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def step(self, offset):
        visible = [it for it in self.items() if not it.isHidden()]
        root = self.root_item(self.tree.currentItem())
        if root in visible:
            i = visible.index(root) + offset
            if 0 <= i < len(visible):
                self.tree.setCurrentItem(visible[i])

    def tick(self, on):
        for it in self.items():
            if not on or not it.isHidden():
                it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        self.show_selection()

    def show_selection(self):
        visible = [it for it in self.items() if not it.isHidden()]
        n = sum(it.checkState(0) == Qt.Checked for it in visible)
        self.selection.setVisible(n > 0)
        self.selected.setText(f'已选 {n} 项')
        self.tick_all.setChecked(bool(n) and n == len(visible))
        self.tick_all.setEnabled(bool(visible))

    def context_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        self.tree.setCurrentItem(it)
        menu = QMenu(self)
        idle = self.process is None and self.preview_proc is None
        a = self.current()
        if a.get('status') == '未处理':
            menu.addAction('处理此项', self.process_current).setEnabled(idle)
        else:
            menu.addAction('重新识别', lambda: self.change('retry')).setEnabled(self.retry.isEnabled())
        menu.addAction('三维调整', lambda: self.change('preview')).setEnabled(self.pose.isEnabled())
        menu.addSeparator()
        menu.addAction('在资源管理器中显示', self.reveal)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def filter(self, *args):
        # Explicit filter/search changes start a fresh view. Worker refreshes
        # keep edited rows in place, even when their status changes.
        if args:
            self.edited_rows.clear()
        text = self.search.text().strip().casefold()
        kind = self.scope.currentText()
        counts = Counter()
        visible = []
        for row, it in enumerate(self.items()):
            a = it.data(0, Qt.UserRole)
            recent = bool(self.latest and a.get('batch') == self.latest)
            state = it.text(1)
            busy = state in BUSY
            if not busy and a['status'] == '已处理':
                state = '本批完成' if recent else '历史已处理'
                self.show_state(it, state)
            manual = a['status'] == '人工校正' and not busy
            if manual:
                state = '人工校正'
                self.show_state(it, state, '本批 · 人工校正' if recent else state)
                if recent:
                    counts['本批完成'] += 1
            counts[state] += 1
            matches = kind in ('全部', state) or (manual and recent and kind == '本批完成')
            if row not in self.edited_rows:
                words = it.toolTip(0) + it.text(1) + ''.join(it.child(k).toolTip(0) for k in range(it.childCount()))
                it.setHidden(not matches or text not in words.casefold())
            if not it.isHidden():
                visible.append(it)
        total = self.tree.topLevelItemCount()
        self.scope.set_counts(counts, total)
        self.count.setText(f'资产 {len(visible)}/{total}')
        self.start.setText(f"处理新增 {counts['未处理']}" if counts['未处理'] else '处理新增')
        self.retry_failed.setText(f"重试全部失败项 {counts['处理失败']}")
        self.retry_failed.setVisible(counts['处理失败'] > 0)
        current = self.tree.currentItem()
        if not current or self.root_item(current).isHidden():
            self.tree.setCurrentItem(visible[0] if visible else None)
        self.show_selection()

    def show_state(self, item, state, text=None):
        item.setText(1, text or state)
        item.setForeground(1, QColor(STATUS.get(state, STATUS['未处理'])))

    def add(self, data, status):
        item = QTreeWidgetItem(self.tree)
        item.setCheckState(0, Qt.Unchecked)
        self.setitem(item, data, status)
        return item

    def setitem(self, item, data, status):
        data['status'] = status
        path, member = data['path'], data.get('member', '')
        item.setText(0, Path(member or path).name)
        item.setToolTip(0, path + ('  /  ' + member if member else ''))
        levels = data.get('levels')
        if levels:
            item.setText(0, data['label'])
            item.setToolTip(0, '同步全部档次 · ' + ' / '.join(x['level'] for x in levels) + '\n' + path)
            for i, x in enumerate(levels):
                child = item.child(i) or QTreeWidgetItem(item)
                source = 'ZIP'
                if x.get('directory'):
                    source = '文件夹 + ZIP' if x.get('zipstate') else '文件夹 · 待打包'
                child.setText(0, x['level'] + '  ·  ' + source)
                child.setData(0, Qt.UserRole, x)
                child.setToolTip(0, x['path'] + '  ' + x['member'] + '\n写回时联动同物品全部档次')
                self.show_state(child, x['status'])
        item.setData(0, Qt.UserRole, data)
        item.setToolTip(1, data.get('error', ''))
        self.show_state(item, status)

    # ---- selected asset -----------------------------------------------------

    def select(self, *args):
        self.sizing.key = None
        self.last_face = 0
        self.turns = [0] * len(FACES)
        self.flips = [0] * 3
        self.refresh()

    def face(self, i):
        return 2 * i + self.flips[i]

    def flip(self, i):
        self.flips[i] ^= 1
        self.last_face = self.face(i)
        self.refresh()

    def can_edit(self, it):
        root = self.root_item(it)
        if it is None or (self.preview_proc is not None and self.root_item(self.preview_item) is root):
            return False
        if self.process is None:
            return True
        return (self.running[1] in EDITS and self.root_item(self.running[0]) is not root
                and not any(self.root_item(job[0]) is root for job in self.queue))

    @staticmethod
    def has_images(a, faces=range(6)):
        return bool(a.get('prefix')) and all(Path(f"{a['prefix']}_{i}.png").exists() for i in faces)

    def refresh(self):
        a = self.current()
        it = self.tree.currentItem()
        root = self.root_item(it)
        ok = bool(a.get('prefix'))
        ready = a.get('status') in DONE and self.can_edit(it)
        idle = self.process is None and self.preview_proc is None
        grouped = bool(root and root.childCount() > 1)

        name = Path(a.get('member') or a.get('path', '')).name or '未选择资产'
        if a.get('level'):
            name = a['label'] + '  ·  ' + a['level'] + ('（各档联动）' if grouped else '')
        self.title.setText(name)
        self.title.setToolTip(a.get('member') or a.get('path') or '')
        position = '自定义轴心' if any(a.get('pivot') or []) else '底部中心'
        self.info.setText(f"正面 +X   上方 +Z   轴心在{position}   {a['style']}着色" if ok else '')

        self.sync.setVisible(grouped)
        self.sync.setEnabled(ready and idle)
        self.pose.setEnabled(ready and self.preview_proc is None)
        self.pose.setText('正在准备三维预览…' if self.preview_proc is not None else '三维调整')
        self.retry.setEnabled(bool(a.get('digest')) and idle)
        self.reveal_action.setEnabled(bool(a))
        self.show_banner(a, root, idle, ready)

        for i, (caption, flip, pic, apply) in enumerate(self.cards):
            j = self.face(i)
            turns = self.turns[j]
            caption.setText(FACES[j])
            flip.setEnabled(ok)
            pic.load(f"{a['prefix']}_{j}.png" if ok else None, turns)
            enabled = ready and bool(pic.src) and not pic.src.isNull()
            for b in self.rolls[i]:
                b.setEnabled(enabled)
            apply.setText('当前正面' if j == 0 and not turns else '应用旋转并设为正面' if turns else '设为正面')
            apply.setEnabled(enabled and bool(j or turns))
            restyle(apply, name='main' if turns else '')
            pic.setToolTip(['', '预览左旋 90°', '预览旋转 180°', '预览右旋 90°'][turns])
        self.export.setEnabled(ok and all(pic.src and not pic.src.isNull() for _, _, pic, _ in self.cards))

        if self.pages.currentIndex():
            msg = '请先完成朝向校正，再调整尺寸'
            if a.get('status') in DONE:
                if not self.has_images(a, (0, 2)):
                    msg = '请先恢复截图'
                elif self.measure_error == a.get('digest'):
                    msg = '测量失败，请查看日志并重新扫描'
                elif not a.get('dims'):
                    msg = '正在读取模型尺寸…'
                    if ready and not self.measuring:
                        self.measure_timer.start(150)
            self.sizing.bind(a, ready, msg)

    def show_banner(self, a, root, idle, ready):
        show = self.banner.present
        problem = self.problems.get(root.toolTip(0)) if root else None
        status = a.get('status')
        if not a or root.text(1) in BUSY:
            self.banner.hide()
        elif problem:
            show('danger', '上次操作失败：' + problem)
        elif a.get('scan_error'):
            show('danger', '无法读取：' + a.get('error', '') + '。修复文件后重新扫描。', '重新扫描',
                 lambda: self.batch(False), idle)
        elif status == '处理失败':
            show('danger', '处理失败：' + a.get('error', '原因见日志'), '重试', self.process_current, idle)
        elif status == '文件变更':
            show('warn', '源文件在上次处理后有改动。' + ('重新识别会覆盖此前的人工校正。' if a.get('protected') else ''),
                 '重新识别', lambda: self.change('retry'), idle)
        elif status == '未处理':
            show('', '尚未处理。处理时会自动校正朝向和尺寸，并写回源文件。', '处理此项', self.process_current, idle)
        elif ready and not self.has_images(a):
            show('', '缺少预览截图。恢复截图不会改动模型。', '恢复截图', lambda: self.change('capture'), idle)
        else:
            self.banner.hide()

    def show_page(self, i):
        self.pages.setCurrentIndex(i)
        for k, tab in enumerate(self.tabs):
            tab.setChecked(k == i)
        if i:
            self.sizing.key = None
        self.measure_error = None
        self.refresh()

    def roll_preview(self, i, sign):
        if self.can_edit(self.tree.currentItem()):
            j = self.face(i)
            self.turns[j] = (self.turns[j] + sign) % 4
            self.refresh()

    def apply_face(self, i):
        j = self.face(i)
        if self.can_edit(self.tree.currentItem()) and (j or self.turns[j]):
            self.matrix = front_matrix(j, self.turns[j])
            self.pivot = self.current().get('pivot')
            self.change('rotate')

    def zoom(self, i):
        self.last_face = self.face(i)
        d = QDialog(self)
        d.setWindowTitle(self.title.text() + ' · ' + FACES[self.last_face])
        d.resize(860, 700)
        col = QVBoxLayout(d)
        big = Preview()
        col.addWidget(big, 1)
        big.show_pixmap(self.cards[i][2].src)
        big.setCursor(Qt.ArrowCursor)
        row = box()
        col.addLayout(row)
        row.addStretch()
        row.addWidget(button('关闭', d.reject))
        adjust = button('从此面进入三维调整', d.accept, 'main')
        adjust.setEnabled(self.pose.isEnabled())
        row.addWidget(adjust)
        if d.exec():
            self.change('preview')

    def save(self):
        a = self.current()
        name = Path(a['member'] or a['path']).stem + '-三视图.png'
        file, _ = QFileDialog.getSaveFileName(self, '保存当前三视图', name, 'PNG (*.png)')
        if not file:
            return
        image = QImage(3000, 1100, QImage.Format_RGB32)
        image.fill(QColor('#f4f6f8'))
        painter = QPainter(image)
        painter.setFont(QFont('Microsoft YaHei', 28))
        for i, (_, _, pic, _) in enumerate(self.cards):
            src = pic.src
            painter.drawPixmap(1000 * i + (1000 - src.width()) // 2, 80 + (960 - src.height()) // 2, src)
            painter.drawText(i * 1000 + 40, 62, FACES[self.face(i)])
        painter.end()
        self.say(('已保存截图 ' if image.save(file, 'PNG') else '截图保存失败 ') + file)

    # ---- starting jobs ------------------------------------------------------

    def batch(self, write=True):
        if self.process is not None:
            return
        text = self.path.text().strip().strip('"')
        paths = list(map(str, self.filelist)) or ([text] if text else [])
        if not paths:
            self.say('请先选择文件夹或文件。')
            return
        # A mistyped path would otherwise scan nothing and empty the list.
        missing = [p for p in paths if not Path(p).exists()]
        if missing:
            self.say('路径不存在：' + missing[0])
            return
        self.write_after_scan = write
        self.paths = paths
        self.queue = [(None, 'scan')]
        self.begin()

    def subset(self, mode):
        if self.process is not None:
            return
        jobs = []
        for it in self.items():
            a = it.data(0, Qt.UserRole)
            if mode == 'failed':
                if a['status'] != '处理失败':
                    continue
            elif it.isHidden() or it.checkState(0) != Qt.Checked:
                continue
            if a.get('scan_error'):
                self.log('请修复后重新扫描  ' + it.toolTip(0))
                continue
            if mode != 'force' and (a['status'] in DONE or a.get('protected')):
                continue
            jobs.append((it, 'auto' if a['status'] == '未处理' and mode != 'force' else 'retry'))
        if not jobs:
            self.say('读取失败的文件需修复后重新扫描。' if mode == 'failed'
                     else '勾选项都已处理或受保护，如需重算请用“强制重算”。')
            return
        if mode == 'force':
            manual = sum(it.data(0, Qt.UserRole)['status'] == '人工校正' for it, _ in jobs)
            text = '会重新判断朝向并覆盖源文件。' + (f'其中 {manual} 项的人工校正将丢失。' if manual else '')
            if not self.confirm(f'强制重算 {len(jobs)} 项？', text, '强制重算'):
                return
        elif not self.confirm_write(len(jobs)):
            return
        self.run_batch(jobs)

    def process_current(self):
        it = self.root_item(self.tree.currentItem())
        if self.process is not None or it is None:
            return
        if self.confirm_write(1):
            self.run_batch([(it, 'auto' if it.data(0, Qt.UserRole)['status'] == '未处理' else 'retry')])

    def confirm_write(self, n):
        return self.confirm(f'处理 {n} 项并写回源文件？',
                            '会校正朝向和尺寸，直接覆盖原 FBX 和 ZIP，软件不保留备份。\n'
                            '同名导出 ZIP 会按文件夹内容重建。没有匹配到类别标签的模型会缩小到 0.1 倍。',
                            '写回', 'write')

    def run_batch(self, jobs):
        self.queue = jobs
        self.batch_id = uuid.uuid4().hex
        self.begin()

    def begin(self):
        self.total = len(self.queue)
        self.done = self.failed = 0
        self.started = time.monotonic()
        self.bar.setRange(0, self.total)
        self.bar.setValue(0)
        self.bar.show()
        if self.focusWidget() in self.controls:
            # Disabling the clicked button would pass focus to an arbitrary neighbour.
            self.tree.setFocus()
        for w in self.controls:
            w.setEnabled(False)
        self.stop.show()
        self.stop.setEnabled(self.total > 1 or self.queue[0][1] == 'scan')
        self.nextjob()

    def change(self, action):
        it = self.tree.currentItem()
        if not self.can_edit(it):
            return
        if action == 'preview':
            if self.preview_proc is None:
                self.start_preview(it)
            return
        if action == 'rotate':
            self.enqueue_pose(it, self.matrix, self.pivot)
            return
        if self.process is not None:
            return
        a = self.current()
        if action == 'retry' and (a.get('protected') or a.get('status') == '人工校正'):
            if not self.confirm('重新识别此资产？', '会覆盖已有的人工校正。', '重新识别'):
                return
        self.batch_id = None
        self.queue = [(it, action)]
        self.begin()

    def enqueue_pose(self, it, matrix, pivot):
        self.enqueue_edit((it, 'rotate', deepcopy(dict(rotation=matrix, pivot=pivot))))

    def submit_size(self, factor):
        it = self.tree.currentItem()
        if self.can_edit(it) and self.current().get('dims') and factor != 1:
            self.enqueue_edit((it, 'resize', dict(factor=factor)))

    def enqueue_edit(self, job):
        it = job[0]
        if self.process is None:
            self.batch_id = None
            self.queue = [job]
            self.begin()
            return
        self.queue.append(job)
        self.total += 1
        self.bar.setMaximum(self.total)
        self.stop.setEnabled(True)
        self.keep_row(it)
        self.show_state(self.root_item(it), '排队中')
        self.status.setText(f'正在写入 {self.running[0].text(0)}，还有 {len(self.queue)} 项排队')
        self.log(f'排队第 {len(self.queue)} 项  ' + it.toolTip(0))
        self.filter()
        self.refresh()

    def keep_row(self, it):
        if not it.isHidden() and self.scope.currentText() not in BUSY:
            self.edited_rows.add(self.tree.indexOfTopLevelItem(self.root_item(it)))

    def cancel(self):
        if self.running[1] == 'scan':
            (self.job / 'stop').touch()
            self.write_after_scan = False
        for job in self.queue:
            if job[1] in EDITS:
                item = self.root_item(job[0])
                self.show_state(item, item.data(0, Qt.UserRole)['status'])
                self.log('已取消排队  ' + item.toolTip(0))
        self.queue.clear()
        self.stop.setEnabled(False)
        self.filter()
        self.refresh()
        self.say('正在停止，已完成的修改会保留。')

    # ---- worker processes ---------------------------------------------------

    def new_job(self, request):
        folder = self.home / 'screens' / uuid.uuid4().hex
        folder.mkdir(parents=True)
        (folder / 'job.json').write_text(json.dumps(request), encoding='utf8')
        return folder

    def launch_worker(self, proc, folder, complete):
        proc.finished.connect(lambda code, status: complete(code if status == QProcess.NormalExit else code or -1))
        proc.errorOccurred.connect(lambda err: complete(-1) if err == QProcess.FailedToStart else None)
        args = [] if getattr(sys, 'frozen', False) else ['-X', 'utf8', str(Path(__file__).resolve())]
        proc.start(sys.executable, args + ['--worker', str(folder)])

    @staticmethod
    def worker_error(folder, code):
        file = folder / 'error.txt'
        return file.read_text(encoding='utf8') if file.exists() else f'进程异常退出 {code}'

    def nextjob(self):
        if not self.queue:
            self.finish_queue()
            return
        it, action, *options = self.queue.pop(0)
        self.running = it, action
        self.stop.setText('取消排队' if action in EDITS else '停止')
        if action in EDITS:
            self.stop.setEnabled(bool(self.queue))
        req = dict(action=action)
        if action == 'scan':
            req['paths'] = self.paths
            self.bar.setRange(0, 0)
            self.status.setText('正在查找 FBX 和 ZIP…')
            self.log('扫描  ' + '  '.join(self.paths))
        else:
            root = self.root_item(it)
            a = it.data(0, Qt.UserRole)
            levels = root.data(0, Qt.UserRole).get('levels')
            if levels:
                req['levels'] = levels
                a = next(x for x in levels if x['path'] == a['path'] and x['member'] == a['member'])
                if action != 'capture':
                    self.log('联动写回 ' + ' / '.join(x['level'] for x in levels))
            req.update(path=a['path'], member=a.get('member', ''), digest=a['digest'], asset=a,
                       batch=self.batch_id or a.get('batch'))
            if options:
                req.update(options[0])
            desc = ACTIONS[action]
            text = f'{desc}  {root.text(0)}'
            if self.total > 1:
                text += f'   {self.done + 1}/{self.total}'
                if self.done > 1:
                    left = (time.monotonic() - self.started) / self.done * (self.total - self.done)
                    text += '   约剩 ' + duration(left)
            self.status.setText(text)
            self.log(f'[{self.done + 1}/{self.total}] {desc}   {it.toolTip(0)}')
            if action in ('rotate', 'retry', 'resize', 'sync') and not self.batch_id:
                self.keep_row(it)
            if action != 'capture':
                self.show_state(root, '处理中')
            self.filter()
        self.job = self.new_job(req)
        proc = self.process = QProcess(self)
        if action == 'scan':
            self.progress_timer.start()
        self.refresh()
        self.launch_worker(proc, self.job, lambda code: self.finish(proc, code))

    def finish_queue(self):
        for w in self.controls:
            w.setEnabled(self.preview_proc is None)
        self.stop.hide()
        self.bar.hide()
        if self.running[1] != 'scan':
            left = self.total - self.done
            self.say(f'完成 {self.done - self.failed} 项' + (f'，失败 {self.failed} 项' if self.failed else '')
                     + (f'，未处理 {left} 项' if left else ''))
            if self.batch_id and self.latest == self.batch_id and self.scope.currentText() == '未处理':
                self.scope.setCurrentText('本批完成')
        self.filter()
        self.refresh()
        self.save_list()
        QApplication.alert(self)
        if self.closing:
            self.close()

    def scan_progress(self):
        state = self.read_json(self.job / 'progress.json', None)
        if self.running[1] == 'scan' and self.process is not None and state:
            done, total, path = state
            self.bar.setRange(0, total)
            self.bar.setValue(done)
            self.status.setText(f'正在扫描 {done}/{total}   {Path(path).name}')

    def finish(self, proc, code):
        if self.process is not proc:
            return
        self.process = None
        proc.deleteLater()
        self.progress_timer.stop()
        it, act = self.running
        it = self.root_item(it)
        self.done += 1
        self.bar.setRange(0, self.total)
        self.bar.setValue(self.done)
        output = self.job / 'result.json'
        success = not code and output.exists()
        if it is not None:
            self.show_state(it, it.data(0, Qt.UserRole)['status'])
        if not success:
            self.job_failed(it, act, self.worker_error(self.job, code))
        elif act == 'scan':
            if self.show_scan(json.loads(output.read_text(encoding='utf8'))):
                return
        else:
            self.job_done(it, act, *json.loads(output.read_text(encoding='utf8')))
        if it is not None and self.root_item(self.tree.currentItem()) is it and success:
            self.select()
        self.nextjob()

    def job_failed(self, it, act, err):
        self.failed += 1
        if it is not None:
            a = it.data(0, Qt.UserRole)
            if act in ('auto', 'retry') and a['status'] in ('未处理', '处理失败'):
                a.update(error=err, status='处理失败')
                self.setitem(it, a, a['status'])
                with closing(database(self.home)) as db:
                    # If the worker died after replacing the file, a rescan recovers from this.
                    pending = lookup(db, a).get('pending')
                    put(db, dict(a, pending=pending) if pending else a)
            else:
                self.problems[it.toolTip(0)] = err
        self.status.setText('操作失败：' + err)
        self.log('失败  ' + err)

    def show_scan(self, results):
        """Replace the list. Returns True when a confirmed batch has taken over."""
        stopped = (self.job / 'stop').exists()
        shutil.rmtree(self.job, ignore_errors=True)
        self.write_json(self.source, dict(text=self.path.text(), files=list(map(str, self.filelist))))
        self.measure_error = None
        self.edited_rows.clear()
        self.problems.clear()
        self.tree.clear()
        self.search.clear()
        self.scope.setCurrentIndex(0)
        for a in results:
            self.add(a, a['status'])
            if a.get('error'):
                self.log(a['path'] + '  ' + a['error'])
        self.show_body()
        self.filter()
        new = [(i, 'auto') for i in self.items() if i.text(1) == '未处理']
        head = '扫描已停止' if stopped else '扫描完成'
        self.say(f'{head}，共 {len(results)} 项，新增 {len(new)} 项' if results else head + '，没有找到 FBX 或 ZIP 模型')
        self.save_list()
        if self.write_after_scan and new and self.confirm_write(len(new)):
            self.run_batch(new)
            return True
        return False

    def job_done(self, it, act, a):
        previous = it.data(0, Qt.UserRole)
        if act == 'capture' and previous.get('levels'):
            from variants import group_record
            a = group_record([a if x['path'] == a['path'] and x['member'] == a['member'] else x
                              for x in previous['levels']])
        if self.batch_id and self.latest != self.batch_id:
            self.latest = self.batch_id
            self.batchfile.write_text(self.latest, encoding='utf8')
        self.problems.pop(it.toolTip(0), None)
        self.setitem(it, a, a['status'])
        it.setCheckState(0, Qt.Unchecked)
        self.discard_images(previous, a)
        self.log(f"{it.text(0)}   {a['report']}   ·   {a['style']}截图已保存")

    def discard_images(self, before, after):
        # Job records stay, because older poses are reconstructed from them.
        kept = {x.get('prefix') for x in levels_of(after)}
        for x in levels_of(before):
            prefix = x.get('prefix')
            if prefix and prefix not in kept and Path(prefix).parent.parent == self.home / 'screens':
                for i in range(6):
                    try:
                        Path(f'{prefix}_{i}.png').unlink(missing_ok=True)
                    except OSError:
                        pass

    def measure(self):
        a = self.current()
        if (not self.pages.currentIndex() or self.measuring or a.get('dims') or not a.get('prefix')
                or a.get('status') not in DONE or not self.can_edit(self.tree.currentItem())):
            return
        digest = a['digest']
        folder = self.new_job(dict(action='measure', path=a['path'], member=a.get('member', ''), digest=digest))
        proc = self.measuring = QProcess(self)

        def complete(code):
            if self.measuring is not proc:
                return
            self.measuring = None
            proc.deleteLater()
            try:
                if code:
                    raise ValueError(self.worker_error(folder, code))
                dims = json.loads((folder / 'result.json').read_text(encoding='utf8'))['dims']
                for parent in self.items():
                    for item in [parent] + [parent.child(k) for k in range(parent.childCount())]:
                        record = item.data(0, Qt.UserRole)
                        if record.get('digest') == digest:
                            item.setData(0, Qt.UserRole, dict(record, dims=dims))
                shutil.rmtree(folder, ignore_errors=True)
            except Exception as e:
                self.measure_error = digest
                self.log('尺寸测量失败  ' + str(e))
            self.refresh()
        self.launch_worker(proc, folder, complete)

    def start_preview(self, it):
        # Read-only preview runs independently of the single archive writer.
        a = it.data(0, Qt.UserRole)
        folder = self.new_job(dict(action='preview', path=a['path'], member=a.get('member', ''),
                                   digest=a['digest'], asset=a))
        face = self.last_face
        proc = self.preview_proc = QProcess(self)
        self.preview_item = it
        for w in self.controls:
            w.setEnabled(False)
        self.refresh()
        self.log('生成三维预览  ' + it.toolTip(0))

        def complete(code):
            if self.preview_proc is not proc:
                return
            proc.deleteLater()
            file = folder / 'mesh.npz'
            dialog = None
            try:
                if code or not file.exists():
                    raise RuntimeError(self.worker_error(folder, code))
                from pose_dialog import PoseDialog
                dialog = PoseDialog(self, file, it.text(0), face)
                shutil.rmtree(folder, ignore_errors=True)
                if dialog.exec():
                    self.matrix, self.pivot = dialog.matrix, dialog.pivot
                    self.enqueue_pose(it, self.matrix, self.pivot)
                else:
                    self.log('已取消三维调整  ' + it.text(0))
            except Exception as e:
                self.say('三维预览失败：' + str(e))
            finally:
                self.preview_proc = None
                self.preview_item = None
                if dialog is not None:
                    dialog.deleteLater()
                for w in self.controls:
                    w.setEnabled(self.process is None)
                self.refresh()
        self.launch_worker(proc, folder, complete)

    def closeEvent(self, event):
        writing = self.process is not None and self.running[1] != 'scan'
        if writing and not self.closing:
            edits = sum(job[1] in EDITS for job in self.queue)
            if edits and not self.confirm('还有未写入的人工校正', f'关闭会放弃排队中的 {edits} 项修改。', '放弃并关闭'):
                event.ignore()
                return
        # The question above runs an event loop, so the writer may have ended meanwhile.
        if self.process is not None and self.running[1] != 'scan':
            if not self.closing:
                self.closing = True
                self.cancel()
            self.status.setText('正在完成当前文件，写完后自动关闭。')
            event.ignore()
            return
        # Everything still running only reads, so it can be stopped at once.
        readers = [p for p in (self.process, self.preview_proc, self.measuring) if p is not None]
        self.process = self.preview_proc = self.measuring = None
        self.progress_timer.stop()
        for proc in readers:
            proc.kill()
            proc.waitForFinished(3000)
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName('MeshFacing')
    apply_theme(app)
    icon = Path(__file__).with_name('mesh.ico')
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    window = Window()
    window.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
