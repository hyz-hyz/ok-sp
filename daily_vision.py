"""Silver Palace daily pages and F2 training checks. Coordinates use 1280 x 720."""
from dataclasses import dataclass
from pathlib import Path
import re
import cv2
import numpy as np
from affairs import visible
from simple_combat import page
from vision import named_target

# Cross-checked with the local HUD and the two public dungeon catalogues in 使用说明.md.
# Keep game titles as configuration keys and OCR targets. The material names
# are display labels, ordered left to right like the cards in F2.
PREP_TARGETS={'实战锻炼':'角色经验','动机分析':'武器经验','资金筹集':'盎司'}
GROUPS={
    '日常筹备':tuple(PREP_TARGETS),
    '潜质探索':('燃烧实验','凝结实验','电激实验','重力实验','辐射实验','纯化实验','腐化实验'),
    '行装整顿':('狼王的狩猎','督察的管制','乱党的骚动','滚石的炮火','异国的挑战','骑士的决斗','飞驰的灯影','逃犯的计谋'),
    '手法积累':('英雄的道路','护卫的刚韧','凶手的执意','亡者的谕示','救星的援手','证人的裁决'),
    '重案回顾':('永恒与瞬息','告别与焚毁')
}
TIER=('沿用游戏所选','一阶','二阶','三阶','四阶','五阶','六阶')
ALL_NAMES=sum(GROUPS.values(),())
DEFAULT_GROUP='日常筹备'
DEFAULT_NAME=GROUPS[DEFAULT_GROUP][0]
ENERGY_TARGET=150
MAX_BUDGET=210
DEFAULT_BUDGET=MAX_BUDGET

def training_unit(group):
    return 60 if group=='重案回顾' else 30

def budget_limit(group):
    unit=training_unit(group)
    return MAX_BUDGET//unit*unit

def target_label(name):
    return f'{PREP_TARGETS[name]} · {name}' if name in PREP_TARGETS else name

@dataclass(frozen=True)
class Plan:
    launch:bool=True
    rewards:bool=True
    group:str=DEFAULT_GROUP
    name:str=DEFAULT_NAME
    tier:int=0
    budget:int=0
    double:bool=True
    guard:bool=True
    dodge:bool=True
    dodge_ms:int=200
    auto_combat:bool=True
    combat_background:bool=True
    estate:bool=False
    coffee:bool=True
    consumable:bool=True
    exit_after:bool=False
    monthly_prompt:bool=True
    background:bool=True
    cursor_sync:bool=True

    @property
    def launch_only(self):
        return self.launch and not (self.estate or self.budget or self.rewards)

    @property
    def unit(self):
        return training_unit(self.group)

    def __post_init__(self):
        if self.name not in GROUPS.get(self.group,()) or self.tier not in range(7):
            raise ValueError('请重新选择历练分类、副本和难度')
        if type(self.budget)!=int or not 0<=self.budget<=MAX_BUDGET or self.budget%self.unit:
            raise ValueError(f'预算需为 {self.unit} 的倍数，最多 {budget_limit(self.group)} 点')
        if not any((self.launch,self.rewards,self.estate,self.budget)):
            raise ValueError('请至少开启一项日常内容')

with np.load(Path(__file__).with_name('daily_hud.npz'),allow_pickle=False) as data:
    T={k:data[k] for k in data}

# The scenery behind 功能轮盘 and the folded shortcut icons can be brighter than
# the lettering. The keycaps themselves stay opaque on both light and dark scenes.
_KEYCAPS={}
for key,(x1,y1,x2,y2) in {'mini_tab':(58,4,84,16),'mini_alt':(5,4,37,15),'mini_h':(40,5,53,19)}.items():
    _KEYCAPS[key]=T[key][y1:y2,x1:x2]
    _KEYCAPS['xy_'+key]=T['xy_'+key]+(x1,y1)

def has(g,key,q=.77,box=None):
    return visible(g,key,q,box,T)

def world_key(g,key):
    return has(g,key,.70) or visible(g,key,.87,bank=_KEYCAPS)

