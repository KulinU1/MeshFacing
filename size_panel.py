"""Orthographic size comparison using the cropped views of the saved mesh."""
from PySide6.QtCore import Qt,QRectF,QPointF,Signal
from PySide6.QtGui import QPainter,QColor,QPen,QPixmap,QPainterPath,QLinearGradient,QFont
from PySide6.QtWidgets import QWidget,QComboBox,QDoubleSpinBox,QSizePolicy
from theme import box,button,label
from size_model import rules,match,recommend,tag_for
import math

def mannequin(p,x,y,s):
    # Anatomical landmarks in cm, measured from the crown to the sole.
    p.save()
    p.translate(x,y-180*s)
    p.scale(s,s)
    p.setPen(Qt.NoPen)
    def shape(points,colors):
        path=QPainterPath()
        path.moveTo(*points[0])
        for v in points[1:]:
            if len(v)==2:path.lineTo(*v)
            else:path.cubicTo(*v)
        path.closeSubpath()
        b=path.boundingRect()
        grad=QLinearGradient(b.topLeft(),b.topRight())
        for i,c in enumerate(colors):grad.setColorAt(i/(len(colors)-1),QColor(c))
        p.fillPath(path,grad)
    skin=['#6285ac','#aac5df','#829fbe']
    fabric=['#244972','#426d9a','#294c75']
    shirt=['#3367aa','#528dd0','#3769ab']
    shape([(-5,16),(-6,27),(6,27),(5,16)],skin)
    shape([(0,0),(-9,0,-9,5,-8,12),(-10,10,-9,16,-7,16),(-6,20,-2,23,0,23),
           (2,23,6,20,7,16),(9,16,10,10,8,12),(9,5,9,0,0,0)],skin)
    shape([(-16,81),(-17,87,-17,94,-15,98),(15,98),(17,94,17,87,16,81)],fabric)
    for sign in (1,-1):
        p.save();p.scale(sign,1)
        shape([(16,40),(25,41),(26,47,26,53,27,58),(30,64,29,73,30,80),
               (32,84,33,91,31,95),(29,98),(28,90),(27,93),(26,92),(26,83),(23,73,20,66,20,60),(16,49)],skin)
        shape([(14,28),(24,29,25,35,27,46),(17,49),(13,39)],shirt)
        shape([(0,91),(16,87),(18,99,15,112,15,123),(15,129,16,131,16,135),
               (19,144,15,157,15,171),(9,172),(8,155,5,150,6,136),
               (6,132,5,128,5,125),(3,117,1,106,0,98)],fabric)
        shape([(9,169),(15,169),(15,175,21,174,21,179),(20,180),(8,180),(8,175)],['#192f4d','#355579','#203958'])
        p.restore()
    shape([(-6,25),(-19,29),(-20,45,-18,54,-15,64),(-14,70,-17,77,-17,86),
           (0,88),(17,86),(14,71,15,65,16,58),(19,50,20,39,19,29),(6,25),(4,30,-4,30,-6,25)],shirt)
    p.restore()

def fmt(x):
    return f'{x:.2f}'.rstrip('0').rstrip('.') if x>=.01 else f'{x:.4g}'

