"""Optional foreground hotel run. Decisions use a normalized 1280 x 720 client."""
from pathlib import Path

import cv2
import numpy as np

from vision import Seen

with np.load(Path(__file__).with_suffix('.npz'),allow_pickle=False) as archive:
    T=dict(archive)

PREFIX='希尔伯特旅馆 · '
DOORS={'normal':'普通战斗','hard':'困难战斗','final':'首领战斗','supply':'补给商店','event':'随机事件'}
# Route waits have no outer deadline. Turn a long wait into a manual prompt
# instead of polling silently forever. Before giving up on the selected-card
# state, retry the known confirm button a bounded number of times: lit() can
# miss an enabled button on a darker background.
WAIT_TIMEOUT=3.
CONFIRM_RETRIES=2


def match(g,key,dx=0,dy=0):
    x,y=T['xy_'+key]
    x,y=x+dx,y+dy
    needle=T[key]
    h,w=needle.shape
    roi=g[y-4:y+h+4,x-4:x+w+4]
    _,q,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(roi,needle,cv2.TM_CCOEFF_NORMED))
    return q>.78 and roi[v:v+h,u:u+w].std()>.6*needle.std()


def roster(g):
    if match(g,'preset') and match(g,'main_badge'):
        return 'preset'
    if match(g,'roster') and match(g,'partners') and match(g,'team_rule'):
        return 'team'
    return ''


def lit(g,key):
    x,y=T['xy_'+key]
    return match(g,key) and g[y:y+22,x-45:x-7].mean()>186


def filled(g):
    return (match(g,'leader') and lit(g,'register') and
            all(not match(g,'empty',x-570) and g[580:613,x-16:x+16].std()>16
                for x in (570,642,714)))


def card_row(g,stage):
    keys=('gift1','gift2','gift3') if stage=='gift' else ('one','two','three')
    return all(match(g,key) for key in keys)


def floor_number(g):
    roi=g[96:126,29:52]
    scores=[cv2.minMaxLoc(cv2.matchTemplate(roi,T[f'floor{i}'],cv2.TM_CCOEFF_NORMED))[1]
            for i in range(1,9)]
    best,second=sorted(scores,reverse=True)[:2]
    if best>.80 and best-second>.07:return scores.index(best)+1


def markers():
    result=[]
    for k,sizes in (('normal',(26,30,33)),('normal_small',(19,21,23)),
                    ('hard',(22,25)),('supply',(16,18,20,22,24,27)),('final',(21,24,27,31)),('event',(19,22,26))):
        for size in sizes:
            result.append((k.split('_')[0],cv2.resize(T[k],(size,size))))
    return result


MARKERS=markers()


def doorway(img,g):
    # The purple grapple prompt can sit right on top of a door. Never use F here.
    options=[]
    roi=g[:370,15:1265]
    for kind,t in MARKERS:
        _,q,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(roi,t,cv2.TM_CCOEFF_NORMED))
        if q<.73:
            if kind not in ('normal','hard') or q<.60:continue
            text=g[v+len(t):v+len(t)+24,u:u+len(t)+30]
            if cv2.minMaxLoc(cv2.matchTemplate(text,T['battle_text'],cv2.TM_CCOEFF_NORMED))[1]<.72:continue
        size=len(t)
        x,y=u+15+size//2,v+size//2
        icon=img[v:v+size,u+15:u+15+size]
        light=roi[v:v+size,u:u+size]>130
        if light.sum()<size*size*.15:continue
        b,_,r=icon[light].mean(axis=0)
        if kind=='final' and (q<.80 or not 4<r-b<40):continue
        if kind in ('supply','event') and b-r<4:continue
        if kind in ('normal','hard'):
            # Both sword glyphs share a silhouette. The red one is the ordinary door.
            kind='hard' if b-r>6 else 'normal'
        # Amber wall lamps have a similar silhouette, but no white caption.
        letters=img[y+size//2:y+size*2,x-15:x+16]
        if np.count_nonzero(letters.min(axis=2)>145)<12:continue
        options.append((list(DOORS).index(kind),-q,x,y,kind))
    if not options or all(o[-1]=='event' for o in options):
        # The purple hook can cover the distant supply glyph. Require the localized
        # name and the small bright crest immediately above it on the same door.
        for width in (42,52,59):
            caption=cv2.resize(T['supply_text'],(width,round(width*15/42)))
            _,q,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(roi,caption,cv2.TM_CCOEFF_NORMED))
            x,y=u+15+width//2,v-round(12*width/42)
            if q<.55 or y<14 or np.count_nonzero(g[y-8:y+8,x-8:x+8]>155)<24:continue
            crest=g[y-14:y+14,x-14:x+14]
            if any(cv2.minMaxLoc(cv2.matchTemplate(crest,t,cv2.TM_CCOEFF_NORMED))[1]>(.50 if q>.74 else .62)
                   for k,t in MARKERS if k=='supply'):
                return 'supply',x,y
        if not options:return None
    _,_,x,y,kind=min(options)
    return kind,x,y


