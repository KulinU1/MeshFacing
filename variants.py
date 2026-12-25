"""Index only matching export siblings. Directory data wins over its archive."""
import re,os,hashlib,zipfile
from pathlib import Path
from catalog import identity,fingerprint

EXPORT=re.compile(r'(.+)output(10%|25%|100%|raw)$',re.I)
SUFFIX=re.compile(r'[_ -](10%|25%|100%|raw)$',re.I)
def level(s):
    return 'Raw' if s.lower() in ('raw','100%') else s
def export(path):
    p=Path(path)
    return EXPORT.fullmatch(p.stem if p.suffix.lower()=='.zip' else p.name)
def directory(path):
    return next((d for d in path.parents if export(d)),None)
def sources(paths):
    from auto import collect_inputs
    files=collect_inputs(paths)
    roots={root for f in files if f.suffix.lower()=='.fbx' and (root:=directory(f))}
    for file in files:
        if file.suffix.lower()!='.zip':continue
        d=file.with_suffix('')
        if export(file) and d.is_dir():
            matches=[x for x in d.rglob('*') if x.is_file() and x.suffix.lower()=='.fbx']
            if matches:
                roots.add(d)
                files.extend(matches)
    for f in dict.fromkeys(files):
        if f.suffix.lower()=='.zip' and export(f) and f.with_suffix('') in roots:
            continue
        yield f

def describe(a):
    p=Path(a['path'])
    root=p if a.get('member') else directory(p)
    if not root:return
    m=export(root)
    if not m:return
    model=Path(a.get('member') or p.name).stem
    base=SUFFIX.sub('',model).removeprefix('SM_').removeprefix('sm_')
    a.update(level=level(m[2]),label=m[1],group=os.path.normcase(str(root.parent/m[1]))+'|'+base.casefold(),
             tagroot=str(root.parent))
    if not a.get('member'):
        a['directory']=str(root)
        a['archive']=str(root)+'.zip'

def snapshot(path):
    if not path.exists():return None
    st=path.stat()
    return [st.st_size,st.st_mtime_ns,st.st_ino]

def group_record(levels):
    best=next((x for x in levels if x['level']=='25%'),levels[0])
    result=dict(best,levels=levels)
    for status in ('处理失败','文件变更','未处理','人工校正'):
        if any(x['status']==status for x in levels):
            result['status']=status
            break
    for k in ('error','scan_error','protected'):
        val=next((x[k] for x in levels if x.get(k)),None)
        if val:result[k]=val
    return result

def grouped(records,db=None):
    paths={os.path.normcase(str(root)) for a in records if not a.get('member')
           and (root:=directory(Path(a['path'])))}
    records=[a for a in records if not (a.get('member') and export(Path(a['path']))
             and os.path.normcase(str(Path(a['path']).with_suffix(''))) in paths)]
    for a in records:
        # Recompute the pairing on every scan, including when only the ZIP changed.
        for k in ('directory','archive','level','group','label','tagroot','zipstate','levels'):
            a.pop(k,None)
        a.pop('needs_pack',None)
        if not a.get('scan_error'):describe(a)
    # A single mesh per export folder is unambiguous even if Raw lacks a suffix.
    buckets={}
    for a in records:
        if a.get('group'):buckets.setdefault(a['group'].split('|')[0],[]).append(a)
    for key,rows in buckets.items():
        if len({a['level'] for a in rows})==len(rows):
            for a in rows:a['group']=key
        else:
            # Separate unrelated meshes sharing a multi-FBX export.
            for a in rows:a['label']=Path(a.get('member') or a['path']).stem
    groups={}
    for a in records:groups.setdefault(a.get('group',identity(a)),[]).append(a)
    output=[]
    for levels in groups.values():
        if not levels[0].get('group'):
            output.extend(levels)
            continue
        if len(levels)==1 and levels[0].get('member') and '|' in levels[0]['group']:
            for key in ('group','label','level','tagroot'):levels[0].pop(key,None)
            output.extend(levels)
            continue
        if len({a['level'] for a in levels})!=len(levels):
            for a in levels:
                a.update(status='处理失败',scan_error=True,error='同档存在多个同名模型，无法安全联动')
            output.extend(levels)
            continue
        for a in levels:
            if a.get('member'):a['zipstate']=snapshot(Path(a['path']))
            if a.get('archive'):
                z=Path(a['archive'])
                a['zipstate']=snapshot(z)
                if a['status'] in ('已处理','人工校正'):
                    try:
                        key=Path(a['path']).relative_to(z.parent).as_posix()
                        def read():
                            with zipfile.ZipFile(z) as ar:return ar.read(key)
                        same=(fingerprint(db,z,key,read)[0] if db else hashlib.sha256(read()).hexdigest())==a['digest']
                    except Exception:same=False
                    if not same:a['needs_pack']=True
                    else:a.pop('needs_pack',None)
        levels.sort(key=lambda a:['10%','25%','Raw'].index(a['level']))
        row=group_record(levels)
        if any(a.get('needs_pack') for a in levels) and row['status'] in ('已处理','人工校正'):
            row['status']='未处理'
        output.append(row)
    return output
