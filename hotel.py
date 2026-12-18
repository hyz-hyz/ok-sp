"""希尔伯特旅馆. Passive vision and decisions only; inputs go through the worker."""
import re
from pathlib import Path
import cv2
import numpy as np
from vision import Seen
from hotel_route import Route

with np.load(Path(__file__).with_name('hotel_hud.npz'),allow_pickle=False) as data:
    T={k:data[k] for k in data}

MENU={'result':'退房离店','cards':'催化剂选择','gift':'礼宾卡选择','shop':'商店','buy':'补给商店',
      'doors':'选择下一个房间','lobby':'等待房间交互','start':'开启战斗','approach':'靠近沙漏'}
PREFIX='希尔伯特旅馆 · '
# Both start the same run: 登记入住 from the top, 续订客房 mid-way. They share
# the same row as 终止并结算, so only an exact word match may be clicked.
ENTRY=('登记入住','续订客房')
ENTRY_THRESHOLD=.90


def score(g,key):
    x,y=T['xy_'+key]
    t=T[key]
    h,w=t.shape
    roi=g[y-4:y+h+4,x-4:x+w+4]
    _,q,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(roi,t,cv2.TM_CCOEFF_NORMED))
    if q>.5 and roi[v:v+h,u:u+w].std()<.55*t.std():
        return 0.
    return q


def room(g):
    if score(g,'result')>.78 and score(g,'trophies')>.76:return 'result'
    for k in ('cards','gift','shop'):
        if score(g,k)>.78:
            return k
    progress,level=score(g,'progress'),score(g,'level')
    if progress<.70 or level<.68:return ''
    if score(g,'exit')<.75:
        # A light fixture can wash out the exit icon as the camera crosses the door.
        if min(progress,level,score(g,'doors'))>.82:return 'doors'
        return ''
    if score(g,'buy')>.77:return 'buy'
    if score(g,'doors')>.74:return 'doors'
    if score(g,'start_goal')>.74:
        prompt,key=score(g,'start'),score(g,'key')
        if prompt>.79 and key>.74:return 'start'
        if prompt<.52 and key<.55:return 'approach'
    return 'lobby'


def timed_battle(g):
    # The ordinary quests also have a red sword and an enemy counter.
    if score(g,'clock')<.68 or score(g,'enemy')<.54 or score(g,'exit')<.72:
        return ''
    if score(g,'objective')>.69:
        # The separate promotion fight says 击败所有敌人 0/1.
        return '' if score(g,'boss_title')>.65 else 'normal'
    if score(g,'boss')>.70 and score(g,'boss_title')>.82:return 'boss'
    return ''


def boss_health(g):
    # Width of the bright part of the bar, excluding trailing red damage.
    bar=g[50:55,447:834]
    width=int(np.count_nonzero((bar>166).sum(axis=0)>=3))
    if width<3:return None
    return max(1,round(width*100/387))


def read_count(v,img):
    words=v.words(img,140,162,211,196,.80,4)
    raw=words[0][0] if len(words)==1 else ''
    if not re.fullmatch(r'[0-9]{1,2}/[0-9]{1,2}',raw):
        line=''.join(w[0] for w in v.words(img,42,156,240,204,.80,2.5)).replace(' ','')
        match=re.fullmatch(r'击败所有敌人[：:]?([0-9]{1,2}/[0-9]{1,2})',line)
        if not match:return None
        raw=match[1]
    a,b=map(int,raw.split('/'))
    if 0<=a<=b and b>0:return a,b


# Search at half resolution only when the hotel HUD asks us to start a fight.
# A white bar or a red door marker alone must never trigger navigation.
def glass_bank():
    bank=[]
    for key in ('blue_glass','red_glass'):
        sample=T[key]
        for h in (16,19,22,26,30,35,41,48,56,66,77,90):
            w=round(h*sample.shape[1]/sample.shape[0])
            bank.append(cv2.resize(sample,(w,h),interpolation=cv2.INTER_AREA))
    return bank


GLASSES=glass_bank()


def find_glass(img,g):
    view=cv2.resize(g[96:604,96:1184],(544,254),interpolation=cv2.INTER_AREA)
    b,green,r=cv2.split(cv2.resize(img[96:604,96:1184],(544,254),interpolation=cv2.INTER_AREA))
    glow=((b>170)&(green>120)&(cv2.subtract(b,r)>14) |
          (r>172)&(green>85)&(cv2.subtract(r,b)>24))
    integral=cv2.integral(glow.astype(np.uint8))
    best=None
    for needle in GLASSES:
        h,w=needle.shape
        # Reject windows with no luminous top or base before picking the best
        # silhouette. A higher-scoring unrelated texture must not mask the prop.
        stripe=integral[:,w:]-integral[:,:-w]
        half=h//2
        halves=stripe[half:]-stripe[:-half]
        top=halves[:len(view)-h+1]
        bottom=halves[h-half:]
        possible=np.minimum(top,bottom)>.035*h*w
        if not np.any(possible):continue
        scores=cv2.matchTemplate(view,needle,cv2.TM_CCOEFF_NORMED)
        _,quality,_,(u,v)=cv2.minMaxLoc(scores,mask=possible.astype(np.uint8))
        if quality<.63 or (best and quality<=best[0]):continue
        best=quality,96+2*u+w,96+2*v+h,2*h
    return best[1:] if best else None


