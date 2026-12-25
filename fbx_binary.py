"""Lossless node/property transport for binary FBX scan packages."""
import struct,zlib
import numpy as np

def require(ok,msg):
    if not ok:raise ValueError(msg)

class Document:
    def __init__(self,b):
        require(b.startswith(b'Kaydara FBX Binary  \x00\x1a\x00'),'仅支持二进制 FBX')
        self.header=b[:27]
        self.fmt=struct.Struct('<QQQB' if struct.unpack_from('<I',b,23)[0]>=7500 else '<IIIB')
        self.nodes=[]
        def read(start,stop,path):
            while start+self.fmt.size<=stop:
                end,count,size,n=self.fmt.unpack_from(b,start)
                if not end:
                    self.nodes.append((None,0,b'',b'',len(path)))
                    return start+self.fmt.size
                pos=start+self.fmt.size
                name=b[pos:pos+n]
                pos+=n
                require(pos+size<=end<=stop,'FBX 节点范围异常')
                self.nodes.append((path+(name,),count,name,b[pos:pos+size],len(path)))
                if pos+size<end:require(read(pos+size,end,path+(name,))==end,'FBX 节点边界异常')
                start=end
            return start
        end=read(27,len(b),())
        self.tail=b[end:]
    def dump(self):
        b=bytearray(self.header)
        parents=[]
        for path,count,name,data,depth in self.nodes:
            while len(parents)>depth:
                pos=parents.pop()
                struct.pack_into('<Q' if self.fmt.size==25 else '<I',b,pos,len(b))
            if path is None:
                b.extend(bytes(self.fmt.size))
            else:
                parents.append(len(b))
                b.extend(self.fmt.pack(0,count,len(data),len(name)))
                b.extend(name)
                b.extend(data)
        require(not parents,'FBX 结束标记不完整')
        # Keep the 16-byte footer identifier and realign the version/trailer.
        require(len(self.tail)>=160 and self.tail[-16:]==bytes.fromhex('f85a8c6adef5d97eece90ce3758f290b'),'不支持的 FBX 尾部')
        b.extend(self.tail[:16])
        b.extend(bytes(16-len(b)%16))
        b.extend(self.tail[-144:])
        return bytes(b)
def prop(data):
    if not data.startswith(b'S'):return b''
    return data[5:5+struct.unpack_from('<I',data,1)[0]]

MODEL=(b'Objects',b'Model',b'Properties70')
AXES={b'UpAxis':2,b'UpAxisSign':1,b'FrontAxis':1,b'FrontAxisSign':-1,
      b'CoordAxis':0,b'CoordAxisSign':1,b'OriginalUpAxis':2,b'OriginalUpAxisSign':1}
ZERO={b'PreRotation',b'PostRotation',b'RotationOffset',b'RotationPivot',b'ScalingOffset',
      b'ScalingPivot',b'Lcl Translation',b'Lcl Rotation',b'GeometricTranslation',b'GeometricRotation'}
ONE={b'Lcl Scaling',b'GeometricScaling'}
MARK=b'MeshFacing_Baked_V1'
HANGING=b'MeshFacing_Hanging'

MANUAL=b'MeshFacing_ManualPose'

def manual_pose(doc):
    return any(p==MODEL+(b'P',) and prop(v) in (HANGING,MANUAL) and v.endswith(string(b'1'))
               for p,c,n,v,l in doc.nodes)

def values(data):
    require(data[:1] in (b'd',b'f'),'FBX 向量格式不支持')
    count,encoded,size=struct.unpack_from('<III',data,1)
    require(encoded in (0,1) and size==len(data)-13,'FBX 数组长度异常')
    raw=zlib.decompress(data[13:]) if encoded else data[13:]
    v=np.frombuffer(raw,dtype='<'+chr(data[0]))
    require(v.size==count and np.isfinite(v).all(),'FBX 向量异常')
    return v.reshape(-1,3)

def vector_data(v):
    data=zlib.compress(v.astype('<f8',copy=False).tobytes(),1)
    return b'd'+struct.pack('<III',v.size,1,len(data))+data

def string(s):return b'S'+struct.pack('<I',len(s))+s

def checksum(doc):
    import hashlib
    h=hashlib.sha256()
    for path,count,name,data,level in doc.nodes:
        if path and (path[:2]==(b'Objects',b'Geometry') or path[:3]==MODEL or path[0]==b'GlobalSettings'):
            if name==b'P' and prop(data)==MARK:continue
            h.update(name)
            h.update(data)
    return h.hexdigest().encode()

def stamped(doc):
    return any(p==MODEL+(b'P',) and prop(v)==MARK and v.endswith(string(checksum(doc)))
               for p,c,n,v,l in doc.nodes)

def rewrite(doc,linear,offset,lift=0.,manual_override=False):
    # Copy all other properties verbatim, including UV sets, material indices and media.
    seen=set()
    nodes=[]
    pointsets=0
    insert=None
    has_translation=False
    inverse=np.linalg.inv(linear)
    for p,c,n,v,l in doc.nodes:
        if p==MODEL:insert=len(nodes)+1
        if p and p[0]==b'Objects' and l==1:
            require(n not in (b'Deformer',b'Pose',b'AnimationCurve',b'AnimationCurveNode',b'Constraint'),'不支持带蒙皮、动画或约束的模型')
        if n==b'P':
            key=prop(v)
            if p[0]==b'GlobalSettings' and key in AXES:
                require(v[-5:-4]==b'I','FBX 坐标属性异常')
                v=v[:-4]+struct.pack('<i',AXES[key])
                seen.add(key)
            if p[:3]==MODEL:
                if key in (MARK,HANGING,MANUAL):continue
                if key in ZERO|ONE:
                    require(v[-27::9]==b'DDD','FBX 变换属性异常')
                    v=v[:-27]+(b'D'+struct.pack('<d',float(key in ONE)))*3
                    if key==b'Lcl Translation':
                        has_translation=True
                        v=v[:-8]+struct.pack('<d',lift)
        if p and p[:2]==(b'Objects',b'Geometry'):
            if n==b'Vertices':
                pointsets+=1
                v=vector_data(values(v)@linear.T-offset)
            elif n in (b'Normals',b'Tangents',b'Binormals'):
                a=values(v)@(inverse if n==b'Normals' else linear.T)
                norm=np.linalg.norm(a,axis=1,keepdims=True)
                v=vector_data(a/np.where(norm>0,norm,1))
        nodes.append((p,c,n,v,l))
    require(pointsets==1 and insert and set(AXES)-{b'OriginalUpAxis',b'OriginalUpAxisSign'}<=seen,'需要单一静态网格和完整的 FBX 坐标系')
    if lift and not has_translation:
        translation=b''.join(map(string,[b'Lcl Translation',b'Lcl Translation',b'',b'A']))
        translation+=b''.join(b'D'+struct.pack('<d',val) for val in (0.,0.,lift))
        nodes.insert(insert,(MODEL+(b'P',),7,b'P',translation,3))
    if manual_override:
        value=b''.join(map(string,[MANUAL,b'KString',b'',b'U',b'1']))
        nodes.insert(insert,(MODEL+(b'P',),5,b'P',value,3))
    doc.nodes=nodes
    mark=b''.join(map(string,[MARK,b'KString',b'',b'U',checksum(doc)]))
    nodes.insert(insert,(MODEL+(b'P',),5,b'P',mark,3))
    return doc.dump()