def locate(g,key,box,q=.73):
    x,y,r,b=box
    t=T[key]
    h,w=t.shape
    roi=g[y:b,x:r]
    _,score,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(roi,t,cv2.TM_CCOEFF_NORMED))
    if score>=q and roi[v:v+h,u:u+w].std()>=max(4,.43*t.std()):
        return x+u+w//2,y+v+h//2

def gray(img):
    return cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)

def red(img,x,y,size=7):
    b,g,r=cv2.split(img[max(0,y-size):y+size+1,max(0,x-size):x+size+1])
    return np.count_nonzero((r>183)&(g<112)&(b<98))>=8

# The top-left timed income and right-hand assistance are separate rewards.
# The milestone panel below the income is not part of dispatch.
ESTATE=('estate_city','estate_list','estate_team','estate_report')
def estate_page(g):
    if has(g,'estate_report',.82) and has(g,'estate_close',.82):return 'estate_report'
    if has(g,'estate_title') and has(g,'estate_tab') and has(g,'home'):
        if g[87:111,44:72].mean()>115:return 'estate_list'
    if has(g,'estate_city') and (has(g,'home') or has(g,'estate_bright_home')):
        if has(g,'estate_icon') or has(g,'estate_done') or has(g,'estate_done_note'):
            return 'estate_city'
    if has(g,'estate_select') and has(g,'estate_squad') and has(g,'estate_time'):
        return 'estate_team'
    return ''


_REPEAT={'一键派遣','再次派遣','重新派遣','一键再次派遣','一键重新派遣','一键协助','再次协助',
         '重新协助','一键再次协助','一键重新协助','一键派出','再次派出','继续协助','一键再派遣'}
_COLLECT={'收取','领取','一键收取','一键领取','全部领取','领取奖励','收取奖励','领取协助奖励','完成协助'}
_COST=re.compile(r'购买|支付|花费|加速|扣除|消耗|补充|兑换|付费|解锁|召回|刷新|提前结束')


def estate_choice(rows,can_collect=True,receipt=False):
    # Never accept a generic confirmation or a substring (e.g. 花费...再次派遣).
    if any(_COST.search(s) for s,_,_ in rows):return None
    repeat,claim=[],[]
    for s,x,y in rows:
        s=re.sub(r'\s+','',s)
        bottom=90<=x<=1220 and 510<=y<=697
        on_row=not receipt and 1058<=x<=1208 and 185<=y<=239
        if bottom or on_row:
            # Quantize small OCR jitter so stable() can compare fresh readings.
            point=(round(x/6)*6,round(y/6)*6)
            if s in _REPEAT:repeat.append(('repeat',*point))
            if can_collect and s in _COLLECT:claim.append(('collect',*point))
    choices=claim or repeat
    return choices[0] if len(choices)==1 else None


