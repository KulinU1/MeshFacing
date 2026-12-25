"""Support tests in model space, independent of the user's pivot."""
import numpy as np
from scipy.spatial import ConvexHull,QhullError

def contact_margin(xy,center):
    if len(xy)<3:return -np.inf
    try:
        edges=ConvexHull(xy).equations
    except QhullError:return -np.inf
    return -np.max(edges[:,:2]@center+edges[:,2])

def two_feet(xy):
    # Two compact, separated contact patches can straddle the centre on
    # opposite corners. Count their spread, not the number of mesh vertices.
    if len(xy)<3:return True
    def squares(a):
        d=xy-a
        return np.einsum('ij,ij->i',d,d)
    da=squares(xy[squares(xy[0]).argmax()])
    db=squares(xy[da.argmax()])
    return np.minimum(da,db).max() < .12**2*da.max()

def stable_normals(points,hull):
    # Any supporting plane containing the projected centre has at least one
    # triangulated hull face containing it. Merge coplanar faces before scoring.
    n=-hull.equations[:,:3]
    a,b,c=points[hull.simplices].transpose(1,0,2)
    center=points.mean(0)
    signs=np.array([np.einsum('ij,ij->i',np.cross(y-x,center-x),n)
                    for x,y in ((a,b),(b,c),(c,a))])
    inside=(signs.min(0)>=-1e-12)|(signs.max(0)<=1e-12)
    _,ids=np.unique(n[inside].round(10),axis=0,return_index=True)
    return n[inside][ids]

def choose(points,normals,rough,center,priority=None):
    # Score the footprint near the intended pose. Exact contacts must bear
    # the centre even if points just above the plane make a larger footprint.
    best=None
    alignment=normals@rough if priority is None else priority
    diag=np.linalg.norm(np.ptp(points,axis=0))
    for j in np.argsort(-alignment):
        if alignment[j]<=0:break
        if best is not None and alignment[j]+.025<best[0]:break
        up=normals[j]
        side=np.cross(up,np.eye(3)[np.argmin(abs(up))])
        side/=np.linalg.norm(side)
        frame=np.stack([side,np.cross(up,side)])
        z=points@up
        z-=z.min()
        exact=z<=diag*1e-8
        mid=frame@center
        margin=contact_margin(points[exact]@frame.T,mid)
        if margin<=diag*1e-8:continue
        near=points[z<=diag*.001]@frame.T
        if two_feet(near):continue
        broad=contact_margin(near,mid)
        score=alignment[j]+.025*min(1.,(broad+margin)/(.4*diag))
        if best is None or score>best[0]:best=score,up
    if best is None:raise ValueError('没有找到能支撑几何重心的底面，未写入')
    return best[1]

def bottom(p):
    lo,hi=p.min(0),p.max(0)
    return np.array([(lo[0]+hi[0])/2,(lo[1]+hi[1])/2,lo[2]])
