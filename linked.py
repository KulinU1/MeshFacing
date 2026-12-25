"""Write a complete export family with a single pose decision."""
import os,json,re,hashlib,tempfile,zipfile,time,shutil
from pathlib import Path
import numpy as np
from catalog import payload,identity,database,put,remember
from version import VERSION
from variants import group_record,snapshot
from bake import bake,apply_basis,vertices,inspect_fbx,bottom,Document,stamped,require,manual_pose
from fbx_binary import MODEL,MARK,prop,checksum,string

FRAME=b'MeshFacing_Frame_V2'
def frame(doc,a):
    if not stamped(doc):return np.eye(3)
    for p,c,n,v,l in doc.nodes:
        if p==MODEL+(b'P',) and prop(v)==FRAME:
            return np.array(json.loads(v[v.index(b'[['):]))
    return legacy(a,set())

def legacy(a,seen):
    digest=a.get('digest')
    if digest in seen:return None
    seen.add(digest)
    action=a.get('action')
    if action in ('rotate','resize','retry') and a.get('prefix'):
        job=Path(a['prefix']).parent/'job.json'
        if not job.is_file():return None
        previous=json.loads(job.read_text(encoding='utf8'))['asset']
        if previous.get('digest')!=a.get('previous'):return None
        original=legacy(previous,seen)
        if original is None:return None
        if action=='rotate':return np.array(a['rotation'])@original
        if action=='resize':return a['factor']*original
    # v1.4.1 logs contain the original axes rounded to five places.
    report=a.get('report','')
    if action in ('auto','retry') and '原坐标正面' in report:
        x,z=[np.fromstring(s,sep=' ') for s in re.findall(r'\[(.*?)\]',report)[-2:]]
        x/=np.linalg.norm(x)
        y=np.cross(z,x);y/=np.linalg.norm(y)
        match=re.search(r'×([\d.eE+-]+)',report)
        basis=np.stack([x,y,np.cross(x,y)])
        if action=='retry' and not a.get('prefix'):return None
        if action=='retry':return basis@np.array([[0,1,0],[-1,0,0],[0,0,1]])@original
        return basis*(float(match[1]) if match else 1.)
    return None

def mark(data,f):
    doc=Document(data)
    field=MODEL+(b'P',)
    doc.nodes=[r for r in doc.nodes if not (r[0]==field and prop(r[3])==FRAME)]
    idx=next(i for i,r in enumerate(doc.nodes) if r[0]==field and prop(r[3])==MARK)
    def node(key,value):
        return (field,5,b'P',b''.join(map(string,[key,b'KString',b'',b'U',value])),3)
    doc.nodes.insert(idx+1,node(FRAME,json.dumps(f.tolist()).encode()))
    doc.nodes[idx]=node(MARK,checksum(doc))
    result=doc.dump()
    require(stamped(Document(result)),'联动变换回读失败')
    return result

