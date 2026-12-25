"""Local centimetre ranges. No model or tag mutations."""
import json,math,re,zipfile
from pathlib import Path
from functools import lru_cache

@lru_cache(maxsize=1)
def rules():
    return json.loads(Path(__file__).with_name('size_rules.json').read_text(encoding='utf8'))

def normalize(s):
    return ' '.join(re.split(r'[\s_-]+',s.strip().casefold()))

def match(tag):
    for rule in rules():
        if any(normalize(t)==normalize(tag) for t in rule['tags']):
            return rule
    return None

def tag_for(a):
    path=Path(a['path'])
    member=a.get('member','')
    model=Path(member or path.name)
    stem=model.stem.casefold()
    stems={stem,re.sub(r'_\d+%$','',stem.removeprefix('sm_'))}
    if a.get('label'):stems.add(a['label'].casefold())
    def read(data):
        tag=json.loads(data.decode('utf-8-sig')).get('mainTag','')
        return tag.strip() if isinstance(tag,str) else ''
    try:
        if member:
            with zipfile.ZipFile(path) as z:
                files=[n for n in z.namelist() if n.lower().endswith('.fbx')]
                candidates=[n for n in z.namelist() if Path(n).parent==model.parent and n.lower().endswith('_tag.json')]
                same=[n for n in candidates if Path(n).stem.casefold()[:-4] in stems]
                if len(same)==1:return read(z.read(same[0]))
                if len(files)==1 and len(candidates)==1:return read(z.read(candidates[0]))
                if len(files)==1:stems.add(path.stem.casefold())
        if a.get('tagroot'):
            for parent in dict.fromkeys([path.parent,Path(a['tagroot'])]):
                found=[f for f in parent.glob('*_tag.json') if f.stem.casefold()[:-4] in stems]
                if len(found)==1:return read(found[0].read_bytes())
        candidates=list(path.parent.glob('*_tag.json'))
        same=[f for f in candidates if f.stem.casefold()[:-4] in stems]
        if len(same)==1:return read(same[0].read_bytes())
        if len(candidates)==1 and (not member or len(files)==1):
            sources=[f for f in path.parent.iterdir() if f.suffix.lower() in ('.fbx','.zip')]
            if len(sources)==1:return read(candidates[0].read_bytes())
    except (OSError,ValueError,AttributeError,zipfile.BadZipFile,RuntimeError,KeyError):
        pass
    return ''

def recommend(dims,rule):
    if not rule:return 1.,'未匹配规则'
    v=dims[2] if rule['axis']=='高度' else max(dims)
    lo,hi,ref=rule['low'],rule['high'],rule['ref']
    if v<=0 or not math.isfinite(v):return 1.,'尺寸无效'
    if lo<=v<=hi:return 1.,'范围内'
    if .7*lo<=v<=1.3*hi:return 1.,'容差内'
    fits=[10.**k for k in range(-3,4) if lo<=v*10.**k<=hi]
    state='偏大' if v>hi else '偏小'
    if not fits:return ref/v,state+'，按参考值'
    return min(fits,key=lambda k:abs(math.log(v*k/ref))),state+('，多倍率可选' if len(fits)>1 else '')
