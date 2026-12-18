"""Combat HUD cues, normalized to 720p. No game input is sent here."""
import json
import cv2
import numpy as np
from pathlib import Path
ROOT=Path(__file__).resolve().parent
ANCHORS=dict(np.load(ROOT/'combat_hud.npz'))
TUTORIAL=np.load(ROOT/'tutorial_hud.npz')['title']
with np.load(ROOT/'simple_hud.npz',allow_pickle=False) as _data:
    SIMPLE_HUD=_data['mode_hud']
    SIMPLE_TRAINING=_data['lesson']
KEYCODES={'E':69,'Q':81,'One':49,'Two':50,'Three':51,'Four':52,'MB':4}
def hud_scores(img):
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY) if img.ndim==3 else img
    rois=(g[330:477,1110:],g[330:477,1110:],g[568:630,1110:],g[624:695,1040:1185],
          g[642:700,490:600],g[147:247,:82])
    return np.array([cv2.matchTemplate(r,ANCHORS[k],cv2.TM_CCOEFF_NORMED).max()
                     for k,r in zip(('guard','dash','e','q','hp','task'),rois)],dtype='f')

def defense_keys(img):
    """Verify both the action label and its binding on the combat HUD."""
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY) if img.ndim==3 else img
    roi=g[330:477,1110:]
    keys={}
    for name,move,key in (('guard','guard','鼠标右键'),('dash','dodge','Shift')):
        t=ANCHORS[name]
        _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(roi,t,cv2.TM_CCOEFF_NORMED))
        if score<.58:continue
        h,w=t.shape
        patch=roi[y:y+h,x:x+w]
        if (cv2.matchTemplate(patch[:,:28],t[:,:28],cv2.TM_CCOEFF_NORMED)[0,0]>.58 and
                cv2.matchTemplate(patch[:,30:],t[:,30:],cv2.TM_CCOEFF_NORMED)[0,0]>.65):
            keys[move]=key
    return keys

