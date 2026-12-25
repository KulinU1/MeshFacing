import math
import numpy as np
from PySide6.QtCore import Qt,QPointF,Signal,QRectF
from PySide6.QtGui import QColor,QPen,QImage,QPainter,QPolygonF,QShortcut,QKeySequence
from PySide6.QtWidgets import (QWidget,QDialog,QSizePolicy,QCheckBox,QComboBox,
    QDoubleSpinBox,QFrame,QMessageBox)
from theme import box,button,label
from engine import cast,view_axes,surface
from view_axes import ANGLES,FACES
from support_plane import bottom

I=np.eye(3)
colors=['#da4049','#15966b','#236cee']

def rotation(i,t):
    m=I.copy()
    a,b=(i+1)%3,(i+2)%3
    m[a,a]=m[b,b]=math.cos(t)
    m[b,a]=math.sin(t)
    m[a,b]=-m[b,a]
    return m

class View(QWidget):
    changed=Signal()
    def __init__(self,file):
        super().__init__()
        with np.load(file) as z:
            self.mesh=[(z['p'+str(i)],z['f'+str(i)]) for i in range(4)]
            self.mat=(z['tex'],z['ix'],z['rgb']) if 'tex' in z else None
            self.mapping=[z.get('source'+str(i)) for i in range(4)]
            self.points=z['points']
            self.units=float(z['scale']) if 'scale' in z else 1.
            self.cm=float(z['cm']) if 'cm' in z else 1.
            self.initial=z['pivot'] if 'pivot' in z else np.zeros(3)
            self.pivot=self.initial.copy()
        self.translate=False
        self.arrows=[]
        self.sliding=None
        self.m=I.copy()
        self.az,self.el,self.zoom=.68,.36,1.
        self.standard=None
        self.cache_key=None
        self.level=2
        self.local=self.lock=False
        self.history=[]
        self.pick=None
        self.drag=None
        self.rings=[]
        self.message=''
        self.setMinimumSize(405,400)
        self.setMouseTracking(True)

    def camera(self,az,el):
        self.az,self.el,self.zoom=az,el,1.
        self.standard=None
        self.changed.emit()
        self.update()

    def preset(self,i):
        self.standard=i
        self.az,self.el=np.radians(ANGLES[i])
        self.zoom=1.
        self.changed.emit()
        self.update()

    def remember(self):
        self.history.append((self.m.copy(),self.lock,self.pivot.copy()))
        self.pick=None
        self.message=''

    def undo(self):
        if self.history:self.m,self.lock,self.pivot=self.history.pop()
        self.pick=None
        self.message=''
        self.changed.emit()

    def turn(self,i,t,base=None):
        if self.lock and i!=2:return
        if base is None:
            self.remember()
            base=self.m
        r=rotation(i,t)
        self.m=base@r if self.local and not self.lock else r@base
        self.changed.emit()

    def front(self):
        if abs(math.cos(self.el))<.05:
            self.message='请从侧面观察，避开垂直视角'
            self.changed.emit()
            return
        self.turn(2,-self.az)
        self.preset(0)

    def lock_vertical(self):
        self.lock=True
        self.message='已锁定当前竖直方向，仅允许水平旋转'
        self.changed.emit()

    def add_point(self,x,y):
        if not (0<=x<self.size_px and 0<=y<self.size_px) or self.depth[y,x]<=-9:
            self.message='请点在模型表面'
        else:
            center=(self.size_px-1)/2
            point=np.array([(x-center)/self.raster_scale,(y-center)/self.raster_scale,self.depth[y,x]])@self.axes+self.focus
            self.pick.append(point)
            if len(self.pick)==3:
                a,b,c=self.pick
                up=np.cross(b-a,c-a)
                if np.linalg.norm(up)<1e-8:
                    self.pick.pop()
                    self.message='三个点共线或太近，请重选第三点'
                else:
                    up/=np.linalg.norm(up)
                    if up@a>0:up=-up
                    self.remember()
                    front=self.m[0] if abs(up@self.m[0])<.98 else self.m[1]
                    side=np.cross(up,front)
                    side/=np.linalg.norm(side)
                    self.m=np.stack([np.cross(side,up),side,up])
                    self.lock_vertical()
                    self.camera(.68,.36)
        self.changed.emit()

    def paintEvent(self,event):
        w,h=self.width(),self.height()
        standard=self.standard is not None
        view=view_axes(self.az,self.el)
        axes=self.axes=np.ascontiguousarray(view@self.m,'f')
        lod=3 if self.pick is not None or (standard and not self.drag) else (0 if self.drag else self.level)
        world=self.points@self.m.T
        self.focus=np.zeros(3)
        if standard:
            self.focus=(world.max(0)+world.min(0))*.5@self.m
        n=self.size_px=960 if standard else min(w,h)
        self.raster_scale=n*(.96 if standard else .82*self.zoom)
        extent=np.ptp(world@view[:2].T,axis=0)
        scale=self.scale=.84*self.zoom*min(w/max(extent[0],1e-8),h/max(extent[1],1e-8)) if standard else self.raster_scale
        self.ratio=scale/self.raster_scale
        self.ox,self.oy=(w-n*self.ratio)/2,(h-n*self.ratio)/2
        p,f=self.mesh[lod]
        key=(n,lod,axes.tobytes(),self.focus.tobytes(),self.raster_scale)
        if key!=self.cache_key:
            if np.any(self.focus):p=np.ascontiguousarray(p-self.focus,'f')
            z=self.depth=np.full((n,n),-10,'f')
            face=np.full((n,n),-1,'i')
            uv=np.empty((n,n,2),'f')
            cast(len(p),p.ctypes.data,len(f),f.ctypes.data,axes.ctypes.data,n,self.raster_scale,
                 z.ctypes.data,face.ctypes.data,uv.ctypes.data)
            visible=face>=0
            pixels=self.pixels=np.zeros((n,n,4),np.uint8)
            pixels[visible,:3]=surface(z,face,uv,visible,self.mat,self.raster_scale,self.mapping[lod])
            pixels[visible,3]=255
            self.cache_key=key
        painter=QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(),QColor('#f4f6f8'))
        origin=np.array([w/2,h/2])
        def project(v):return QPointF(*(origin+view[:2]@(v-self.m@self.focus)*scale))
        basepoint=bottom(world)
        floor=basepoint[2]
        def g(x,y):return project([x,y,floor])
        painter.setPen(QPen(QColor('#91a7be'),1.4))
        painter.setBrush(QColor('#d7e1eb' if self.el>=0 else '#e4ecf3'))
        painter.drawPolygon(QPolygonF([g(x,y) for x,y in [(-1,-1),(1,-1),(1,1),(-1,1)]]))
        painter.setPen(QPen(QColor('#8097ab'),2))
        if abs(self.el)<.001:painter.drawLine(g(-1,0),g(1,0))
        painter.setPen(QPen(QColor(colors[0]),3))
        painter.drawLine(g(0,0),g(.53,0))
        for d in (-1,1):painter.drawLine(g(.53,0),g(.46,.035*d))
        painter.drawText(g(.53,0)+QPointF(-30,18),'正面 +X')
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawImage(QRectF(self.ox,self.oy,n*self.ratio,n*self.ratio),QImage(self.pixels.data,n,n,4*n,QImage.Format_RGBA8888))
        contact=world[world[:,2]-floor<=1e-8]
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor('#08765d'))
        for pt in contact:painter.drawEllipse(project(pt),3.5,3.5)
        painter.setPen(QColor('#08765d'))
        painter.drawText(14,46,'绿点为接地位置')
        self.rings=[]
        self.arrows=[]
        axes3=self.m.T if self.local and not self.lock else I
        if self.pick is None and self.translate:
            anchor=project(basepoint+self.pivot/self.units)
            start=np.array(anchor.toTuple())
            for i in range(3):
                direction=view[:2,i]
                if np.linalg.norm(direction)<.08:continue
                d=QPointF(*direction)
                normal=QPointF(-d.y(),d.x())
                tip=anchor+100*d
                painter.setPen(QPen(QColor(colors[i]),4))
                painter.drawLine(anchor,tip)
                for sign in [-1,1]:painter.drawLine(tip,tip-13*d+sign*6*normal)
                painter.drawText(tip+16*d,'XYZ'[i])
                self.arrows.append((i,start,direction))
            painter.setBrush(Qt.white)
            painter.setPen(QPen(QColor('#1a3453'),2))
            painter.drawEllipse(anchor,5,5)
        elif self.pick is None:
            for i in range(3):
                if self.lock and i!=2:continue
                t=np.linspace(0,2*np.pi,181)
                circle=(np.outer(np.cos(t),axes3[(i+1)%3])+np.outer(np.sin(t),axes3[(i+2)%3]))*.49
                xyz=circle@view.T
                ring_scale=min(scale,min(w,h)*.88)
                xy=origin+xyz[:,:2]*ring_scale
                self.rings.append((i,xy,t))
                col=QColor(colors[i])
                for front in (False,True):
                    col.setAlpha(220 if front else 70)
                    painter.setPen(QPen(col,2.6 if front else 1.5))
                    for j in np.flatnonzero((xyz[1:,2]>=0)==front):
                        painter.drawLine(QPointF(*xy[j]),QPointF(*xy[j+1]))
                painter.drawText(QPointF(*(origin+.535*ring_scale*(view[:2]@axes3[i]))),'XYZ'[i])
        else:
            for j,v in enumerate(self.pick):
                pt=project(self.m@v)
                painter.setBrush(QColor('#2563db'))
                painter.setPen(Qt.white)
                painter.drawEllipse(pt,10,10)
                painter.drawText(pt+QPointF(-4,5),str(j+1))
        for i in range(3):
            base=QPointF(54,h-70)
            delta=QPointF(*view[:2,i])
            painter.setPen(QPen(QColor(colors[i]),2))
            painter.drawLine(base,base+delta*31)
            painter.drawText(base+delta*44,'XYZ'[i])
        painter.setPen(QColor('#405578'))
        painter.drawText(14,24,(FACES[self.standard] if standard else '自由视角')+('   原网格' if lod==3 else '   轻量预览')+('   贴图' if self.mat else '   几何'))
        painter.end()

    def nearest(self,pos,axis=None):
        choices=[]
        for i,xy,t in self.rings:
            if axis is not None and axis!=i:continue
            dist=np.linalg.norm(xy-pos,axis=1)
            j=dist.argmin()
            choices.append((dist[j],i,t[j]))
        return min(choices,default=(999,None,None))

    def mousePressEvent(self,e):
        if e.button()!=Qt.LeftButton:return
        pos=np.array(e.position().toTuple())
        for i,start,direction in self.arrows:
            t=(pos-start)@direction/(direction@direction)
            if 0<t<110 and np.linalg.norm(pos-start-t*direction)<10:
                self.remember()
                self.sliding=(i,pos,direction,self.pivot.copy())
                return
        d,i,t=self.nearest(pos)
        self.drag=(pos,i if d<11 and self.pick is None else None,t,self.m,self.az,self.el)
        self.moved=False

    def mouseMoveEvent(self,e):
        pos=np.array(e.position().toTuple())
        if self.sliding is not None:
            i,start,direction,base=self.sliding
            self.pivot=base+I[i]*((pos-start)@direction/(direction@direction))*self.units/self.scale
            self.changed.emit()
            return
        if self.drag is None:
            self.setCursor(Qt.CrossCursor if self.pick is not None else Qt.PointingHandCursor if self.nearest(pos)[0]<11 else Qt.OpenHandCursor)
            return
        start,i,t,m,az,el=self.drag
        dx,dy=pos-start
        if not self.moved and abs(dx)+abs(dy)<3:return
        if i is None:
            if self.standard is not None:
                self.zoom=self.scale/(min(self.width(),self.height())*.82)
            self.standard=None
            self.az=az-dx*.008
            self.el=np.clip(el+dy*.008,-np.pi/2,np.pi/2)
            self.changed.emit()
        else:
            if not self.moved:self.remember()
            # Invert the projected ring ellipse in its original frame.
            frame=m.T if self.local and not self.lock else I
            cam=rotation(2,az)@rotation(1,-el)
            xy=np.array([cam[:,1],-cam[:,2]])@frame[[(i+1)%3,(i+2)%3]].T
            if abs(np.linalg.det(xy))<.05:angle=(dx-dy)*.01
            else:
                u,v=np.linalg.solve(xy,pos-[self.width()/2,self.height()/2])
                angle=math.atan2(v,u)-t
            self.turn(i,angle,m)
        self.moved=True
        self.update()

    def mouseReleaseEvent(self,e):
        if self.sliding is not None:
            self.sliding=None
            return
        if not self.drag:return
        self.drag=None
        if self.pick is not None and not self.moved:
            self.add_point(math.floor((e.position().x()-self.ox)/self.ratio),math.floor((e.position().y()-self.oy)/self.ratio))
        self.update()

    def wheelEvent(self,e):
        self.zoom=np.clip(self.zoom*1.12**(e.angleDelta().y()/120),.35,6)
        self.update()

