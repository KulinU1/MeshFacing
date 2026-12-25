import os,sys,tempfile,zipfile,time
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
from desktop import QApplication,Window,Qt,CSS
from PySide6.QtGui import QFontDatabase
if '--packaged' in sys.argv:
    sys.executable=str(Path(f'dist/{__import__("version").VERSION}/MeshFacing/MeshFacing.exe').resolve())
    sys.frozen=True
app=QApplication([])
for f in ('msyh','msyhbd'):QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+f+'.ttc')
app.setStyle('Fusion');app.setStyleSheet(CSS)
with tempfile.TemporaryDirectory() as temp:
    root=Path(temp)/'scan'
    for i in range(21):
        name=f'Item{i+1:02d}'
        for tier in ['Raw','25%','10%']:
            d=root/name/(name+'Output'+tier)
            d.mkdir(parents=True)
            file=d/('SM_'+name+'_'+tier+'.fbx')
            file.write_bytes(b'scan only')
            with zipfile.ZipFile(str(d)+'.zip','w') as z:z.write(file,file.relative_to(d.parent))
    w=Window(Path(temp)/'store')
    w.show();w.path.setText(str(root));w.scan.click()
    start=time.monotonic()
    while w.process:
        app.processEvents();time.sleep(.02)
        assert time.monotonic()-start<60
    assert not w.failed and len(w.items())==21 and w.count.text()=='资产 21/21'
    assert all(not i.isExpanded() and i.childCount()==3 for i in w.items())
    w.search.setText('item03')
    assert w.count.text()=='资产 1/21'
    w.tick(True)
    assert sum(i.checkState(0)==Qt.Checked for i in w.items())==1
    w.search.clear()
    w.items()[0].setExpanded(True)
    app.processEvents()
    w.close()
    print('PASS 126 -> 21 x 3, filter and tick')
