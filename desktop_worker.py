"""One isolated job per input. Publish screenshots only for a committed file."""
import sys,os,json,hashlib,zipfile,traceback,time
from catalog import scan,database,put,payload,remember
from version import VERSION
from view_axes import ANGLES
from pathlib import Path
from contextlib import nullcontext

def texture(path,member):
    with (zipfile.ZipFile(path) if member else nullcontext(None)) as z:
        name=Path(member or path.name)
        if z:
            candidates=[Path(n) for n in z.namelist() if Path(n).parent==name.parent]
        else:
            candidates=list(path.parent.iterdir())
        files=[f for f in candidates if f.suffix.lower() in ('.png','.jpg','.jpeg','.tga')
               and f.stem.lower().endswith(('diffuse','albedo','basecolor','base_color'))]
        matches=[f for f in files if f.stem.casefold().startswith(name.stem.casefold()+'_')]
        if len(matches)==1:f=matches[0]
        elif len(files)==1 and z and sum(n.lower().endswith('.fbx') for n in z.namelist())==1:f=files[0]
        else:return None
        return z.read(f.as_posix()) if z else f.read_bytes()

def capture(data,path,member,prefix,measured=None):
    from engine import ufbx,array,render,np
    scene=ufbx.load_memory(data,ignore_embedded=True,load_external_files=False)
    mesh=scene.meshes[0]
    p=array(mesh.vertices,3).astype(float)
    if measured is not None:
        measured['dims']=(np.ptp(p,axis=0)*100*scene.settings.unit_meters).tolist()
    p-=(p.min(0)+p.max(0))*.5
    p/=np.linalg.norm(np.ptp(p,axis=0))
    f=np.fromiter(mesh.vertex_indices,np.int32,count=mesh.num_indices).reshape(-1,3)
    options=(None,mesh,p,f,{'axes':np.eye(3)},{'layout':[0,0,1,0,2]},prefix)
    views=ANGLES
    try:
        tex=texture(path,member) if mesh.vertex_uv.exists else None
        if tex:
            render(*options,texture=tex,views=views)
            return '贴图'
    except Exception as e:
        print('贴图不可用，转为几何着色',e,flush=True)
    render(*options,views=views)
    return '几何'

def run(folder):
    req=json.loads((folder/'job.json').read_text(encoding='utf8'))
    home=folder.parent.parent
    output=folder/'result.json'
    if req['action']=='scan':
        output.write_text(json.dumps(scan(req['paths'],home,folder)),encoding='utf8')
        return
    from bake import process
    if req['action']=='measure':
        from bake import Document,vertices,inspect_fbx,stamped,np
        data=payload(req)
        doc=Document(data)
        if not stamped(doc):raise ValueError('模型已变更，请重新扫描')
        cm=100*inspect_fbx(data)[2][-1]
        output.write_text(json.dumps(dict(dims=(np.ptp(vertices(doc),0)*cm).tolist())),encoding='utf8')
        return
    if req['action']=='preview':
        from proxy_mesh import prepare
        tex=None
        if req['asset'].get('style')!='几何':
            try:tex=texture(Path(req['path']),req.get('member',''))
            except Exception as e:print('无法加载贴图',e)
        prepare(payload(req),folder/'mesh.npz',tex)
        output.write_text('[]')
        return
    if req.get('levels') and req['action']!='capture':
        from linked import run_group
        result=run_group(req,folder,capture)
        output.write_text(json.dumps([result],ensure_ascii=False),encoding='utf8')
        return
    path=Path(req['path'])
    result=[]
    db=database(home)
    before=req['asset']
    action=req['action']
    manual=[]
    def preview(data,member,message):
        if action!='capture':
            from fbx_binary import Document,manual_pose
            manual.append(manual_pose(Document(data)))
        stem=str(len(result))
        print(message,flush=True)
        print('生成三视图',member or path.name,flush=True)
        measured={}
        style=capture(data,path,member,folder/stem,measured)
        result.append(dict(path=str(path),member=member,digest=hashlib.sha256(data).hexdigest(),
                           prefix=str(folder/stem),style=style,report=message,action=action,
                           previous=before['digest'],timestamp=time.time(),version=VERSION,
                           batch=req.get('batch'),pivot=req.get('pivot') if action=='rotate' else before.get('pivot') if action not in ('auto','retry') else None,
                           rotation=req.get('rotation'),
                           status='已处理' if action in ('auto','retry') else '人工校正'))
        if action=='capture':
            result[-1].update({k:v for k,v in before.items() if k not in ('prefix','style','error')})
        else:
            if action=='resize':
                from bake import Document,vertices,bottom
                shift=-bottom(vertices(Document(data)))
                result[-1].update(pivot=shift.tolist() if any(shift) else None,factor=req['factor'])
            result[-1].update(measured)
            # Preserve the last committed manual pose if replacement is interrupted.
            state=before['status'] if before['status'] in ('人工校正','已处理','文件变更') else '处理中'
            put(db,dict(before,status=state,pending=result[-1]))
        result[-1].update(measured)
    try:
        if action=='capture':
            preview(payload(req),req.get('member',''),'已恢复预览')
        else:
            process(path,action,req.get('member'),req.get('digest'),preview,req.get('rotation'),req.get('pivot'),req.get('factor'))
        put(db,result[0])
        if action!='capture':remember(db,path,result[0]['member'],result[0]['digest'],True,manual[0])
        output.write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')
    finally:db.close()

def worker(folder):
    with (folder/'worker.log').open('w',encoding='utf8') as stream:
        sys.stdout=sys.stderr=stream
        try:run(folder)
        except Exception as exc:
            traceback.print_exc()
            (folder/'error.txt').write_text(str(exc) or type(exc).__name__,encoding='utf8')
            return 1
    return 0
