"""Automatic horizontal orientation and verified in-place update of binary FBX."""
import copy,hashlib,os,tempfile,zipfile
from pathlib import Path
import numpy as np
from scipy.spatial import ConvexHull
from support_plane import choose,stable_normals,contact_margin,bottom,two_feet
from engine import ufbx,predict2
from ranking import features,rank
from fbx_binary import Document,require,stamped,rewrite,values,manual_pose

def inspect_fbx(data):
    scene=ufbx.load_memory(data,ignore_embedded=True,load_external_files=False)
    settings=scene.settings
    nodes=list(scene.nodes)
    meshes=list(scene.meshes)
    models=[n for n in nodes if n.mesh is not None]
    require(len(meshes)==len(models)==1 and len(nodes)==2,'仅支持单一静态网格节点')
    mesh=meshes[0]
    require(mesh.num_indices==mesh.num_triangles*3 and mesh.num_faces==mesh.num_triangles>0,'需要非空三角网格')
    mat=np.array(models[0].geometry_to_world)
    axes=tuple(map(int,settings.axes))
    counts=(mesh.num_vertices,mesh.num_triangles,len(scene.materials),len(mesh.uv_sets),settings.unit_meters)
    return mat,axes,counts

def vertices(doc):
    v,=[v for p,c,n,v,l in doc.nodes if n==b'Vertices']
    return values(v)

def ground(points,rough):
    h=ConvexHull(points)
    return choose(points[h.vertices],stable_normals(points,h),rough,points.mean(0))