def follow(data,doc,old,target,pivot_cm,manual):
    mat,axes,counts=inspect_fbx(data)
    raw=vertices(doc)
    linear=target@np.linalg.inv(old)
    k=np.linalg.norm(linear[0])
    basis=linear/k
    transform=np.eye(3)
    if not stamped(doc):
        axis=axes[1]
        require(axis<6,'缺少上轴')
        u=np.eye(3)[axis//2]*(-1 if axis%2 else 1)
        x=np.eye(3)[(axis//2+2)%3]
        transform=np.stack([x,np.cross(u,x),u])@mat[:3].T
        require(np.linalg.det(transform)>0,'不支持镜像变换')
    pivot=pivot_cm/(100*counts[-1])
    # Do not solve another support plane on a simplified mesh.
    return apply_basis(doc,raw,transform*k,basis,counts,pivot,True)[0]

def stage_file(path,temps):
    f=tempfile.NamedTemporaryFile(dir=path.parent,prefix='.MeshFacing-',suffix='.tmp',delete=False)
    f.close()
    temp=Path(f.name)
    temps.append(temp)
    return temp

def package(a,temp,staged):
    path=Path(a['path'])
    if a.get('directory'):
        root=Path(a['directory'])
        archive=Path(a['archive'])
        require(root.parent==archive.parent and root.name+'.zip'==archive.name and path.is_relative_to(root),'导出目录不匹配')
        with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as dst:
            for file in root.rglob('*'):
                if file.name.startswith('.MeshFacing-'):continue
                require(not file.is_symlink() and file.resolve().is_relative_to(root.resolve()),'导出目录包含链接')
                if file.is_file() or file.is_dir():
                    dst.write(staged if file==path else file,file.relative_to(root.parent).as_posix())
        key=path.relative_to(root.parent).as_posix()
    else:
        key=a['member']
        with zipfile.ZipFile(path) as src,zipfile.ZipFile(temp,'w') as dst:
            dst.comment=src.comment
            for item in src.infolist():
                dst.writestr(item,staged.read_bytes() if item.filename==key else src.read(item))
    with zipfile.ZipFile(temp) as z:
        require(z.testzip() is None and z.read(key)==staged.read_bytes(),'压缩包回读失败')

def archived(a):
    if not a.get('archive'):return [(Path(a['path']),a['member'])]
    path,archive=Path(a['path']),Path(a['archive'])
    return [(path,''),(archive,path.relative_to(archive.parent).as_posix())]

def commit(files,temps,states):
    saved={}
    try:
        for path,new in files.items():
            require(not path.is_symlink() and snapshot(path)==states[path],f'文件已变化，请重新扫描 {path}')
            old=None
            if path.exists():
                old=stage_file(path,temps)
                shutil.copy2(path,old)
            os.replace(new,path)
            saved[path]=old
    except Exception:
        errors=[]
        for path,old in reversed(list(saved.items())):
            try:
                if old:os.replace(old,path)
                else:path.unlink()
            except OSError:
                if old:temps.remove(old)
                errors.append(f'{path} 备份 {old}')
        if errors:raise RuntimeError('回滚失败，请检查 '+' '.join(errors))
        raise

def run_group(req,folder,capture):
    levels=req['levels']
    action=req['action']
    selected=next(x for x in levels if identity(x)==identity(req['asset']))
    ref=selected
    if action=='auto':
        ref=next((x for x in levels if x['status']=='人工校正'),next((x for x in levels if x['status']=='已处理'),selected))
    order=[ref]+[a for a in levels if a is not ref]
    states={}
    for a in levels:
        path=Path(a['path'])
        states[path]=a['zipstate'] if a.get('member') else snapshot(path)
        if a.get('archive'):states[Path(a['archive'])]=a['zipstate']
    files={};temps=[];updated={};hand={}
    db=database(folder.parent.parent)
    try:
        for j,a in enumerate(order):
            path=Path(a['path'])
            data=payload(a)
            doc=Document(data)
            prior=frame(doc,a)
            if prior is None and len(levels)>1:
                raise ValueError(a['level']+' 缺少旧版原始变换记录，无法可靠同步，请从同一批未处理原件重新处理')
            if not j:
                trace={}
                op='auto' if action=='sync' else action
                out,report=bake(data,op,req.get('rotation'),req.get('pivot'),req.get('factor'),a,trace)
                target=trace.get('delta',np.eye(3))@(prior if prior is not None else np.eye(3))
                # Baking keeps the file unit, so the source value also describes the output.
                cm=100*trace['unit']
                pivot_cm=-bottom(vertices(Document(out)))*cm
                manual=action in ('rotate','resize','sync') or (action=='auto' and a['status']=='人工校正')
                if prior is None:target=None
            elif np.array_equal(target,prior) and stamped(doc) and np.allclose(-bottom(vertices(doc))*100*inspect_fbx(data)[2][-1],pivot_cm):
                out=data
            else:
                out=follow(data,doc,prior,target,pivot_cm,manual)
            if target is not None and (out!=data or FRAME not in data):out=mark(out,target)
            del doc,data
            staged=stage_file(path,temps)
            staged.write_bytes(out)
            digest=hashlib.sha256(out).hexdigest()
            require(hashlib.sha256(staged.read_bytes()).hexdigest()==digest,'FBX 写入校验失败')
            if not a['member']:files[path]=staged
            if a['member'] or a.get('archive'):
                dest=Path(a.get('archive') or path)
                temp=stage_file(dest,temps)
                package(a,temp,staged)
                files[dest]=temp
            measured={}
            style=capture(out,path,a['member'],folder/str(j),measured)
            final=Document(out)
            pivot=-bottom(vertices(final))
            hand[identity(a)]=manual_pose(final)
            del final
            b=dict(a,**measured,digest=digest,previous=a['digest'],prefix=str(folder/str(j)),style=style,
                   report=f"{ref['level']} 为基准，同步 {len(levels)} 档 · "+report,action=action,
                   status='人工校正' if manual else '已处理',version=VERSION,timestamp=time.time(),
                   batch=req.get('batch'),pivot=pivot.tolist() if np.any(pivot) else None)
            for key in ('needs_pack','error','protected','pending'):b.pop(key,None)
            updated[identity(a)]=b
            print(a['level'],path,b['report'],flush=True)
            del out
        for a in levels:
            require(snapshot(Path(a['path']))==states[Path(a['path'])],'处理期间模型已变化')
            if a.get('archive'):
                require(snapshot(Path(a['archive']))==states[Path(a['archive'])],'处理期间压缩包已变化')
        for a in levels:put(db,dict(a,pending=updated[identity(a)]))
        commit(files,temps,states)
        results=[updated[identity(a)] for a in levels]
        for a in results:
            if a.get('member'):a['zipstate']=snapshot(Path(a['path']))
            if a.get('archive'):a['zipstate']=snapshot(Path(a['archive']))
            put(db,a)
            # The packed copy was read back in package(), so a rescan can trust it.
            for path,member in archived(a):
                remember(db,path,member,a['digest'],True,hand[identity(a)])
        return group_record(results)
    finally:
        db.close()
        for temp in temps:temp.unlink(missing_ok=True)
