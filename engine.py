import sys,ctypes as ct,zipfile,io,math
from pathlib import Path
import numpy as np
from PIL import Image
import cv2
root=Path(__file__).resolve().parent
import ufbx
cast=ct.CDLL(str(root/'rays.dll')).cast
P=ct.c_void_p
cast.argtypes=[ct.c_int,P,ct.c_int,P,P,ct.c_int,ct.c_float,P,P,P]
cast.restype=None
def view_axes(a,e):
    d=np.array([np.cos(a)*np.cos(e),np.sin(a)*np.cos(e),np.sin(e)])
    r=np.array([-np.sin(a),np.cos(a),0])
    return np.array([r,np.cross(r,d),d])

def ray(p,f,t,el=0,w=180):
    axes=view_axes(*np.radians([t,el])).astype('f')
    z=np.full((w,w),-10,np.float32)
    ids=np.full((w,w),-1,np.int32)
    uv=np.empty((w,w,2),np.float32)
    cast(len(p),p.ctypes.data,len(f),f.ctypes.data,axes.ctypes.data,w,w*.96,z.ctypes.data,ids.ctypes.data,uv.ctypes.data)
    return z,ids,uv
def array(v,n):
    return np.fromiter((a for row in v for a in row),np.float32,count=n*len(v)).reshape(-1,n)
import numpy as np
import cv2
from scipy.spatial import cKDTree


def support(p):
    # Uniform sphere plus explicit scene axes. Refine the best contact plane.
    def frame(u):
        x=np.eye(3)[np.argmin(abs(u))]
        x=x-x.dot(u)*u
        x/=np.linalg.norm(x)
        return np.stack([x,np.cross(u,x),u])
    def score(u):
        q=p@frame(u).T
        lo,hi=np.percentile(q,[.25,99.75],axis=0)
        base=q[q[:,2]<lo[2]+.014,:2]
        hull=cv2.convexHull(base.astype('f'))
        area=cv2.contourArea(hull)
        coverage=area/(np.prod((hi-lo)[:2])+1e-8)
        center=cv2.pointPolygonTest(hull,tuple(map(float,q[:,:2].mean(0))),True)
        return .4*coverage+.3*min(1,len(base)/len(p)*9)+.45*center+.32*u[2]
    a=np.arange(144)+.5
    z=1-a/72
    r=(1-z*z)**.5
    dirs=np.vstack((np.eye(3),-np.eye(3),np.column_stack((r*np.cos(a*2.39996),r*np.sin(a*2.39996),z))))
    u=max(dirs,key=score)
    for step in (.09,.03,.01):
        v=np.array([[i*step,j*step,1] for i in range(-1,2) for j in range(-1,2)])@frame(u)
        u=max(v/np.linalg.norm(v,axis=1)[:,None],key=score)
    return frame(u),score