class Approach:
    """One short foreground gesture per fresh pair of hourglass observations."""
    def __init__(self):
        self.last=None
        self.after=None
        self.steps=0
        self.stalled=0
        self.until=0.

    def observe(self,img,g,now):
        if now<self.until:
            return Seen(PREFIX+'等待沙漏位置更新')
        target=find_glass(img,g)
        prev=self.last
        self.last=target
        if target is None:
            return Seen(PREFIX+'等待沙漏进入画面')
        x,y,h=target
        point=(2*x,2*y)
        if not prev or abs(x-prev[0])>36 or abs(y-prev[1])>36 or abs(h-prev[2])>max(12,h*.28):
            return Seen(PREFIX+'确认沙漏位置',point=point)
        error=abs(x-640)
        if self.after:
            old,turn=self.after
            progressed=error<abs(old[0]-640)-9 if turn else h>old[2]+2 or y>old[1]+5
            self.stalled=0 if progressed else self.stalled+1
            self.after=None
        if self.steps>=16 or self.stalled>=3:
            return Seen(PREFIX+'靠近沙漏未取得进展，请手动靠近',point=point)
        if error>max(60,h*.75):
            move='turn_left' if x<640 else 'turn_right'
            return Seen(PREFIX+'对准沙漏',move,point)
        if h>=124:
            return Seen(PREFIX+'已靠近沙漏，等待 F 开启战斗',point=point)
        return Seen(PREFIX+'跑向沙漏','walk' if h<76 else 'near',point)

    def record(self,action,now):
        self.steps+=1
        self.after=self.last,action.startswith('turn_')
        self.last=None
        self.until=now+.10


def entry(v,img):
    """Locate the start button. Returns (word, (x, y)) or None.

    The page is recognised by its button alone: a configured level, difficulty
    and team all end up as 登记入住, and a half-finished run offers 续订客房.
    Anything else means the player still has something to configure.
    """
    if v is None or img is None:return None
    words=v.words(img,0,0,img.shape[1],img.shape[0],ENTRY_THRESHOLD)
    hits=[(t,x,y) for t,x,y in words if t in ENTRY]
    if len(hits)!=1:return None
    return hits[0][0],hits[0][1:]


class Entry:
    """Wait for the start button, click it once, then hand over to room().

    The click is latched for the rest of the session. Repeated frames, capture
    gaps and Hotel.interrupt() must never press it a second time, because the
    room HUD can stay unrecognised after a successful click and a second press
    would restart the run. A future loop that plays several runs must clear the
    latch from the checkout (result) stage; this module deliberately has no way
    to reset it.
    """
    SETTLE=1.5
    PROBE=3.

    def __init__(self):
        self.at=self.probed=-100.
        self.clicked=False
        self.word=self.label=''
        self.target=None

    def interrupt(self):
        # Timers only. The latch survives, see the class docstring. probed is
        # left alone because Hotel.interrupt() fires on every frame gap wider
        # than 0.52 s, and a full-frame OCR itself takes longer than that.
        self.at=-100.

    def observe(self,img,v,now):
        if self.clicked:return Seen(PREFIX+self.word+' · 已点击进入')
        if now-self.at<self.SETTLE:return Seen(PREFIX+self.word+' · 等待进入房间')
        # A full-frame OCR costs 1-3 seconds, and the worker drops any action
        # from a frame older than 0.4 s. Report the located button on the frame
        # after the scan, so the click carries a fresh timestamp.
        if self.target is not None:
            word,point=self.target
            self.target=None
            return Seen(PREFIX+word,'click',(point[0]*2,point[1]*2))
        if now-self.probed<self.PROBE:
            return Seen(PREFIX+self.label or '请先把层级、难度和编队配置到「登记入住」按钮出现')
        self.probed=now
        found=entry(v,img)
        if not found:
            self.label='请先把层级、难度和编队配置到「登记入住」按钮出现'
            return Seen(PREFIX+self.label)
        self.word=self.label=found[0]
        self.target=found
        return Seen(PREFIX+found[0]+' · 已识别')

    def record(self,now):
        self.clicked=True
        self.at=now


