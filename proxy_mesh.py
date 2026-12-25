"""Build disposable previews from an already baked single static mesh."""
import numpy as np
from support_plane import bottom

def prepare(data,file,texture=None):
    from bake import Document,inspect_fbx,vertices,triangles,stamped,require,ConvexHull
    doc=Document(data)
    require(stamped(doc),'请先完成自动校正')
    counts=inspect_fbx(data)[2]
    p=vertices(doc)
    pivot=-bottom(p)
    p=p-(p.max(0)+p.min(0))/2
    scale=np.linalg.norm(np.ptp(p,0))
    p/=scale
    f=triangles(doc,counts,p)
    hull=ConvexHull(p)
    out=dict(points=p[hull.vertices],
             scale=scale,pivot=pivot,cm=100*counts[-1],
             p3=p.astype('f'),f3=f)
    if texture:
        from engine import material,ufbx
        try:
            scene=ufbx.load_memory(data,ignore_embedded=True,load_external_files=False)
            mesh=scene.meshes[0]
            mat=material(mesh,texture)
            if mat:out.update(tex=mat[0],ix=mat[1],rgb=mat[2])
        except Exception as e:print('三维预览使用几何着色',e)
    for i,n in enumerate((30,60,110)):
        x,y,z=np.floor((p+.5)*n).astype(np.int64).T
        _,ids=np.unique((x*128+y)*128+z,return_inverse=True)
        ids=ids.reshape(-1)
        freq=np.bincount(ids)
        v=np.array([np.bincount(ids,w)/freq for w in p.T]).T
        faces=ids[f].astype(np.int32)
        a,b,c=np.sort(faces,axis=1).T
        mask=(a!=b)&(b!=c)
        keys=(a.astype(np.int64)*len(v)+b)*len(v)+c
        _,keep=np.unique(keys[mask],return_index=True)
        faces=faces[mask][keep]
        if not len(faces):v,faces=p,f
        elif 'tex' in out:out['source'+str(i)]=np.flatnonzero(mask)[keep].astype('i')
        out['p'+str(i)]=np.ascontiguousarray(v,'f')
        out['f'+str(i)]=np.ascontiguousarray(faces,'i')
    np.savez(file,**out)