def horizontal(p,up,front):
    x=front-up*(front@up)
    x/=np.linalg.norm(x)
    y=np.cross(up,x)
    # Align the robust footprint to the horizontal axes within the selected quadrant.
    s=p[::max(1,len(p)//30000)]@np.stack([x,y]).T
    def measure(t):
        c,d=np.cos(t),np.sin(t)
        ext=np.ptp(np.percentile(s@[[c,-d],[d,c]],[.25,99.75],axis=0),axis=0)
        return ext.sum()+.002*abs(t)
    angle=0
    for span in (45,1,.03):
        angle=min(np.linspace(angle-np.deg2rad(span),angle+np.deg2rad(span),91),key=measure)
    x=x*np.cos(angle)+y*np.sin(angle)
    return np.stack([x,np.cross(up,x),up])

def check_points(p,manual_override=False):
    low,high=p.min(0),p.max(0)
    tolerance=np.linalg.norm(high-low)*1e-8
    require(np.isfinite(p).all() and tolerance>0 and abs(low[2])<=tolerance and
            np.max(np.abs((low+high)[:2]))<=tolerance,'底部中心或落地坐标校验失败')
    contact=p[p[:,2]<=tolerance,:2]
    if manual_override:return len(contact)
    require(len(contact)>=3 and np.linalg.matrix_rank(contact-contact.mean(0),tol=tolerance*1e-3)==2,'没有找到非共线的接地点')
    require(contact_margin(contact,p[:,:2].mean(0))>tolerance,'接地点无法稳定支撑几何重心，未写入')
    require(not two_feet(p[p[:,2]<=tolerance*1e5,:2]),'底部仅有两处集中支撑，未写入')
    return len(contact)

def bake(data,action='auto',rotation=None,pivot=None,factor=None,asset=None,trace=None):
    doc=Document(data)
    mat,axes,counts=inspect_fbx(data)
    if trace is not None:trace['unit']=counts[-1]
    raw=vertices(doc)
    require(len(raw)==counts[0],'顶点数不一致')
    manual=action in ('back','right','left','top','bottom','rotate')
    require(manual or action in ('auto','retry','resize'),'未知朝向操作')
    if stamped(doc) and action!='retry':
        expected=np.eye(4)[:,:3]
        expected[3,2]=-raw[:,2].min()
        require(axes==(0,4,3) and np.allclose(mat,expected),'已处理文件的坐标发生变化')
        if action=='resize':
            require(factor is not None and np.isfinite(factor) and factor>0 and factor!=1,'缩放倍率无效或未改变')
            require(doc.dump()==data,'不支持的 FBX 二进制布局')
            # Scale the mesh and pivot together without re-solving its pose.
            if trace is not None:trace.update(delta=np.eye(3)*factor)
            scaled=raw*factor
            shift=-bottom(scaled)
            baked,report=apply_basis(doc,raw,np.eye(3)*factor,np.eye(3),counts,shift,manual_pose(doc))
            require(np.allclose(vertices(Document(baked)),scaled,rtol=1e-10,atol=1e-10),'尺寸回读不一致')
            cm=100*counts[-1]
            return baked,f'等比缩放 ×{factor:.8g}，尺寸 {np.round(np.ptp(raw,0)*cm,2)} → {np.round(np.ptp(scaled,0)*cm,2)} cm'
        if not manual:check_points(raw-bottom(raw),manual_pose(doc))
        if not manual:return data,'已校正，保持不变'
    elif manual or action=='resize':
        raise ValueError('原模型已更改，请先重新识别')
    require(doc.dump()==data,'不支持的 FBX 二进制布局')
    axis=axes[1]
    require(axis<6,'缺少上轴')
    u=np.eye(3)[axis//2]*(-1 if axis%2 else 1)
    x=np.eye(3)[(axis//2+2)%3]
    transform=np.stack([x,np.cross(u,x),u])@mat[:3].T
    # A clicked view is already expressed in the baked +X/+Z coordinates.
    if manual:transform=np.eye(3)
    require(np.linalg.det(transform)>0,'镜像或退化变换无法安全写入')
    p=raw@transform.T
    p-=.5*(p.max(0)+p.min(0))
    scale=np.linalg.norm(np.ptp(p,0))
    require(scale>0,'无有效尺寸')
    p/=scale
    if action=='rotate':
        basis=np.asarray(rotation,dtype=float)
        require(basis.shape==(3,3) and np.isfinite(basis).all() and
                np.allclose(basis@basis.T,np.eye(3),atol=1e-9,rtol=0),'三维旋转无效')
    elif manual:
        # Camera vectors match the six rendered views in the baked FBX frame.
        front=np.array(dict(back=(-1,0,0),right=(0,1,0),left=(0,-1,0),
                            top=(0,0,1),bottom=(0,0,-1))[action],float)
        up=np.array([0.,0.,1.])
        if front[2]:
            # Match the screen-up vector in the selected top/bottom screenshot.
            up=np.array([-front[2],0.,0.])
        basis=np.stack([front,np.cross(up,front),up])
    else:
        basis=automatic_basis(doc,counts,p)
    if manual and pivot is None and not np.allclose(bottom(raw),0,atol=scale*1e-8):
        pivot=-bottom(raw@basis.T)
    multiplier=1.
    size_report=''
    if asset is not None and not manual and not stamped(doc):
        from size_model import tag_for,match,recommend
        rule=match(tag_for(asset))
        # Compute extents in the final frame, before baking rotation and scale together.
        dims=np.ptp(raw@(basis@transform).T,axis=0)*(100*counts[-1])
        multiplier,reason=recommend(dims,rule) if rule else (.1,'标签未匹配，默认缩放')
        require(np.isfinite(multiplier) and multiplier>0,'自动缩放倍率无效')
        transform=transform*multiplier
        size_report=(f"尺寸 {rule['name'] if rule else '未知类别'}（{reason}） ×{multiplier:.8g}，"
                     f"{dims.round(2)} → {(dims*multiplier).round(2)} cm；")
    if trace is not None:trace.update(delta=basis@transform if stamped(doc) else basis*multiplier)
    baked,report=apply_basis(doc,raw,transform,basis,counts,pivot,manual)
    return baked,size_report+report

def triangles(doc,counts,p):
    idx,=[v for path,c,n,v,l in doc.nodes if n==b'PolygonVertexIndex']
    import zlib,struct
    num,enc,length=struct.unpack_from('<III',idx,1)
    require(idx[:1]==b'i' and num==counts[1]*3 and len(idx)==length+13,'三角形索引格式异常')
    f=np.frombuffer(zlib.decompress(idx[13:]) if enc else idx[13:],'<i4').reshape(-1,3).copy()
    f[:,2]=~f[:,2]
    require(f.min()>=0 and f.max()<len(p),'三角形索引越界')
    return f

def automatic_basis(doc,counts,p):
    f=triangles(doc,counts,p)
    a=predict2(np.ascontiguousarray(p,np.float32),f)
    up=ground(p,a['axes'][4])
    feats,axis_scores=features(a)
    # Always give the best horizontal face, including ties and rotational symmetry.
    order,_,_=rank(a,feats,axis_scores,None)
    j=next(k for k in order if k<4)
    return horizontal(p,up,a['axes'][j])

def apply_basis(doc,raw,transform,basis,counts,pivot=None,manual_override=False):
    require(np.allclose(basis@basis.T,np.eye(3),atol=1e-8) and np.linalg.det(basis)>0,'坐标轴校验失败')
    linear=basis@transform
    pts=raw@linear.T
    low,high=pts.min(0),pts.max(0)
    offset=(low+high)/2
    offset[2]=low[2]
    contacts=check_points(pts-offset,manual_override)
    pivot=np.zeros(3) if pivot is None else np.asarray(pivot,float)
    require(pivot.shape==(3,) and np.isfinite(pivot).all(),'轴心坐标无效')
    offset+=pivot
    pts-=offset
    baked=rewrite(doc,linear,offset,pivot[2],manual_override)
    new=Document(baked)
    require(stamped(new) and np.array_equal(vertices(new),pts),'写入后网格回读失败')
    mat2,axes2,counts2=inspect_fbx(baked)
    expected=np.eye(4)[:,:3]
    expected[3,2]=pivot[2]
    require(counts==counts2 and axes2==(0,4,3) and np.allclose(mat2,expected),f'FBX 坐标、节点变换或网格信息异常 {axes2} {mat2} {counts2}')
    check_points(vertices(new)+pivot,manual_override)
    require(new.nodes==doc.nodes,'回读属性与预期不一致')
    return baked,f'完成，正面 +X，上方 +Z，接触顶点 {contacts}，轴心偏移 {pivot.round(5)}，原坐标正面 {basis[0].round(5)}，上方 {basis[2].round(5)}'

def process(path,action='auto',member=None,expected_hash=None,on_model=None,rotation=None,pivot=None,factor=None):
    path=Path(path)
    require(not path.is_symlink() and path.is_file(),'请选择普通 ZIP 或 FBX 文件')
    original=path.stat()
    iszip=path.suffix.lower()=='.zip'
    def update(payload,name):
        if expected_hash is not None:
            require(hashlib.sha256(payload).hexdigest()==expected_hash,'文件已变化，请重新加载资产')
        updated,report=bake(payload,action,rotation,pivot,factor,asset=dict(path=str(path),member=name))
        require(action!='rotate' or updated!=payload,'姿态及轴心均未改变，未覆盖原文件')
        if on_model:on_model(updated,name,report)
        return updated,report
    require(iszip or path.suffix.lower()=='.fbx','只支持 ZIP 或 FBX')
    tmp=None
    try:
        results=[]
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.MeshFacing-',suffix='.tmp',delete=False) as target:
            tmp=Path(target.name)
            changed=False
            if iszip:
                with zipfile.ZipFile(path) as src,zipfile.ZipFile(target,'w') as dst:
                    models=[i.filename for i in src.infolist() if i.filename.lower().endswith('.fbx')]
                    require(len(set(models))==len(models),'压缩包中有重名 FBX')
                    require(member is not None or action=='auto','请指定压缩包内的资产')
                    dst.comment=src.comment
                    expected=[]
                    for item in src.infolist():
                        payload=src.read(item)
                        if item.filename.lower().endswith('.fbx') and (member is None or item.filename==member):
                            updated,report=update(payload,item.filename)
                            changed|=updated!=payload
                            payload=updated
                            results.append(item.filename+' '+report)
                        expected.append((item.filename,hashlib.sha256(payload).digest()))
                        dst.writestr(copy.copy(item),payload)
                require(results,'ZIP 中未找到 FBX')
            else:
                data=path.read_bytes()
                output,report=update(data,'')
                changed=data!=output
                results.append(report)
                target.write(output)
            if not changed:return results
            target.flush()
            os.fsync(target.fileno())
        if iszip:
            with zipfile.ZipFile(tmp) as check:
                require(expected==[(m.filename,hashlib.sha256(check.read(m)).digest()) for m in check.infolist()],'ZIP 内容校验失败')
        else:require(tmp.read_bytes()==output,'文件写入校验失败')
        now=path.stat()
        require((original.st_ino,original.st_size,original.st_mtime_ns)==(now.st_ino,now.st_size,now.st_mtime_ns),'处理期间源文件已变化')
        os.replace(tmp,path)
        return results
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)