def estate_roster(g):
    # A turn is accepted only if the right-hand seat and its matching order
    # badge on a character card agree. A dim Begin button isn't enough.
    seats=[bool(locate(g,'estate_plus',(x-27,183,x+28,246),.82)) for x in (1046,1126)]
    if seats==[True,False]:return None
    count=2-sum(seats)
    selected={}
    available=[]
    for i in range(9):
        dx,dy=282*(i%3),170*(i//3)
        badge=(298+dx,55+dy,342+dx,102+dy)
        badges=[n for n in (1,2) if locate(g,'estate_'+str(n),badge,.88)]
        if badges:
            if len(badges)!=1 or badges[0] in selected:return None
            selected[badges[0]]=i
            continue
        if locate(g,'estate_joined',(50+dx,65+dy,187+dx,112+dy),.70):continue
        if locate(g,'estate_available',(138+dx,157+dy,305+dx,205+dy),.79):
            available.append((178+dx,153+dy))
    if set(selected)!=set(range(1,count+1)):return None
    if count==2:
        if has(g,'estate_ready',.81) and g[650:671,976:1027].mean()>190:
            return ('begin',1083,659)
        return None
    if not available:return ('manual',0,0)
    return ('pick'+str(count+1),*available[0])


def estate_action(img,reader,claimed=False,income_pending=False,started=False):
    g=gray(img)
    if income_pending and has(g,'got') and has(g,'dismiss',.68):
        return ('income_close',640,661)
    state=estate_page(g)
    if state=='estate_report':
        # Clicking the completed icon can go straight to the report.
        # Require the report, its Close button and the exact gold action.
        if started or not has(g,'estate_again',.85):return None
        rows=reader.words(img,240,159,1044,693,.75,1.5)
        if any(_COST.search(s) for s,_,_ in rows):return ('manual',0,0)
        return ('repeat',810,659)
    if state=='estate_city':
        if started:
            if has(g,'estate_icon') and not has(g,'estate_done_note'):return ('verify',1225,110)
            return None
        if not income_pending and has(g,'estate_income',.82):
            return ('income',237,76)
        return ('open',1225,110)
    if income_pending:return None
    if state=='estate_team':return estate_roster(g)
    receipt=claimed and has(g,'got')
    if state!='estate_list' and not receipt:
        if not claimed:return None
        # Some rewards have their own results header rather than 已获得.
        header=reader.words(img,323,33,960,244,.84,1.5)
        if not any(s in ('协助完成','协助结束','协助奖励','协助结算','获得奖励','已获得') for s,_,_ in header):
            return None
        receipt=True
    if not receipt and has(g,'estate_recall',.76):return ('busy',0,0)
    rows=list(reader.words(img,60,481,1244,705,.80,1.75))
    if not receipt:rows.extend(reader.words(img,994,145,1235,249,.79,2.5))
    else:rows.extend(reader.words(img,212,233,1060,480,.78,1.25))
    if any(_COST.search(s) for s,_,_ in rows):
        if any(s=='召回' for s,_,_ in rows):return ('busy',0,0)
        return ('manual',0,0)
    act=estate_choice(rows,not claimed,receipt)
    if act:return act
    if receipt:
        if has(g,'dismiss',.68):return ('dismiss',640,661)
        return None
    if has(g,'estate_free',.92) and has(g,'estate_offer',.79) and g[202:227,1068:1100].mean()<115:
        return ('offer',1131,214)
    # An unknown occupied row isn't a free slot, even if its state changed
    # between the animation and the next capture.
    return None


def scene(img):
    g=gray(img)
    if has(g,'got') and has(g,'dismiss',.68):return 'got'
    estate=estate_page(g)
    if estate:return estate
    if has(g,'pass_tasks') and has(g,'task_tab',.70):return 'pass_tasks'
    if has(g,'pass_track') and has(g,'track_tab',.70):return 'pass_track'
    if has(g,'pass_up',.79):return 'pass_up'
    if has(g,'reward') and has(g,'collect'):return 'claim'
    if has(g,'success') and has(g,'retry') and has(g,'exit'):return 'result'
    if has(g,'map_reward'):return 'map'
    if has(g,'events'):
        if has(g,'first',.71):return 'first'
        if has(g,'opening',.71):return 'opening'
        return 'events'
    if has(g,'todo',.70):
        if has(g,'roam') and has(g,'levels',.68):return 'roam'
        if has(g,'training',.73) and has(g,'training_side',.63,(171,216,332,350)):return 'training'
        return 'todo'
    if has(g,'plan') and has(g,'plan_bar'):return 'plan'
    if has(g,'start',.78):return 'detail'
    return page(g)

def compact(img):
    # Right-hand shortcuts fold away after a battle. Require all three exploration cues.
    g=gray(img)
    return all(world_key(g,k) for k in ('mini_alt','mini_tab','mini_h'))

def navigation(img):
    state=scene(img)
    if not state and compact(img):return 'world'
    return state

MENU_LABELS={'pass':'侦探行令','plan':'阶段计划','estate':'地产','f2':'待办事项','events':'城中大事'}


def menu_point(img,key,reader=None):
    if scene(img)!='menu':return None
    t=T['menu_'+key]
    x,y=map(int,T['xy_menu_'+key])
    h,w=t.shape
    return named_target(gray(img),reader,MENU_LABELS[key],t,(x-17,y-15,x+w+17,y+h+19),.74)

def pass_reward(img,tab):
    # Ignore the nearby gold 解锁 and 等级购买 buttons and all individual items.
    if tab not in ('pass_tasks','pass_track') or scene(img)!=tab:return None
    dot=red(img,615 if tab=='pass_tasks' else 555,18,9)
    if not dot:return ()
    return locate(gray(img),'pass_all',(814,630,1266,688),.84)

def milestone(img):
    g=gray(img)
    if scene(img)!='roam':return None
    for i in range(5):
        y=459-round(i*57.5)
        if red(img,235,y-14) and has(g,'gift',.67,(194,y-23,245,y+24)):
            return (20*(i+1),219,y)
    return ()

def collected(img,tier):
    y=459-round((tier//20-1)*57.5)
    return scene(img)=='roam' and has(gray(img),'check',.73,(194,y-23,245,y+24)) and not red(img,235,y-14)

def activity_step(img):
    """Prefer any remaining red dot. The 100-point tick is final even above 100."""
    target=milestone(img)
    if target==() and collected(img,100):
        return 'complete'
    return target

def stage_reward(img):
    if scene(img)!='plan':return None
    pt=locate(gray(img),'plan_claim',(22,510,1245,615),.82)
    return pt if pt and red(img,pt[0]+101,pt[1]-269,12) else ()

def prompt(img,kind):
    g=gray(img)
    if kind not in ('open','take'):return False
    word=locate(g,kind,(694,357,800,397),.69)
    if not word and kind=='open':word=locate(g,'open_dim',(710,360,789,393),.74)
    if not word:return False
    return any(locate(g,k,(611,352,651,398),.70) for k in ('key','key_dim'))

def weekly_complete(img):
    # The arena has no world minimap. Require both the objective and exit HUD.
    g=gray(img)
    return has(g,'weekly_esc',.81) and (has(g,'weekly_done',.76) or has(g,'weekly_done_alt',.76))

def weekly_marker(img):
    # The floating white loop grows with distance travelled. Search a pyramid
    # and compare the light trails without the surrounding arena brightness.
    roi=gray(img)[:592]
    best=None
    score=.51
    for scale in (2,4,8):
        roi=cv2.resize(roi,None,fx=.5,fy=.5,interpolation=cv2.INTER_AREA)
        detail=_trails(roi)
        for t in (_WEEKLY_LOOPS+_WEEKLY_CLOSE if scale==8 else _WEEKLY_LOOPS):
            h,w=t.shape
            _,value,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(detail,t,cv2.TM_CCOEFF_NORMED))
            if value<=score:continue
            cx,cy=x+w//2,y+h//2
            if roi[cy-2:cy+3,cx-2:cx+3].max()<200:continue
            best=(cx*scale,cy*scale)
            score=value
    return best

def _trails(g):
    return cv2.subtract(g,cv2.GaussianBlur(g,(0,0),2))

def _loop_sizes(key,widths):
    h,w=T[key].shape
    return tuple(_trails(cv2.resize(T[key],(n,round(n*h/w)),interpolation=cv2.INTER_AREA)) for n in widths)

_WEEKLY_LOOPS=_loop_sizes('weekly_light',(28,33,37,41,46,52))
_WEEKLY_CLOSE=_loop_sizes('weekly_close',(42,48,56,64,72,82,90))

def marker(img):
    # Only used immediately after a verified dungeon fight. Exclude the minimap.
    g=gray(img)
    box=(200,64,1130,409)
    point=(locate(g,'loot',box,.73) or locate(g,'loot_lit',box,.76)
           or locate(g,'loot_near',box,.72))
    if point:return point
    # A bright column behind the chest can bleach out its border. Both
    # references must then agree on the same small patch.
    point=locate(g,'loot',box,.64)
    if point:
        x,y=point
        if locate(g,'loot_lit',(x-15,y-12,x+16,y+12),.55):return point

def number(text):
    return re.sub(r'\s+','',text).replace('×','x').replace('X','x').replace('：',':')

def energy(v,img,area):
    rect={'claim':(1125,20,1220,55),'detail':(1056,26,1185,56),'training':(1005,24,1154,56)}[area]
    for s,_,_ in v.words(img,*rect,.76,3):
        m=re.fullmatch(r'(\d{1,3})/240\+?',number(s))
        if m and int(m[1])<=240:return int(m[1])

def cost(v,img,result=False):
    rect=(722,604,948,655) if result else (1037,603,1175,637)
    rows=v.words(img,*rect,.75,3)
    if not result and len(rows)==2:
        # A red price (insufficient stamina) may be a separate OCR box.
        (label,x,y),(fee,u,t)=sorted(rows,key=lambda row:row[1])
        if (abs(x-1094)<=16 and abs(u-1143)<=12 and abs(y-622)<=6 and abs(t-y)<=4
                and number(label) in ('消耗','消耗:') and number(fee) in ('30','60')):
            return int(fee)
        return None
    for text,_,_ in rows:
        m=re.fullmatch(r'消耗:?[^0-9]?(30|60)',number(text))
        if m:return int(m[1])
    if result:
        # During the success animation OCR may split the fee across two
        # boxes. A wider crop preserves the whole line over the Retry button.
        rows=v.words(img,286,551,940,698,.75,2.5)
        if not any(s=='再来一次' and 776<=x<=845 and 648<=y<=670 for s,x,y in rows):return None
        amounts=[m[1] for s,x,y in rows if 777<=x<=844 and 614<=y<=635
                 and (m:=re.fullmatch(r'消耗:?(30|60)',number(s)))]
        if len(amounts)==1:return int(amounts[0])

def detail(v,img):
    if scene(img)!='detail':return None
    for text,_,_ in v.words(img,952,56,1192,113,.75,2):
        text=number(text)
        m=re.fullmatch(r'(.+?)[·•.・]?(一阶|二阶|三阶|四阶|五阶|六阶)',text)
        if m and m[1] in ALL_NAMES:
            return m[1],TIER.index(m[2]),cost(v,img),energy(v,img,'detail')

def weekly_start(v,img):
    # Only the existing party, never the adjacent quick team button.
    buttons=sorted(v.words(img,807,626,1258,687,.80,2),key=lambda row:row[1])
    if [s for s,_,_ in buttons]!=['快速编队','开始战斗']:return None
    (_,x,y),(_,u,t)=buttons
    if abs(x-918)>12 or abs(u-1143)>12 or max(abs(y-659),abs(t-659))>8:return None
    title=v.words(img,46,19,158,72,.80,2.5)
    if len(title)==1 and title[0][0]=='搭档':return (1143,659)


def training_tab(v,img):
    # Empty tuple means the list is already open. Never click an active tab
    # while its sidebar is still loading, or a task's 领取/前往 below it.
    state=scene(img)
    if state=='training':return ()
    if state not in ('roam','todo'):return None
    g=gray(img)
    if has(g,'training',.73):return None
    hits=[(x,y) for s,x,y in v.words(img,437,143,489,178,.76,3)
          if s=='历练' and abs(x-458)<=10 and abs(y-160)<=7]
    if len(hits)==1:return hits[0]


def category(v,img,group):
    if scene(img)!='training':return None
    names=v.words(img,158,178,360,596,.73,3)
    matches=[(x,y) for s,x,y in names if s==group]
    return matches[0] if len(matches)==1 and len({s for s,_,_ in names if s in GROUPS})>=2 else None

def destination(v,img,name):
    if scene(img)!='training':return None
    # Cards show the name above and 前往 at their base. Some tabs instead list rows.
    # 日常筹备 / 潜质探索 use a compact grid of cards (3 across).
    grid=v.words(img,354,188,1119,583,.73,2)
    for s,x,y in grid:
        if s!=name:continue
        links=[(u,t) for text,u,t in grid if text=='前往' and abs(u-x)<54 and 69<t-y<109]
        if len(links)==1:return links[0]
    cards=v.words(img,354,188,1113,236,.73,3)
    for s,x,y in cards:
        if s!=name:continue
        buttons=v.words(img,354,526,1113,578,.75,3)
        dest=[(u,t) for text,u,t in buttons if text=='前往' and abs(u-x)<84]
        return dest[0] if len(dest)==1 else None
    rows=grid
    for s,x,y in rows:
        if s==name and x<720:
            dest=[(u,t) for text,u,t in rows if text=='前往' and u>840 and abs(t-y)<21]
            if len(dest)==1:return dest[0]

@dataclass(frozen=True)
class Bill:
    available:int
    unit:int
    selected:int
    maximum:int
    def choose(self,left,double):
        return min(self.maximum,2 if double else 1,min(left,self.available)//self.unit)

def bill(v,img):
    if scene(img)!='claim':return None
    g=gray(img)
    available=energy(v,img,'claim')
    if available is None:return None
    rows=v.words(img,446,293,697,442,.73,3)
    charges={}
    for s,x,y in rows:
        m=re.fullmatch(r'消耗[^0-9]{0,3}(\d{2,3})获取(2倍)?奖励',number(s))
        if m:
            slot=2 if m[2] else 1
            if abs(y-(320 if slot==1 else 408))>10 or slot in charges:return None
            charges[slot]=int(m[1])
    if charges.get(1) not in (30,60) or not has(g,'opt1',.76):return None
    if not has(g,'opt2',.76) or charges.get(2)!=charges[1]*2:return None
    checked=[i for i,y in ((1,319),(2,408)) if locate(g,'radio',(856,y-18,898,y+19),.88)]
    if len(checked)==1:return Bill(available,charges[1],checked[0],2)


def travel(v,img,plan):
    if scene(img)!='map':return None
    titles=v.words(img,922,20,1209,66,.76,3)
    if [s for s,_,_ in titles]!=[plan.name]:return None
    prices=v.words(img,973,588,1197,636,.76,3)
    line=''.join(number(s) for s,x,y in sorted(prices,key=lambda p:p[1]) if abs(y-614)<=12)
    if not re.fullmatch(r'消耗[精体]力:?[^0-9]?'+str(plan.unit),line):return None
    if has(gray(img),'travel'):return (1087,658)
    # Equipment dungeons have two controls. Only the left button travels.
    buttons=sorted(v.words(img,910,637,1258,685,.80,2.5),key=lambda p:p[1])
    if len(buttons)!=2:return None
    (left,x,y),(right,u,t)=buttons
    if (left,right)==('前往','追踪') and abs(x-994)<20 and abs(u-1169)<20 and abs(y-660)<10 and abs(t-660)<10:
        return (994,659)

def pin_dialog(v,img):
    # Only the free travel confirmation after 前往. Never accept generic dialogs.
    body=v.words(img,376,320,919,387,.85,2.5)
    if len(body)!=1:return None
    line,x,y=body[0]
    if line.rstrip('？?')!='是否快速移动到距离最近的思维图钉处并追踪目标' or abs(x-640)>15 or abs(y-352)>9:return None
    heading=v.words(img,428,253,852,309,.85,2.5)
    if [s for s,_,_ in heading]!=['提示']:return None
    buttons=sorted(v.words(img,430,397,848,462,.85,2.5),key=lambda p:p[1])
    if len(buttons)!=2:return None
    (left,x,y),(right,u,t)=buttons
    if (left,right)==('取消','确认') and abs(x-526)<12 and abs(u-754)<12 and abs(y-427)<10 and abs(t-427)<10:
        return (754,427)

def wolf_target(img,plan):
    """The tracked wolf badge, never the story quest diamond or the exit."""
    if plan.name!='狼王的狩猎' or navigation(img)!='world':return None
    g=gray(img)
    hud=locate(g,'wolf',(155,100,1130,580),.73)
    mini=locate(g,'wolf_mini',(63,31,192,160),.70)
    if mini and (mini[0]-126)**2+(mini[1]-95)**2>59**2:mini=None
    if hud or mini:return hud,mini

def wolf_distance(reader,img,hud):
    if not hud:return None
    x,y=hud
    words=reader.words(img,x-34,y+15,x+34,y+33,.80,3.5)
    if len(words)==1:
        match=re.fullmatch(r'(\d{1,3})[mM]',words[0][0])
        if match and int(match[1])<=160:return int(match[1])

def clock_mask(img):
    b,g,r=cv2.split(img)
    return ((b>209)&(g>164)&(r>143)&(cv2.subtract(b,r)>=12)).astype('uint8')


def hourglass_center(mask):
    """Locate the paired rails independently of the horizontal ribbon of light."""
    joined=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
    # At close range the bright glass itself can join the rails. A wider
    # opening separates them again without losing distant silhouettes.
    hits=[]
    for width in (25,65):
        hits.extend(_hourglass_candidates(mask,joined,width))
    # One rail may split into several bright strips. Reject separate gates.
    if hits:
        xs,ys=zip(*hits)
        if max(xs)-min(xs)<=20 and max(ys)-min(ys)<=20:
            return sum(xs)//len(xs)


def _hourglass_candidates(mask,joined,width):
    rails=cv2.morphologyEx(joined,cv2.MORPH_OPEN,np.ones((3,width),np.uint8))
    bars=[(int(x+w//2),int(y+h//2),int(w)) for x,y,w,h,_ in
          cv2.connectedComponentsWithStats(rails)[2][1:] if w>=32 and h<=.48*w]
    centers=[]
    for x,y,w in bars:
        for u,v,b in bars:
            gap=v-y
            if not 56<=gap<=390 or abs(u-x)>.23*gap:continue
            if not (.43*gap<w<.84*gap and .43*gap<b<.84*gap and .68<w/b<1.5):continue
            cx=(x+u)//2
            dx=round(gap*.39)
            pad=round(gap*.09)
            if y<pad or v+pad>mask.shape[0] or cx<dx or cx+dx>mask.shape[1]:continue
            cut=mask[y-pad:v+pad,cx-dx:cx+dx]
            shape=cv2.resize(cut.astype('f'),(20,30),interpolation=cv2.INTER_AREA)
            if any(cv2.matchTemplate(view,T['hourglass_profile'],cv2.TM_CCOEFF_NORMED)[0,0]>.61
                   for view in (shape,shape[:,::-1])):
                centers.append((cx,(y+v)//2))
    return centers


def clock_center(img):
    """Find a single floating gate by its lit canopy, pillars and tapered foot.
    Side views have no dial. Ignore the quest diamond and the reward badge.
    """
    mask=clock_mask(img)
    joined=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((7,5),np.uint8))
    stats=cv2.connectedComponentsWithStats(joined)[2]
    candidates=[]
    for x,y,w,h,area in stats[1:]:
        if h<175 or not .17*h<=w<=.52*h or area<.20*w*h:continue
        shape=cv2.resize(mask[y:y+h,x:x+w].astype('f'),(16,40),interpolation=cv2.INTER_AREA)
        if not .18<shape.mean()<.64:continue
        if any(cv2.matchTemplate(shape,t,cv2.TM_CCOEFF_NORMED)[0,0]>.66 for t in T['gate_profiles']):
            candidates.append(int(x+w//2))
    if len(candidates)==1:return candidates[0]
    if not candidates:return hourglass_center(mask)


def clock_in_front(img):
    """Allow a short approach only on an aligned gate in the open world."""
    if navigation(img)!='world':return False
    center=clock_center(img)
    return center is not None and abs(center-640)<=110


def gate_glow(img):
    """Partial view after moving toward an already identified entrance."""
    if navigation(img)!='world':return False
    b,_,r=cv2.split(img[75:340,330:880])
    lit=(b>=190)&(r>=115)&(b.astype(np.int16)-r>=12)
    if not all(lit[i:i+60].mean()>.055 for i in range(0,210,60)):return False
    return 430<np.nonzero(lit)[1].mean()+330<835

def gate(v,img,plan):
    # A direct teleport can put the name right below the top HUD. On
    # illuminated walls the gold family line may disappear, so verify
    # the wolf badge immediately above its exact title instead.
    words=v.words(img,293,27,960,392,.73,2)
    for s,x,y in words:
        if s!=plan.name:continue
        if any(t==plan.group and abs(u-x)<30 and 10<b-y<45 for t,u,b in words):return x,y
        if s=='狼王的狩猎' and y>=45 and locate(gray(img),'wolf',(x-24,y-45,x+24,y-6),.72):return x,y

def receipt(v,img):
    if scene(img)!='result':return None
    count=2 if has(gray(img),'x2',.72,(300,256,972,504)) else 1
    charge=cost(v,img,True)
    if charge:return charge,count