class Route:
    def __init__(self):
        self.team='open'
        self.ack=False
        self.card=self.card_stage=''
        self.now=0.
        self.waiting=''
        self.wait_since=0.
        self.confirm_retries=0
        self.in_menu=False
        self.click_ms=100
        self.until=0.
        self.pending=None
        self.reset_door()
        self.interrupt()

    def interrupt(self):
        self.last=None
        self.pending=None
        self.waiting=''
        self.confirm_retries=0
        self.cross_until=0.
        self.recover_at=0.
        self.back_steps=0

    def reset_door(self):
        self.floor=None
        self.steps=self.stalls=self.searches=0
        self.after=None
        self.cross_until=0.
        self.walks=0
        self.recover_at=0.
        self.back_steps=self.recoveries=0
        self.approaching=False
        self.focus_kind=''

    def wait(self,label):
        self.last=None
        if label!=self.waiting:
            self.waiting=label
            self.wait_since=self.now
        if self.now-self.wait_since>=WAIT_TIMEOUT and '请手动' not in label:
            return Seen(PREFIX+label+' · 已停滞，请手动处理')
        return Seen(PREFIX+label)

    def propose(self,name,label,point,move='click'):
        old=self.last
        self.last=(name,move,point)
        pt=(point[0]*2,point[1]*2)
        if (not old or old[:2]!=(name,move) or abs(point[0]-old[2][0])>40 or
                abs(point[1]-old[2][1])>42):
            return Seen(PREFIX+'核对'+label,point=pt)
        self.pending=name
        return Seen(PREFIX+label,move,pt)

    def arrange(self,g,page):
        if page=='preset':
            if self.team in ('applied','entered'):
                return self.wait('等待推荐队伍生效')
            for i in range(3):
                if match(g,'apply',0,i*102):
                    return self.propose('apply',f'应用推荐搭档第 {i+1} 组',(803,264+102*i))
            return self.wait('当前没有可用推荐，请手动编队')
        if self.team=='open':
            return self.propose('preset','打开推荐搭档',(1136,539))
        if self.team=='applied':
            self.ack=self.ack or match(g,'success')
            if self.ack and filled(g):
                return self.propose('register','已确认四名角色，登记入住',(1140,660))
            return self.wait('等待应用成功及四人编队')
        return self.wait('等待推荐列表或入住')

    def navigate(self,img,g,now):
        # A shop/event can lead straight to another door without a battle in between.
        floor=floor_number(g)
        if not floor:return self.wait('等待房间进度清晰')
        if floor!=self.floor:
            self.reset_door()
            self.last=None
            self.floor=floor
        if self.steps>=46 or self.stalls>=4:
            return self.wait('选门无进展，请手动过门')
        if self.recover_at:
            if now<self.recover_at:return self.wait('核对是否过门')
            if self.recoveries>=2:return self.wait('选门无进展，请手动过门')
            if self.back_steps<2:
                return self.propose('retreat','退出门框重新对准',(640,360),'back')
            self.recover_at=0.
            self.back_steps=0
            self.recoveries+=1
            self.after=None
            self.approaching=False
            self.walks=3
        target=doorway(img,g)
        if not target:
            if now<self.cross_until:
                return self.propose('cross','穿过已对准的房门',(640,80),'walk')
            if not self.approaching and self.searches<29 and self.after is None:
                return self.propose('search','转动视角寻找门标',(1040,200),'turn_right')
            return self.wait('等待清晰的房门标记')
        kind,x,y=target
        self.cross_until=0.
        # The camera sits over the character's right shoulder. Progressively
        # align with the walking line, especially near a door that opens outward.
        aim=max(548,610-17*self.walks)
        error=abs(x-aim)
        if self.focus_kind and kind!=self.focus_kind:
            return self.wait('原门标已丢失，请重新对准'+DOORS[self.focus_kind]+'门')
        if self.after:
            old,action=self.after
            self.after=None
            better=error<abs(old[0]-640)-5 if action.startswith('turn') else abs(y-old[1])>3
            self.stalls=0 if better else self.stalls+1
        label=DOORS[kind]+'门'
        if error>(65 if not self.walks else 36):
            return self.propose(kind,'对准'+label,(640+x-aim,y),'turn_left' if x<aim else 'turn_right')
        return self.propose(kind,'走向'+label,(x,y),'walk')

    def observe(self,img,g,stage,now):
        self.now=now
        self.pending=None
        self.in_menu=stage in ('cards','gift')
        if stage in ('approach','start','lobby','doors','buy'):
            self.card=self.card_stage=''
            self.confirm_retries=0
        # Elite encounters can award both pages without returning to the room.
        if stage in ('cards','gift') and stage!=self.card_stage:
            self.card_stage=stage
            self.card=''
            self.last=None
            self.confirm_retries=0
        if stage in ('approach','start','buy','cards','gift','result'):
            self.reset_door()
        if stage!='doors':
            self.cross_until=self.recover_at=0.
            self.back_steps=0
        if not stage:
            page=roster(g)
            self.in_menu=bool(page)
            if page=='team' and self.team=='applied' and match(g,'success'):
                self.ack=True
        if now<self.until:return self.wait('等待界面更新')
        if not stage and page:return self.arrange(g,page)
        if stage=='cards' and match(g,'recast') and match(g,'recast_hint'):
            if self.card!='recast' and match(g,'recast_arrow') and lit(g,'recast_ok'):
                return self.propose('recast','确认当前催化剂重塑',(1146,660))
            return self.wait('等待重塑结束或手动选择催化剂')
        if stage in ('gift','cards'):
            if not card_row(g,stage) or self.card=='done':
                return self.wait('等待三选一界面或手动处理')
            if lit(g,'ok'):
                return self.propose('confirm','确认当前选卡',(1146,660))
            if not self.card:
                return self.propose('pick','选择首张'+('礼宾卡' if stage=='gift' else '催化剂'),(340,216),
                                    'hotel_card' if stage=='gift' else 'click')
            label='等待选卡确认按钮点亮'
            if self.waiting==label and now-self.wait_since>=WAIT_TIMEOUT:
                if self.confirm_retries<CONFIRM_RETRIES:
                    return self.propose('confirm_retry',
                                        f'补点确认当前选卡（{self.confirm_retries+1}/{CONFIRM_RETRIES}）',
                                        (1146,660))
                return Seen(PREFIX+label+' · 已停滞，请手动处理')
            return self.wait(label)
        if stage=='doors':return self.navigate(img,g,now)
        self.last=None
        return None

    def record(self,move,now):
        name=self.pending
        if not name:return False
        if name=='preset':self.team='list'
        elif name=='apply':self.team='applied'
        elif name=='register':self.team='entered'
        elif name=='pick':
            self.card='picked'
            self.confirm_retries=0
        elif name=='confirm_retry':self.confirm_retries+=1
        elif name=='confirm':self.card='done'
        elif name=='recast':self.card='recast'
        else:
            self.steps+=1
            if name=='search':self.searches+=1
            elif name=='cross':
                self.cross_until=0.
                self.recover_at=now+1.25
            elif name=='retreat':self.back_steps+=1
            else:
                point=self.last[2]
                self.after=point,move
                self.focus_kind=name
                if move=='walk':
                    self.walks+=1
                    self.approaching=True
                    if point[1]<168:self.cross_until=now+.85
        self.last=self.pending=None
        self.waiting=''
        self.until=now+(max(40,min(400,self.click_ms))/1000 if move in ('click','hotel_card') else .10)
        return True