class Comparison(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(260,198)
        self.dims=None
        self.message='选择已完成朝向校正的资产'
        self.side=0
        self.factor=1
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
        w,h=self.width(),self.height()
        p.setPen(Qt.NoPen);p.setBrush(QColor('#f4f6f8'));p.drawRoundedRect(self.rect(),10,10)
        def text(x,y,width,v,color='#48617e',bold=False):
            font=QFont('Microsoft YaHei UI');font.setPixelSize(12);font.setBold(bold);p.setFont(font)
            p.setPen(QColor(color));p.drawText(QRectF(x-width/2,y,width,20),Qt.AlignCenter,v)
        if not self.dims:
            text(w/2,h/2-10,w,self.message);p.end();return
        width=self.dims[0 if self.side else 1]*self.factor
        height=self.dims[2]*self.factor
        floor=h-37
        gap=min(90,w*.15)
        unit=min((floor-34)/max(180,height),(w-72-gap)/(68+width))
        left=(w+32-gap-(68+width)*unit)/2
        human=left+34*unit
        obj=left+68*unit+gap+width*unit/2
        # Keep identification labels apart even at very different scales.
        if obj-human<124:human-= (124-obj+human)/2;obj=human+124
        p.setPen(QPen(QColor('#c1cedd'),1));p.drawLine(15,floor,w-15,floor)
        for v in [90,180]:
            yy=floor-unit*v
            if floor-yy<23:continue
            p.setPen(QPen(QColor('#c4d4e5'),1,Qt.DashLine))
            p.drawLine(QPointF(46,yy),QPointF(w-15,yy))
            text(25,yy-10,46,str(v),'#768da7')
        p.setPen(Qt.NoPen);p.setBrush(QColor('#d8e1eb'))
        p.drawEllipse(QPointF(human,floor),26*unit,2.8*unit)
        p.drawEllipse(QPointF(obj,floor),width*unit*.48,min(5,width*unit*.04))
        mannequin(p,human,floor,unit)
        pix=self.images[self.side]
        rect=QRectF(obj-width*unit/2,floor-height*unit,width*unit,height*unit)
        p.drawPixmap(rect,pix,QRectF(pix.rect()))
        top=rect.top()
        p.setPen(QPen(QColor('#098576'),1.3))
        p.drawLine(QPointF(obj-10,top-3),QPointF(obj+10,top-3))
        text(min(max(obj,57),w-57),top-26,114,'高 '+fmt(height)+' cm','#087467',True)
        text(human,floor+6,118,'人体  180 cm','#3266aa',True)
        text(obj,floor+6,115,'侧视' if self.side else '正视','#193951',True)
        p.end()

class Number(QDoubleSpinBox):
    """Full precision for editing, without a tail of zeros."""
    def textFromValue(self,v):
        return f'{v:.8f}'.rstrip('0').rstrip('.') if v>=1e-6 else f'{v:.8g}'

class SizePanel(QWidget):
    requested=Signal(float)
    def __init__(self):
        super().__init__()
        self.key=None
        self.canvas=Comparison()
        outer=box(gap=18);self.setLayout(outer)
        outer.addWidget(self.canvas,1)
        self.controls=QWidget();self.controls.setFixedWidth(290);outer.addWidget(self.controls)
        b=box(True,7);self.controls.setLayout(b)
        def line(style=''):
            q=label('',style);q.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
            b.addWidget(q);return q
        def heading(text):
            b.addSpacing(8);b.addWidget(label(text,'section'))
        def row():
            q=box(gap=6);b.addLayout(q);return q
        def btn(line,name,fn,style='',tip=''):
            q=button(name,fn,style,tip);line.addWidget(q);return q
        b.addWidget(label('深 X × 宽 Y × 高 Z','muted'))
        self.orig=line()
        self.target=line()
        self.target.setStyleSheet('color:#12805c;font-weight:700;font-size:14px')
        heading('参考类别')
        self.groups=QComboBox();self.groups.addItem('手动调整')
        self.groups.addItems([r['name'] for r in rules()]);b.addWidget(self.groups)
        self.tag=line('muted');self.reason=line('muted')
        self.suggest=button('使用建议尺寸',lambda:self.set_factor(self.suggestion));b.addWidget(self.suggest)
        heading('手动调整')
        q=row()
        self.axis=QComboBox();self.axis.addItems(['倍率','高 Z','宽 Y','深 X']);q.addWidget(self.axis)
        self.value=Number();self.value.setDecimals(8);self.value.setRange(1e-8,1e100)
        self.value.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.value.setKeyboardTracking(False);self.value.setSingleStep(.01)
        q.addWidget(self.value,1)
        q=row()
        for text,k in (('×0.01',.01),('×0.1',.1),('×10',10)):btn(q,text,lambda k=k:self.set_factor(k))
        btn(q,'还原',lambda:self.set_factor(1),tip='回到当前尺寸')
        b.addStretch()
        q=row();q.addWidget(label('观察方向','muted'))
        self.view=QComboBox();self.view.addItems(['正视','侧视']);q.addWidget(self.view,1)
        self.note=line('muted')
        self.note.setWordWrap(True)
        self.apply=button('应用尺寸并写回',lambda:self.requested.emit(self.canvas.factor),'main')
        b.addWidget(self.apply)
        self.view.currentIndexChanged.connect(self.change_view)
        self.axis.currentIndexChanged.connect(self.update_editor)
        self.value.valueChanged.connect(self.edit)
        self.groups.currentIndexChanged.connect(self.update_rule)
        self.controls.setEnabled(False)
    def change_view(self,i):
        self.canvas.side=i;self.canvas.update()
    def bind(self,a,enabled,msg):
        key=(a.get('path'),a.get('member'),a.get('digest'),a.get('prefix'),tuple(a.get('dims',[])))
        self.canvas.message=msg
        if key!=self.key:
            self.key=key
            self.canvas.dims=None
            if a.get('dims') and a.get('prefix'):
                images=[QPixmap(a['prefix']+f'_{i}.png') for i in (0,2)]
                if all(not p.isNull() for p in images):
                    self.canvas.images=images;self.canvas.dims=a['dims']
                    self.canvas.factor=1.
                    tag=tag_for(a);r=match(tag)
                    self.tag.setText('标签  '+(tag or '未找到唯一标签')+('  /  '+r['source'] if r else ''))
                    self.tag.setToolTip(self.tag.text())
                    self.groups.setCurrentIndex(1+rules().index(r) if r else 0)
                    self.update_rule()
        valid=bool(self.canvas.dims)
        self.controls.setVisible(valid)
        self.controls.setEnabled(valid and enabled)
        self.canvas.update()
    def update_rule(self):
        if not self.canvas.dims:return
        i=self.groups.currentIndex()
        r=rules()[i-1] if i else None
        self.suggestion,state=recommend(self.canvas.dims,r)
        self.reason.setText((f"{r['axis']} {r['low']}–{r['high']} cm   " if r else '')+state)
        self.reason.setToolTip(self.reason.text()+'。上下限容差 30%，仅超出容差时建议调整。')
        self.suggest.setEnabled(self.suggestion!=1)
        self.suggest.setText(f'使用建议尺寸 ×{self.suggestion:.6g}' if self.suggestion!=1 else '无需调整' if r else '没有可用建议')
        self.suggest.setToolTip(f'建议倍率 ×{self.suggestion:.8g}')
        self.set_factor(1)
    def basis(self):
        i=self.axis.currentIndex()
        return self.canvas.dims[3-i] if i else 1.
    def update_editor(self):
        if not self.canvas.dims:return
        self.value.blockSignals(True)
        self.value.setSuffix(' cm' if self.axis.currentIndex() else ' ×')
        self.value.setSingleStep(1 if self.axis.currentIndex() else .01)
        self.value.setValue(self.canvas.factor*self.basis())
        self.value.setEnabled(self.basis()>0)
        self.value.blockSignals(False)
    def edit(self,v):
        if self.canvas.dims and self.basis()>0:self.set_factor(v/self.basis())
    def set_factor(self,f):
        if not self.canvas.dims or not math.isfinite(f) or f<=0:return
        self.canvas.factor=f
        def line(k):return ' × '.join(fmt(v*k) for v in self.canvas.dims)+' cm'
        self.orig.setText('当前  '+line(1));self.target.setText('调整后  '+line(f))
        for q in [self.orig,self.target]:q.setToolTip(q.text())
        self.note.setText('尺寸未改变' if math.isclose(f,1.,rel_tol=1e-10) else f'等比缩放 ×{f:.6g}，轴心一起缩放')
        self.note.setToolTip(self.note.text())
        d=self.canvas.dims
        group=self.groups.currentText()
        caution=(group in ('桌子','座椅') and max(d[:2])>4*d[2]) or (group=='运动球' and max(d)>1.3*min(d))
        if caution:
            self.note.setText('比例异常，请检查朝向或分类  ×'+f'{f:.5g}')
        self.note.setStyleSheet('color:#a85b00;font-weight:600' if caution else '')
        self.apply.setEnabled(not math.isclose(f,1.,rel_tol=1e-10))
        self.update_editor()
        self.canvas.update()
