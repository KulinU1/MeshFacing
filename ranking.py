from pathlib import Path
import cv2
import numpy as np
opp=np.array([2,3,0,1,5,4])
pairs=np.array([[0,2],[1,3],[4,5]])
states=['单面候选','正反待选','跨轴待选','几何近似等价']
def details(z):
    m=z>-5
    y,x=np.where(m)
    d=z[y.min():y.max()+1,x.min():x.max()+1]
    mask=(d>-5).astype('f')
    r,c=np.indices(d.shape)
    center=((r/d.shape[0]-.5)**2+(c/d.shape[1]-.5)**2)<.09
    v=d[mask>0]
    lo,hi=np.percentile(v,[5,95])
    depth=np.clip((hi-d)/max(.06,hi-lo),0,1)
    def mean(a,region):
        return (a*mask*region).sum()/max(1,(mask*region).sum())
    feat=[mean(depth,center),mean(depth,~center),np.mean(mask[center])]
    for width in (3,11,31):
        smooth=cv2.blur(d*mask,(width,width))/np.maximum(cv2.blur(mask,(width,width)),1e-6)
        residual=np.clip((d-smooth)/.025,-1,1)
        feat.extend([mean(np.abs(residual),center),mean(np.abs(residual),~center),mean(residual>.18,center)])
    return np.array(feat)

def features(a):
    m,near=a['m'],a['near']
    z=a['z']
    scale=np.array([details(d) for d in z])
    delta=abs(scale[:6]-scale[6:])
    # Retain view quality plus contrast between central relief and peripheral detail.
    x=np.column_stack((m,near,scale[:6],delta,abs(m-near)))
    # Backing surface candidates perpendicular to each candidate front.
    up=np.array([max(a['support'][[j for j in range(6) if j not in (i,opp[i])]]) for i in range(6)])
    prior=up-up.max()
    base=a['base']+.24*prior
    axis=base[pairs].max(1)+.07*m[pairs,0].mean(1)
    return x,axis

def fit(data):
    # One paired difference per model, shrink corrections towards the geometric baseline.
    diff=np.array([x[k]-x[opp[k]] for x,k,b in data])
    scale=np.sqrt(np.mean(diff**2,axis=0)).clip(1e-4)
    mat=diff/scale
    weights=np.linalg.solve(mat.T@mat+len(diff)*2*np.eye(mat.shape[1]),mat.T@np.ones(len(mat)))
    return weights/scale

def rank(a,x,axis,w):
    ax=axis.argsort()[::-1]
    order=[]
    margin=[]
    for i in ax:
        j,k=pairs[i]
        b=a['base'][j]-a['base'][k]
        value=b if w is None else b+.16*np.tanh((x[j]-x[k])@w)
        order.extend([j,k] if value>=0 else [k,j])
        margin.append(abs(value))
    return order,margin[0],axis[ax[0]]-axis[ax[1]]

def decide(a,w=None):
    x,axis=features(a)
    order,gap,axisgap=rank(a,x,axis,w)
    j,k=order[:2]
    axes=a['axes']
    # Compare opposing views after a half turn about the estimated vertical.
    z=a['z']
    local=0.
    for v in range(4):
        l,r=z[v],z[opp[v]]
        both=(l>-5)&(r>-5)
        residual=(both&(abs(l-r)>.018))|((l>-5)^(r>-5))
        blobs=cv2.connectedComponentsWithStats(cv2.morphologyEx(residual.astype('uint8'),cv2.MORPH_OPEN,np.ones((3,3),'uint8')))[2]
        local=max(local,max(blobs[1:,4],default=0)/max(1,((l>-5)|(r>-5)).sum()))
    # Require consistent central relief versus peripheral relief at three scales.
    center=x[:,[13,16,19]]-x[:,[14,17,20]]
    contrast=center[j]-center[k]
    conflict=contrast.min()<-.01 and contrast.max()>.01
    symmetric=j<4 and min(a['errors'])<.021
    if symmetric and local<.012:state=3
    elif axisgap<.055:state=2
    elif symmetric or gap<.065 or conflict:state=1
    else:state=0
    sides=[v for v in range(6) if v not in (j,k)]
    up=max(sides,key=lambda v:a['support'][v])
    right=np.cross(axes[up],axes[j])
    c=int(np.argmax(axes@right))
    layout=[j,k,c,opp[c],up,opp[up]]
    return dict(state=state,layout=layout,order=order,gap=gap,axisgap=axisgap,local=local,axis=axis,contrast=contrast)
