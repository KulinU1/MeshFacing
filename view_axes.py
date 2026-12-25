"""Camera directions in the baked +X front, +Z up frame, in screenshot order."""
FACES=('正视','后视','侧视 +Y','侧视 −Y','俯视','仰视')
ANGLES=((0,0),(180,0),(90,0),(-90,0),(0,90),(0,-90))

def front_matrix(face,turns):
    """Map the camera's outward, screen-right and screen-up vectors to XYZ."""
    from math import radians,sin,cos
    a,e=map(radians,ANGLES[face])
    c,s,h,v=map(round,(cos(a),sin(a),cos(e),sin(e)))
    front=[c*h,s*h,v]
    right=[-s,c,0]
    up=[-c*v,-s*v,h]
    for _ in range(turns%4):
        right,up=[-x for x in up],right
    return [front,right,up]