class Hotel:
    def __init__(self):
        self.verified_until=-100.
        self.started=False
        self.path=Approach()
        self.until=0.
        self.count=None
        self.boss_low=None
        self.kind=''
        self.changed=0.
        self.last_valid=-100.
        self.route=Route()
        self.entry=Entry()
        self.interrupt()

    def interrupt(self):
        self.route.interrupt()
        self.entry.interrupt()
        self.hits=self.start_hits=self.result_hits=0
        self.path.last=None
        self.last_frame=self.read_at=-100.
        self.current=None

    def observe(self,img,battle,v,cfg,now):
        if img is None:
            self.interrupt()
            return Seen(PREFIX+'需要至少 1280 × 720 的游戏窗口')
        if now-self.last_frame>.52:
            self.interrupt()
        self.last_frame=now
        g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
        if battle:self.result_hits=0
        if not battle:
            stage=room(g)
            self.result_hits=self.result_hits+1 if stage=='result' else 0
            self.hits=0
            self.current=None
            self.start_hits=self.start_hits+1 if stage=='start' else 0
            if stage!='approach':self.path.last=None
            if stage in ('doors','buy','result'):
                self.started=False
                self.path=Approach()
            if stage=='result':
                self.verified_until=-100.
            elif stage in ('start','approach','lobby','doors','buy'):
                self.verified_until=now+15
            if stage:
                self.kind=''
                self.count=None
                self.read_at=-100.
            if cfg.get('hotel') and cfg.get('hotel_start') and cfg.get('hotel_route') and not stage:
                # No room HUD means the run has not started yet. The start button
                # is the only proof of a configured level, difficulty and team.
                start=self.entry.observe(img,v,now)
                if start:return start
            if cfg.get('hotel_route') and cfg.get('hotel_start') and cfg.get('hotel'):
                self.route.click_ms=cfg.get('hotel_click_ms',100)
                route=self.route.observe(img,g,stage,now)
                if route:return route
            if stage in ('approach','start') and cfg.get('hotel_start'):
                if self.started:return Seen(PREFIX+'已触发沙漏，等待战斗')
                if stage=='start':
                    return Seen(PREFIX+'开启战斗','F' if self.start_hits>=2 else '',(1260,752))
                return self.path.observe(img,g,now)
            return Seen(PREFIX+(MENU[stage]+' · 等待手动操作' if stage else '等待限时战斗'))
        self.route.interrupt()
        self.start_hits=0
        self.path.last=None
        kind=timed_battle(g)
        if not kind:
            self.hits=0
            self.current=None
            return Seen(PREFIX+'等待限时击败目标')
        # Another timed challenge uses the same timer, sword and boss name.
        if now>self.verified_until:
            self.hits=0
            return Seen(PREFIX+'请先显示旅馆房间进度')
        self.route.reset_door()
        self.route.card=''
        self.verified_until=now+8
        if self.kind!=kind or now-self.last_valid>4:
            self.kind=kind
            self.current=self.count=self.boss_low=None
            self.hits=0
            self.changed=now
        self.last_valid=now
        self.hits+=1
        title,point,react=battle
        if title!='战斗中':
            # Give visual warnings priority over basic attacks.
            move=react if react in ('guard','dodge') and cfg.get(react) else ''
            return Seen(PREFIX+title,move,point)
        if kind=='boss':
            hp=boss_health(g)
            if hp is None:return Seen(PREFIX+'等待确认首领血条')
            if self.boss_low is None or hp<self.boss_low:
                self.boss_low=hp
                self.changed=now
            label=PREFIX+f'雷可司·督察 · 约 {hp}%'
        else:
            if self.current is None or now-self.read_at>=.32:
                self.read_at=now
                self.current=read_count(v,img)
                if self.current is not None:
                    if self.count is None or self.current[1]!=self.count[1] or self.current[0]>self.count[0]:
                        self.changed=now
                        self.count=self.current
            if self.current is None:
                return Seen(PREFIX+'等待确认击败计数')
            done,total=self.current
            label=PREFIX+f'击败 {done}/{total}'
            if total==1:return Seen(PREFIX+'等待确认房间目标')
            if done==total:return Seen(label+' · 已完成')
        limit=42 if kind=='normal' and cfg.get('hotel_route') and total>=10 else 18
        if now-self.changed>limit:return Seen(label+' · 无进展，等待手动接管')
        if self.hits<2 or now<self.until:return Seen(label)
        return Seen(label+' · 普攻','attack')

    def record(self,seen,now):
        if seen.action=='click' and any(seen.label.startswith(PREFIX+w) for w in ENTRY):
            # The start button was pressed. Stop watching it and let room() take over.
            # Checked before route.record because a stale route.pending from an
            # earlier card page would otherwise swallow this click.
            self.entry.record(now)
            self.last_frame=now
            return
        if self.route.record(seen.action,now):
            # A walk itself takes 460 ms. Measure capture gaps from mouse/key release.
            self.last_frame=now
            return
        if seen.action=='F':
            self.started=True
        elif seen.action in ('walk','near','turn_left','turn_right'):
            self.path.record(seen.action,now)
        self.until=now+{'guard':.32,'dodge':.32,'F':.50}.get(seen.action,.16)