def defense_prompt(img):
    """The transient key and caption are stacked below the player at 720p.
    The legend on the right is always present and cannot trigger an action.
    """
    center=img[449:508,604:676]
    g=cv2.cvtColor(center,cv2.COLOR_BGR2GRAY) if center.ndim==3 else center
    matches=[]
    for move in ('guard','dodge'):
        # Match the growing keycap and its caption at the same animation scale.
        for icon,text in zip(ANCHORS['key_'+move],ANCHORS['text_'+move]):
            h,w=icon.shape
            _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(g[:34],icon,cv2.TM_CCOEFF_NORMED))
            if score<.72 or g[y:y+h,x:x+w].std()<18:continue
            cx=x+w//2
            if abs(cx-36)>12:continue
            label=g[y+20:y+37,cx-13:cx+13]
            if cv2.matchTemplate(label,text,cv2.TM_CCOEFF_NORMED).max()>=.53:
                matches.append((move,(604+cx,449+y+h//2)))
                break
    return matches[0] if len(matches)==1 else ('',())


def active(img):
    gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY) if img.ndim==3 else img
    guard,dash,e,q,hp,task=hud_scores(gray)
    # The simplified HUD dims skills while the preset combo is playing.
    if hp>.70 and max(guard,dash)>.49:
        label=cv2.matchTemplate(gray[310:388,1110:1260],SIMPLE_HUD,cv2.TM_CCOEFF_NORMED).max()
        if label>.70 and (min(guard,dash)>.46 or
                cv2.matchTemplate(gray[140:215,:235],SIMPLE_TRAINING,cv2.TM_CCOEFF_NORMED).max()>.68):
            return True
    if not ((guard>.60 and dash>.55) or (guard>.46 and dash>.72 and task>.64)):
        return False
    if sum([e>.58,q>.56,hp>.70,task>.62])>=2:return True
    # The dodge lesson hides both skills. Its title and health bar remain visible.
    return bool(hp>.65 and cv2.matchTemplate(gray[130:250,:280],TUTORIAL,cv2.TM_CCOEFF_NORMED).max()>.67)



def star(img):
    """Detect a light cross and measure its core and warm halo in the 720p HUD."""
    roi=img[36:612,128:1152]
    b,g,r=cv2.split(roi)
    bright=((r>235)&(g>217)&(b>95)).astype(np.float32)
    # Require intersecting rays, not just warm pixels.
    line_x=cv2.boxFilter(bright,-1,(309,1),borderType=cv2.BORDER_CONSTANT)
    line_y=cv2.boxFilter(bright,-1,(1,277),borderType=cv2.BORDER_CONSTANT)
    score=cv2.dilate(line_x,np.ones((7,1),np.uint8))*cv2.dilate(line_y,np.ones((1,7),np.uint8))
    _,strength,_,(x,y)=cv2.minMaxLoc(score)
    if strength<.023:return np.zeros(8,dtype='f'),()
    xx,yy=np.ogrid[-128:129,-128:129]
    radius=xx*xx+yy*yy
    mask=radius<128**2
    crop=roi[max(0,y-128):y+129,max(0,x-128):x+129]
    m=mask[max(0,128-y):max(0,128-y)+crop.shape[0],max(0,128-x):max(0,128-x)+crop.shape[1]]
    bh,gh,rh=[c.astype('i') for c in cv2.split(crop)]
    warm=(rh>224)&(gh>178)&(rh-bh>36)&(rh-gh<54)
    white=(bh>218)&(gh>245)&(rh>245)
    orange=(rh>220)&(rh-gh>62)
    gold=(rh>235)&(gh>211)&(rh-bh>32)&(rh-gh<42)
    def frac(a):return np.count_nonzero(a&m)/m.sum()
    rows=line_x[max(0,y-4):y+5,x].max()
    cols=line_y[y,max(0,x-4):x+5].max()
    features=np.array([strength,rows,cols,frac(warm),frac(white),frac(orange),frac(gold),frac(gold)/(frac(orange)+.03)],'f')
    return features,(x+128,y+36)


def red_features(img):
    # Bright red-pink halo around the white cross. Ignore warm orange sparks.
    roi=img[36:612,128:1152]
    b,g,r=cv2.split(roi)
    mask=cv2.inRange(roi,(56,0,211),(226,185,255))
    mask &= (cv2.subtract(r,g)>64).astype('uint8')
    if cv2.countNonZero(mask)<500:return np.zeros(8,'f'),()
    horiz=cv2.boxFilter(mask,cv2.CV_32F,(321,1),borderType=cv2.BORDER_CONSTANT)
    vert=cv2.boxFilter(mask,cv2.CV_32F,(1,291),borderType=cv2.BORDER_CONSTANT)
    score=cv2.dilate(horiz,np.ones((15,1),np.uint8))*cv2.dilate(vert,np.ones((1,15),np.uint8))
    _,s,_,(x,y)=cv2.minMaxLoc(score)
    if s<.02:return np.zeros(8,'f'),()
    l=mask[max(0,y-16):y+17,max(0,x-170):max(0,x-35)]
    rt=mask[max(0,y-16):y+17,x+35:x+171]
    top=mask[max(0,y-155):max(0,y-35),max(0,x-16):x+17]
    bot=mask[y+35:y+156,max(0,x-16):x+17]
    arms=[(a.max(axis=k)>0).sum()/n if a.size else 0 for a,k,n in [(l,0,135),(rt,0,136),(top,1,120),(bot,1,121)]]
    core=roi[max(0,y-54):y+55,max(0,x-54):x+55]
    glint=cv2.inRange(core,(155,144,241),(255,255,255))
    fs=[s,max(horiz[max(0,y-7):y+8,x]),max(vert[y,max(0,x-7):x+8]),min(arms),np.mean(arms),cv2.countNonZero(glint)/10000,sorted(arms)[1],max(arms)]
    return np.array(fs,'f'),(x+128,y+36)

def predict(f,model):
    x=np.array(f,dtype=float)
    x[7]=min(x[7],10.)
    w=np.array(model['weights'])
    z=(x-model['mean'])/model['std']
    return float(1/(1+np.exp(-np.clip(z@w[:-1]+w[-1],-35,35))))

class Guard:
    def __init__(self):
        self.model=json.loads((ROOT/'combat_model.json').read_text())
        self.red_model=json.loads((ROOT/'red_model.json').read_text())
        self.reset()

    def reset(self):
        self.ready=0
        self.previous=None
        self.pending=None
        self.latched=''
        self.last_seen=0
        self.prompt=''
        self.prompt_seen=0

    def is_red(self,f):
        return bool(f[3]>.21 and f[4]>.52 and predict(f,self.red_model)>=.53)

    def is_gold(self,f):
        # Purple counterattacks can have an almost identical white core. Require a
        # real gold halo and a tall ray to exclude them and the player's reticle.
        return bool(f[1]>.54 and f[2]>.55 and f[3]>.025 and f[6]>.009 and predict(f,self.model)>=.60)

    def cue(self,img):
        f,xy=red_features(img)
        if xy and self.is_red(f):
            return 'dodge',xy
        f,xy=star(img)
        if xy and self.is_gold(f):
            return 'guard',xy
        return '',()

    def observe(self,img,now,delay_ms=200,*,prompts_only=False):
        """Return status, point and a one-shot action. Never sleep on a pending dodge."""
        if not active(img):
            # A single obscured HUD frame must not re-arm a held prompt.
            self.pending=None
            self.previous=None
            self.latched=''
            return None
        move,xy=defense_prompt(img)
        if move:
            fire=move!=self.prompt or now-self.prompt_seen>.30
            self.prompt=move
            self.prompt_seen=now
            self.pending=None
            self.ready=now+.45
            title='按键提示 · 右键化解' if move=='guard' else '按键提示 · Shift 闪避'
            return title,tuple(i*2 for i in xy),move if fire else ''
        if prompts_only:
            self.pending=None
            return '战斗中',(),''
        # Standalone assists can still run in classic mode without a QTE.
        if self.previous is not None and now-self.previous>.24:
            self.pending=None
        self.previous=now
        if self.pending:
            due,point=self.pending
            if now<due:return '红光 · 等待闪避',point,''
            self.pending=None
            if now-due<=.14 and 'dodge' in defense_keys(img):
                return '红光 · 闪避',point,'dodge'
            return '战斗中',(),''
        kind,xy=self.cue(img)
        if not kind:
            if now-self.last_seen>.18:self.latched=''
            return '战斗中',(),''
        point=tuple(i*2 for i in xy)
        fire=kind!=self.latched and now>=self.ready
        self.latched=kind
        self.last_seen=now
        if fire and kind not in defense_keys(img):
            self.latched=''
            return '战斗中',(),''
        if fire:
            self.ready=now+.88
            if kind=='dodge' and delay_ms>0:
                self.pending=(now+min(delay_ms,600)/1000,point)
                return '红光 · 等待闪避',point,''
        title='红光 · 闪避' if kind=='dodge' else '黄光 · 化解'
        return title,point,kind if fire else ''
