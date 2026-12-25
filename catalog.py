"""Persistent asset history. Only the scan worker reads the model tree."""
import sqlite3,json,os,hashlib,zipfile,time
from pathlib import Path
from contextlib import closing

def identity(a):
    return os.path.normcase(os.path.abspath(a['path'])),a.get('member','')

def database(home):
    db=sqlite3.connect(home/'assets.sqlite3',timeout=30)
    db.execute('CREATE TABLE IF NOT EXISTS assets(path TEXT, member TEXT, data TEXT, PRIMARY KEY(path,member))')
    db.execute('CREATE TABLE IF NOT EXISTS scans(path TEXT, member TEXT, stat TEXT, digest TEXT, known INT, manual INT, PRIMARY KEY(path,member))')
    return db

def filestat(path):
    st=os.stat(path)
    return json.dumps([st.st_size,st.st_mtime_ns,st.st_ino])

def remember(db,path,member,digest,known,manual,stat=None):
    """Cache what a file contained, valid while its size, time and inode hold."""
    db.execute('INSERT OR REPLACE INTO scans VALUES (?,?,?,?,?,?)',
               (*identity(dict(path=str(path),member=member)),stat or filestat(path),digest,int(known),int(manual)))
    db.commit()

def fingerprint(db,path,member,read):
    """Digest and MeshFacing marks of one FBX. Writes always recheck the real digest."""
    from fbx_binary import Document,stamped,MARK,manual_pose
    stat=filestat(path)
    row=db.execute('SELECT digest,known,manual FROM scans WHERE path=? AND member=? AND stat=?',
                   (*identity(dict(path=str(path),member=member)),stat)).fetchone()
    if row:return row[0],bool(row[1]),bool(row[2])
    data=read()
    doc=Document(data) if MARK in data else None
    known=doc is not None and stamped(doc)
    result=hashlib.sha256(data).hexdigest(),known,known and manual_pose(doc)
    # A file still being copied must not be cached under its earlier contents.
    if filestat(path)==stat:remember(db,path,member,*result,stat)
    return result

def put(db,a):
    db.execute('INSERT OR REPLACE INTO assets VALUES (?,?,?)',(*identity(a),json.dumps(a)))
    db.commit()

def lookup(db,a):
    row=db.execute('SELECT data FROM assets WHERE path=? AND member=?',identity(a)).fetchone()
    return json.loads(row[0]) if row else {}

def migrate(home,records):
    with closing(database(home)) as db:
        for a in records:
            if a.get('status') in ('已完成','已重识别','已改向'):
                a['status']='已处理' if a.get('action') in ('auto','retry') else '人工校正'
            if a.get('digest') and not lookup(db,a):
                put(db,a)

def report(folder,done,total,path):
    # Progress is cosmetic. Ignore a reader holding the file at the wrong moment.
    try:
        temp=folder/'progress.tmp'
        temp.write_text(json.dumps([done,total,str(path)]),encoding='utf8')
        os.replace(temp,folder/'progress.json')
    except OSError:pass

def scan(paths,home,folder):
    from variants import sources,grouped
    results=[]
    def inspect(path,name,read):
        digest,known,manual=fingerprint(db,path,name,read)
        a=dict(path=str(path),member=name,digest=digest)
        old=lookup(db,a)
        pending=old.get('pending',{})
        if pending.get('digest')==a['digest']:
            old=pending
            put(db,old)
        if old.get('digest')==a['digest']:
            old.pop('pending',None)
            if old.get('status')=='处理中':
                old.update(status='处理失败',error='上次操作中断，请重试')
            return old
        a['status']='文件变更' if old else ('已处理' if known else '未处理')
        if old and (old.get('status')=='人工校正' or old.get('protected')):
            a['protected']=True
        if known and not old:
            if manual:a['status']='人工校正'
            put(db,a)
        return a
    def error(path,msg,name=''):
        results.append(dict(path=str(path),member=name,status='处理失败',error=str(msg),scan_error=True))
    with closing(database(home)) as db:
        files=list(sources(list(map(Path,paths))))
        shown=0
        for i,path in enumerate(files):
            if (folder/'stop').exists():break
            if time.monotonic()-shown>.25:
                shown=time.monotonic()
                report(folder,i,len(files),path)
            try:
                if path.suffix.lower()=='.fbx':
                    results.append(inspect(path,'',path.read_bytes))
                else:
                    with zipfile.ZipFile(path) as z:
                        names=[n for n in z.namelist() if n.lower().endswith('.fbx')]
                        if not names:continue
                        if len(set(names))!=len(names):raise ValueError('同包内存在相同路径的 FBX')
                        for n in names:
                            if (folder/'stop').exists():break
                            try:results.append(inspect(path,n,lambda:z.read(n)))
                            except Exception as e:error(path,e,n)
            except Exception as e:error(path,e)
        return grouped(results,db)

def payload(a):
    path=Path(a['path'])
    if a.get('member'):
        with zipfile.ZipFile(path) as z:data=z.read(a['member'])
    else:data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=a['digest']:
        raise ValueError('模型已变化，请重新扫描')
    return data