class PoseDialog(QDialog):
    def __init__(self,parent,file,name,face=0):
        super().__init__(parent)
        self.setWindowTitle('三维调整 · '+name)
        self.resize(1180,800)
        root=box(True,10,(16,12,16,12));self.setLayout(root)
        def row(layout,gap=6):
            r=box(gap=gap)
            layout.addLayout(r)
            return r
        def btn(layout,title,fn,style='',tip=''):
            b=button(title,fn,style,tip)
            b.setAutoDefault(False)
            layout.addWidget(b)
            return b
        def heading(text,hint=''):
            if tools.count():tools.addSpacing(10)
            tools.addWidget(label(text,'section'))
            if hint:
                q=label(hint,'muted');q.setWordWrap(True);tools.addWidget(q)
        self.view=v=View(file)
        bar=row(root)
        self.presets=[btn(bar,text,lambda j=j:v.preset(j),'choice',f'快捷键 {j+1}') for j,text in enumerate(FACES)]
        self.presets.append(btn(bar,'自由视角',lambda:v.camera(.68,.36),'choice','快捷键 7'))
        for j,b in enumerate(self.presets):
            b.setCheckable(True)
            QShortcut(QKeySequence(str(j+1)),v,activated=b.click,context=Qt.WidgetShortcut)
        bar.addStretch()
        bar.addWidget(label('自由视角精度','muted'))
        lod=QComboBox()
        lod.addItems(['极简','标准','精细'])
        lod.setCurrentIndex(2)
        lod.currentIndexChanged.connect(lambda i:(setattr(v,'level',i),v.update()))
        bar.addWidget(lod)
        main=row(root,14)
        main.addWidget(v,1)
        frame=QFrame()
        frame.setObjectName('panel')
        frame.setFixedWidth(310)
        main.addWidget(frame)
        tools=box(True,6,(14,12,14,12));frame.setLayout(tools)

        heading('1  底面','模型没有放平时，在模型上点选三个着地点。')
        self.pick=btn(tools,'选取三个接地点',self.picking)
        self.lock=QCheckBox('锁定竖直方向，只允许水平旋转')
        self.lock.clicked.connect(self.locked)
        tools.addWidget(self.lock)

        heading('2  正面','拖动空白处转到实际正面，再点下面的按钮。')
        btn(tools,'将当前视角设为正面',v.front)
        line=row(tools)
        self.left=btn(line,'画面左转 90°',lambda:self.roll(1),tip='用于墙画等文字横放的模型')
        self.right=btn(line,'画面右转 90°',lambda:self.roll(-1),tip='用于墙画等文字横放的模型')

        heading('3  精确旋转')
        line=row(tools)
        self.space=QComboBox()
        self.space.addItems(['世界坐标','物体坐标'])
        self.space.currentIndexChanged.connect(lambda i:(setattr(v,'local',bool(i)),v.update()))
        line.addWidget(self.space,1)
        self.step=step=QDoubleSpinBox()
        step.setRange(.01,360)
        step.setValue(15)
        step.setSuffix('°')
        line.addWidget(step,1)
        line=row(tools)
        for d in [1,15,45,90]:btn(line,str(d)+'°',lambda d=d:step.setValue(d))
        self.buttons=[]
        line=row(tools)
        for i in range(3):
            cell=box(gap=2);line.addLayout(cell,1)
            axis=label('XYZ'[i])
            axis.setStyleSheet('color:'+colors[i]+';font-weight:bold')
            cell.addWidget(axis)
            for s in (-1,1):
                b=btn(cell,'−' if s<0 else '+',lambda i=i,s=s:v.turn(i,s*np.deg2rad(step.value())),
                      tip=f"绕 {'XYZ'[i]} 轴{'负' if s<0 else '正'}向旋转一步")
                b.setStyleSheet('padding:5px 0')
                b.setMinimumWidth(30)
                self.buttons.append(b)

        heading('4  轴心','相对底部中心的偏移，单位 cm。')
        self.movePivot=QCheckBox('在画面中拖动箭头')
        tools.addWidget(self.movePivot)
        self.movePivot.toggled.connect(self.moving)
        line=row(tools,4)
        self.fields=[]
        for i in range(3):
            field=QDoubleSpinBox()
            field.setPrefix('XYZ'[i]+' ')
            field.setRange(-1e100,1e100)
            field.setDecimals(3)
            field.setButtonSymbols(QDoubleSpinBox.NoButtons)
            field.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
            field.setKeyboardTracking(False)
            field.valueChanged.connect(lambda value,i=i:self.set_pivot(i,value))
            line.addWidget(field,1)
            self.fields.append(field)
        btn(tools,'轴心归零',self.zero_pivot)
        tools.addStretch()

        self.note=label()
        self.note.setWordWrap(True)
        root.addWidget(self.note)
        bottom=row(root,8)
        self.undo=btn(bottom,'撤销',v.undo,tip='Ctrl+Z')
        QShortcut(QKeySequence.Undo,self,activated=self.undo.click)
        btn(bottom,'恢复初始姿态',self.reset_pose)
        bottom.addWidget(label('拖空白转视角，拖彩环转模型，滚轮缩放','muted'))
        bottom.addStretch()
        btn(bottom,'取消',self.reject)
        self.apply=btn(bottom,'应用并写回',self.commit,'main')
        v.setFocusPolicy(Qt.StrongFocus)
        v.setFocus()
        v.changed.connect(self.sync)
        v.preset(face)

    def modified(self):
        v=self.view
        return not (np.allclose(v.m,I,rtol=0,atol=1e-10) and
                    np.allclose(v.pivot,v.initial,rtol=0,atol=v.units*1e-10))

    def reject(self):
        # Esc is easy to hit after a long adjustment.
        if self.isVisible() and self.modified():
            if QMessageBox.question(self,'放弃调整','朝向或轴心的调整还没有写回，要放弃吗？',QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Cancel)!=QMessageBox.Discard:return
        super().reject()

    def reset_pose(self):
        v=self.view
        v.remember()
        v.m=I.copy()
        v.pivot=v.initial.copy()
        v.lock=False
        self.sync()

    def roll(self,sign):
        v=self.view
        v.remember()
        v.lock=False
        # Rotate in the front image plane, retaining the baked +X front.
        v.m=rotation(0,sign*np.pi/2)@v.m
        v.message='正视画面已旋转。应用后保留当前角度。'
        v.preset(0)

    def moving(self,on):
        self.view.translate=on
        self.view.pick=None
        self.sync()

    def set_pivot(self,i,value):
        v=self.view
        v.remember()
        v.pivot[i]=value/v.cm
        self.movePivot.setChecked(True)
        self.sync()

    def zero_pivot(self):
        self.view.remember()
        self.view.pivot=np.zeros(3)
        self.sync()

    def picking(self):
        v=self.view
        self.movePivot.setChecked(False)
        v.pick=[] if v.pick is None else None
        v.message=''
        self.sync()

    def locked(self,checked):
        v=self.view
        v.remember()
        if checked:v.lock_vertical()
        else:v.lock=False
        self.sync()

    def sync(self):
        v=self.view
        for i,b in enumerate(self.presets):b.setChecked(i==(v.standard if v.standard is not None else 6))
        for i,field in enumerate(self.fields):
            field.blockSignals(True)
            field.setValue(v.pivot[i]*v.cm)
            field.blockSignals(False)
        self.lock.setChecked(v.lock)
        self.space.setEnabled(not v.lock)
        if v.lock:self.space.setCurrentIndex(0)
        for i,b in enumerate(self.buttons):b.setEnabled(not v.lock or i>=4)
        self.undo.setEnabled(bool(v.history))
        self.pick.setText('选取三个接地点' if v.pick is None else f'取消选点   {len(v.pick)} / 3')
        self.apply.setEnabled(v.pick is None)
        self.note.setText(v.message or ('点选三个不共线的实际接地点。' if v.pick is not None else '调整轴心不改变支撑面。Z 偏移通过 FBX 节点平移补偿。' if v.translate else '仅转动了视角。如需改变正面，请点击“将当前视角设为正面”。' if v.standard is None and np.allclose(v.m,I) else '旋转模型请拖彩环。转动视角后可将其设为正面。'))
        v.update()

    def commit(self):
        v=self.view
        if not self.modified():
            if abs(math.cos(v.el))>.05 and abs(math.remainder(v.az,2*math.pi))>1e-8:
                if QMessageBox.question(self,'只改变了观察方向','模型还未旋转。要将当前观察方向设为正面并写回吗？',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
                v.front()
            else:
                QMessageBox.information(self,'未写入','模型姿态和轴心没有变化。文字横放的墙画请用“画面左转 90°”或“画面右转 90°”。')
                return
        self.matrix=v.m.tolist()
        self.pivot=v.pivot.tolist()
        self.accept()