def predict2(p,f):
    s=p[::max(1,len(p)//24000)].astype(float)
    basis,support_score=support(s)
    v=s@basis.T
    def rot(t):
        c,h=np.cos(np.radians(t)),np.sin(np.radians(t))
        return np.array([[c,h,0],[-h,c,0],[0,0,1]])
    def box(t):
        return np.ptp(np.percentile(v@rot(t).T,[.4,99.6],axis=0),axis=0)[:2].sum()
    obb=min(range(90),key=box)
    cloud=v-(np.percentile(v,99.6,axis=0)+np.percentile(v,.4,axis=0))/2
    def mirror(t):
        pts=v@rot(t).T
        pts[:,1]-=np.mean(np.percentile(pts[:,1],[.5,99.5]))
        dist=cKDTree(pts).query(pts[::5]*[1,-1,1])[0]
        return np.mean(np.minimum(dist,.045))+.04*(box(t)/box(obb)-1)
    coarse=min(list(range(0,180,6))+[obb,obb+90],key=mirror)
    a=min(range(coarse-3,coarse+4),key=mirror)
    basis=rot(a)@basis
    q=np.ascontiguousarray(p@basis.T,dtype='f')
    q-=.5*(q.max(0)+q.min(0))
    depths=[]
    def view(t,e):
        z=ray(q,f,t,e,224)[0]
        depths.append(z)
        m=(z>-5).astype('uint8')
        # Exclude narrow wires and isolated scan fragments from scoring only.
        core=cv2.morphologyEx(m,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(5,5)))
        if core.sum()<.4*m.sum():core=m
        y,x=np.where(core)
        z=z[y.min():y.max()+1,x.min():x.max()+1]
        mask=core[y.min():y.max()+1,x.min():x.max()+1]>0
        b=z[:,::-1]
        both=mask&mask[:,::-1]
        sym=np.sum(np.exp(-np.abs(z[both]-b[both])/.035))/np.sum(mask|mask[:,::-1])
        d=z[mask]
        hist=np.histogram(d,40,(-.6,.6))[0]/len(d)
        entropy=-np.sum(hist*np.log2(hist+1e-12))
        lo,hi=np.percentile(d,[3,97])
        recess=np.mean(np.clip((hi-d)/max(.065,hi-lo),0,1))
        g=np.concatenate([np.abs(np.diff(u,axis=0))[(w[1:]&w[:-1])] for u,w in ((z,mask),(z.T,mask.T))])
        detail=np.mean(np.minimum(g,.013))
        return np.array([sym,entropy,len(d)/224**2,recess,detail])
    directions=[(i,0) for i in range(0,360,90)]+[(0,90),(0,-90)]
    m=np.array([view(*d) for d in directions])
    near=np.array([view(t,18 if e==0 else e*.8) for t,e in directions])
    def quality(m):
        return .12*m[:,1]+1.1*m[:,2]+.41*m[:,3]+32*m[:,4]+.38*m[:,0]
    scores=.7*quality(m)+.3*quality(near)
    scores[4:]-=[.21,.48]
    winner=scores.argmax()
    # Compare 3D surfaces under actual rotations, independently of view scores.
    w=v@rot(a).T
    w-=np.mean(np.percentile(w,[.3,99.7],axis=0),axis=0)
    tree=cKDTree(w)
    errors=[np.percentile(tree.query(w[::2]@rot(t).T)[0],95) for t in (90,180)]

    axes=basis[[0,1,0,1,2,2]]*np.array([1,1,-1,-1,1,-1])[:,None]
    order=np.array([[0,2,1,3,4,5],[1,3,2,0,4,5],[2,0,3,1,4,5],[3,1,0,2,4,5],[4,5,1,3,2,0],[5,4,1,3,0,2]])[winner]
    return dict(z=np.array(depths),m=m,near=near,axes=axes,base=scores,errors=errors,order=order,
                support=np.array([support_score(d) for d in axes]))

def extract(path,out,images=False):
    import hashlib
    from contextlib import nullcontext
    with (zipfile.ZipFile(path) if path.suffix.lower()=='.zip' else nullcontext(None)) as z:
        if z:
            files=[n for n in z.namelist() if n.lower().endswith('.fbx')]
            if len(files)!=1: raise ValueError("请指定单个 FBX")
            data=z.read(files[0])
        else:data=path.read_bytes()
        digest=hashlib.sha256(data).hexdigest()
        scene=ufbx.load_memory(data,ignore_embedded=True,load_external_files=False)
        st=scene.settings
        nodes=list(scene.nodes)
        meshes=list(scene.meshes)
        node,=[n for n in nodes if n.mesh is not None]
        mesh,=meshes
        mat=np.array(node.geometry_to_world).T[:,:3]
        up=int(st.axes.up)
        u=np.eye(3)[up//2]*(-1 if up%2 else 1)
        # Express scene geometry in a right-handed frame with vertical Z.
        x=np.eye(3)[(up//2+2)%3]
        transform=np.stack([x,np.cross(u,x),u])@mat
        if mesh.num_indices!=mesh.num_triangles*3 or mesh.num_faces!=mesh.num_triangles:raise ValueError("需要三角网格")
        p=array(mesh.vertices,3)@transform.T
        p-=.5*(p.min(0)+p.max(0))
        p=np.ascontiguousarray(p/np.linalg.norm(np.ptp(p,0)),np.float32)
        f=np.fromiter(mesh.vertex_indices,np.int32,count=mesh.num_indices).reshape(-1,3)

        result=predict2(p,f)
        np.savez_compressed(out,**result,transform=transform,digest=digest,triangles=len(f))
        if images:
            from ranking import decide
            decision=decide(result)
            render(z,mesh,p,f,result,decision,out)

def material(mesh,texture):
    uv=mesh.vertex_uv
    if not texture or not uv.exists or len(uv.indices)!=mesh.num_indices:return None
    tex=array(uv.values,2)
    ix=np.fromiter(uv.indices,np.int32,count=mesh.num_indices).reshape(-1,3)
    img=Image.open(io.BytesIO(texture)).convert('RGB')
    img.thumbnail((4096,4096))
    return tex,ix,np.asarray(img)

def surface(d,ids,bar,mask,mat,scale,source=None):
    if mat is not None:
        tex,ix,rgb=mat
        faces=ids[mask]
        if source is not None:faces=source[faces]
        tri=tex[ix[faces]]
        coord=tri[:,0]+((tri[:,1:]-tri[:,:1])*bar[mask][:,:,None]).sum(1)
        return rgb[((1-coord[:,1])%1*(len(rgb)-1)).astype(int),(coord[:,0]%1*(rgb.shape[1]-1)).astype(int)]
    gy,gx=np.gradient(d)
    gx*=scale/(960*.96)
    gy*=scale/(960*.96)
    light=(.8+350*gx-400*gy)/np.sqrt(1+900**2*(gx*gx+gy*gy))
    return (.32+.67*np.clip(light[mask,None],0,1))*np.array([175,196,213])

def render(z,mesh,p,f,result,decision,out,texture=None,views=None):
    axes=result['axes'][decision['layout']]
    q=np.ascontiguousarray(p@axes[[0,2,4]].T,np.float32)
    q-=.5*(q.max(0)+q.min(0))
    files=[n for n in z.namelist() if n.lower().endswith('diffuse.png')] if z else []
    mat=material(mesh,texture or (z.read(files[0]) if len(files)==1 else None))
    for j,(t,e) in enumerate(views or [(0,0),(180,0),(36,23),(90,0),(-90,0),(0,90),(0,-90)]):
        d,ids,bar=ray(q,f,t,e,960)
        mask=ids>=0
        y,x=np.where(mask)
        col=surface(d,ids,bar,mask,mat,960*.96)
        canvas=np.full((*mask.shape,3),[244,246,248],np.uint8)
        canvas[mask]=col
        Image.fromarray(canvas[y.min():y.max()+1,x.min():x.max()+1]).save(out.with_name(f'{out.stem}_{j}.png'))
