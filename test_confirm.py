"""Click the real confirmation dialog. Other tests replace it, which once hid a crash."""
import os, subprocess, sys, tempfile, time, zipfile
from pathlib import Path


def child(mode, flow, tick):
    import faulthandler
    faulthandler.enable()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QCheckBox, QMessageBox
    from desktop import Window
    from theme import apply_theme
    app = QApplication([])
    apply_theme(app)
    if mode == 'keepbox':
        # Diagnostic: the same dialog, with the checkbox kept alive by Python.
        original, kept = QMessageBox.setCheckBox, []
        QMessageBox.setCheckBox = lambda self, b: (kept.append(b), original(self, b))[1]
    seen = []

    def click():
        note = app.activeModalWidget()
        if not isinstance(note, QMessageBox):
            QTimer.singleShot(50, click)
            return
        seen.append(note.text())
        if tick:
            next(iter(note.findChildren(QCheckBox))).click()
        next(b for b in note.buttons() if b.text() == '写回').click()

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / 'models'
        root.mkdir()
        # Not real FBX data, so the workers stop with an error and write nothing.
        for i in range(3):
            with zipfile.ZipFile(root / f'{i}.zip', 'w') as z:
                z.writestr(f'{i}.fbx', b'not an fbx')
        w = Window(Path(tmp) / 'store')
        w.show()
        w.path.setText(str(root))

        def wait():
            limit = time.monotonic() + 90
            while w.process is not None:
                app.processEvents()
                time.sleep(.01)
                assert time.monotonic() < limit
        QTimer.singleShot(50, click)
        if flow == 'start':
            w.start.click()
            wait()
        else:
            w.scan.click()
            wait()
            w.tick(True)
            w.run_checked.click()
        wait()
        assert len(seen) == 1, seen
        assert w.total == w.done == w.failed == 3, (w.total, w.done, w.failed)
        assert ('write' in w.settings.get('skip', [])) == tick
        w.close()
    print('CHILD OK', flush=True)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--child']:
        child(sys.argv[2], sys.argv[3], sys.argv[4] == '1')
        sys.exit()
    modes = sys.argv[1:] or ['asis']
    bad = 0
    for platform in ('windows', 'offscreen'):
        for mode in modes:
            for flow in ('start', 'checked'):
                for tick in ('0', '1'):
                    runs = [subprocess.run([sys.executable, '-X', 'utf8', __file__, '--child', mode, flow, tick],
                                           env=dict(os.environ, QT_QPA_PLATFORM=platform), capture_output=True,
                                           text=True, encoding='utf8', errors='replace') for _ in range(3)]
                    failed = [r for r in runs if r.returncode or 'CHILD OK' not in r.stdout]
                    bad += len(failed)
                    print(platform, mode, flow, 'tick' + tick, [hex(r.returncode & 0xffffffff) for r in runs], flush=True)
                    if failed:
                        print(failed[0].stderr[-900:], flush=True)
    print('PASS' if not bad else f'FAILED {bad}')
    sys.exit(bool(bad))
