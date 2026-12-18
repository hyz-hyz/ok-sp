"""One round set of 红藤秘弈 through the existing window-only input bridge."""
import time
from collections import Counter
from dataclasses import dataclass
import cv2
import numpy as np
from spcoffee import coffee_bot as core
from affairs import click720,color720,balance,fraction,digits
from screen import CaptureUnavailable,StaleFrame
from vine_rules import DEFAULT_STRATEGY,STRATEGIES,Rules,mark_key,plan
from vine_entry import (PATH, Approach, activate_entry, entrance, marker, table_position,
                        reach_table, card_target, travel_target)
from vine_route import actor,character_page,cleared,locked,start_next
from vine_vision import (counters,informants,levels,lifted,match,positions,preview,
                         read_hand,quill_marks,shop_funds,shop_slot_empty,store_offers,stamps,table,
                         stamp_symbol,stamp_caption,stamp_cards)


@dataclass(frozen=True)
class VinePlan:
    MAX_ROUNDS=99
    rounds:int=1
    shop:bool=True
    shares:int=0
    claim:bool=False
    advice:bool=False
    cursor_sync:bool=False
    advance:bool=False
    retry_loss:bool=True
    budget:int=0
    auto_enter:bool=True
    strategy:str=DEFAULT_STRATEGY

    @property
    def until_empty(self):
        return self.claim and self.rounds==0

    @property
    def auto_shares(self):
        return self.claim and not self.shares

    @property
    def max_starts(self):
        if self.until_empty:return None
        # Each completed budgeted round must confirm at least one five-point share.
        return self.budget//5 if self.budget else self.rounds or self.MAX_ROUNDS

    def __post_init__(self):
        if self.strategy not in STRATEGIES:raise ValueError('未知红藤打法')
        if type(self.rounds)!=int or not 0<=self.rounds<=self.MAX_ROUNDS:
            raise ValueError(f'开局次数需为 0 至 {self.MAX_ROUNDS}')
        if type(self.budget)!=int or not 0<=self.budget<=300 or self.budget%5:
            raise ValueError('体力预算请填 5 至 300 的 5 的倍数')
        if type(self.shares)!=int or not 0<=self.shares<=6:
            raise ValueError('选择 0 至 6 份')
        if self.claim!=bool(self.budget or self.shares or self.until_empty) or (self.advice and self.claim):
            raise ValueError('领取设置与体力预算不一致')
        if self.shares and (self.budget or self.until_empty):raise ValueError('按份数领取时需指定开局次数，不能同时指定总预算')


# Purchases only use the temporary 秘密线索 shown at the card table.
COST={'三位之冠':4,'同心拉格':3,'五月拉格':3,'烟熏拉格':3,'双料拉格':3,
      '承继之冠':4,'赋权':3,'血亲之冠':4,'生息':2,'节俭':5,'偶数至上':6,
      '趋光':2,'长风之冠':5,'同谋':4,'三花拉格':3,
      '双射之冠':5,'饱和集':5,'首秀':5,'众者之冠':4,'流淌之冠':4,'四彩拉格':3,'琥珀拉格':3,'孤独拉格':3,
      '穷途之冠':7,'镜中之冠':5,'偶合之冠':9,'节律之冠':5,'完美拉格':3,
      '储君之冠':5,'安可':6,'公信之冠':6,
      '同盟':7,'挑剔':7,'同乐之冠':4,'金月之冠':8,'霜雪之冠':5,'血蔷之冠':5}
# These shop effects commute. Track confirmed purchases even before we have
# matching in-hand icons for the new informants.
SHOP_EFFECTS={'同盟':'alliance','挑剔':'extra_draw','同乐之冠':'flush_mult',
              '金月之冠':'gold_moon','霜雪之冠':'snow','血蔷之冠':'rose_bonus',
              '储君之冠':'heir','安可':'encore','公信之冠':'trust',
              '穷途之冠':'spare','镜中之冠':'two_pair_mult','偶合之冠':'even_mult','节律之冠':'rhythm',
              '双射之冠':'pair_mult','饱和集':'five_mult','首秀':'debut','众者之冠':'triple_mult','流淌之冠':'run_mult'}
SLOTS={'三位之冠','承继之冠','血亲之冠','节俭','偶数至上','长风之冠','同谋'}|set(SHOP_EFFECTS)
SEALS={'生息','趋光','赋权'}


ROUND_STAGES={
    'begin':'回合开始','interlude':'回合过场','win':'回合胜利','shop':'桌边服务',
    'table':'牌桌','rules':'牌型表','stamp_popup':'印章详情','stamp_target':'印章选牌',
    'final_choice':'末回合结算选择',
    'informant_popup':'知情者详情',
    'loss':'失败结算','lost_options':'失败奖励','victory':'通关统计','claim':'通关奖励','skip_pending':'跳过奖励确认',
}


def stamp_popup(g,name):
    return (match(g,name+'_use',.80,(827,228,1068,277)) and
            match(g,'use',.78,(970,248,1179,292)))


OVERLAYS=('informant_popup','stamp_popup','stamp_target')


def table_overlay(g):
    if not match(g,'hand8',.74):return ''
    names=('rose','moon','quill')
    if match(g,'stamp_back') and (stamp_symbol(g) or any(match(g,k+'_text',.87) for k in names)):
        return 'stamp_target'
    if match(g,'table') and match(g,'rules_icon',.75):
        if match(g,'sell',.84,(302,103,374,340)):return 'informant_popup'
        if any(stamp_popup(g,k) for k in names):return 'stamp_popup'
        if match(g,'sell',.82,(1030,205,1174,258)) and match(g,'use',.78,(970,248,1179,292)):
            return 'stamp_popup'
    return ''


SIDE_PAGES={
    'roam_item':('红藤名束详情',966,165),
    'roam_got':('红藤漫游已获得道具',640,660),
    'roam':('红藤漫游',1230,40),
}


@dataclass(frozen=True)
class ExchangeGuide:
    x:int
    y:int


def guide_frame(g):
    # The illustration can animate. Check the two tall gold rails, not its contents.
    return all(np.mean(g[202:400:3,x-6:x+6].max(axis=1)>150)>.86 for x in (347,933))


def exchange_guide(reader,img,g):
    if not guide_frame(g):return None
    title=reader.words(img,357,85,590,189,.83,2)
    if len(title)!=1:return None
    text,x,y=title[0]
    if text not in ('红藤秘弈-内幕交换','红藤秘弈－内幕交换','红藤秘弈—内幕交换'):return None
    if not (432<=x<=489 and 105<=y<=171):return None
    caption=''.join(t for t,_,_ in reader.words(img,353,445,925,554,.80,1.65))
    if '可以前往内幕交换' not in caption or '桌边服务' not in caption:return None
    labels=reader.words(img,555,590,724,706,.83,2.5)
    if len(labels)!=1:return None
    text,x,y=labels[0]
    if text!='确定' or not (628<=x<=652 and 619<=y<=687):return None
    if np.mean(g[y-12:y+13,x-77:x+77]>155)<.75:return None
    return ExchangeGuide(x,y)


def final_buttons(g):
    # Both buttons sit on the same row as the ordinary blank-area prompt.
    # This only identifies a candidate. Read the captions before clicking.
    for x in (466,813):
        button=g[634:659,x-80:x+80]
        if np.mean(button<75)<.68 or np.count_nonzero(button>170)<30:return False
    return True


def settlement_target(reader,img,g):
    if stage(g)!='final_choice':return None
    rounds=[fraction(t[2:]) for t,x,y in reader.words(img,198,313,402,420,.80,2.5)
            if t.startswith('回合') and 366<=y<=405]
    if len(rounds)!=1 or not rounds[0] or rounds[0][0]!=rounds[0][1]:return None
    labels=reader.words(img,333,604,945,691,.80,2.5)
    left=[(x,y) for t,x,y in labels if t=='结算' and 417<=x<=515 and 634<=y<=658]
    right=[(x,y) for t,x,y in labels if t=='红藤尽头' and 760<=x<=866 and 634<=y<=658]
    if len(left)==len(right)==1 and abs(left[0][1]-right[0][1])<=5:
        return left[0]


def stage(g,reader=None):
    if match(g,'loss'):
        if match(g,'loss_again') and match(g,'loss_reward') and match(g,'chest'):return 'lost_options'
        if match(g,'loss_info') and match(g,'loss_continue'):return 'loss'
        if loss_receipt(g):return 'loss_receipt'
        return ''
    if match(g,'success'):
        if match(g,'claim') and match(g,'chest'):return 'claim'
        if retry_page(g):return 'receipt' if match(g,'received') else 'skipped'
        if match(g,'win_info') and match(g,'loss_continue') and not any(
                match(g,k) for k in ('claim','chest','retry','leave','skip')):return 'victory'
        return ''
    if match(g,'begin') and match(g,'foe'):return 'begin'
    if match(g,'shop') and match(g,'next'):return 'shop'
    if match(g,'round') and match(g,'prize'):
        return 'final_choice' if final_buttons(g) else 'win'
    if match(g,'board') and match(g,'rules'):return 'rules'
    overlay=table_overlay(g)
    if overlay:return overlay
    if table(g):return 'table'
    if card_target(g,reader):return 'affairs'
    if travel_target(g,reader):return 'map'
    if character_page(g):return 'hero'
    if match(g,'game_title') and match(g,'difficulty') and match(g,'start'):return 'start'
    if match(g,'desk') and match(g,'blanks'):return 'interlude'
    if match(g,'roam_title') and match(g,'roam_label') and match(g,'roam_back'):return 'roam'
    if match(g,'vine_item') and match(g,'item_label') and match(g,'item_back'):return 'roam_item'
    if match(g,'roam_got') and match(g,'roam_card') and match(g,'roam_close'):return 'roam_got'
    if match(g,'loading_title') and match(g,'loading_corner',.68):return 'loading'
    return ''

def retry_page(g):
    # 重新挑战 and 领取 occupy the same coordinates on different panels.
    return (match(g,'success') and match(g,'retry') and match(g,'leave')
            and not match(g,'claim') and not match(g,'skip') and not match(g,'chest'))


def loss_receipt(g):
    return (match(g,'loss') and match(g,'received') and
            not any(match(g,k) for k in ('chest','loss_reward','claim','loss_continue')))


def skip_dialog(text):
    question=''.join(t for t,_,y in text if y<405)
    if '奖励' not in question or not any(t in question for t in ('放弃','跳过')):
        return None
    if any(t in question for t in ('购买','消耗','花费','确认领取','是否领取','支付','兑换')):
        return None
    choices=[(x,y) for t,x,y in text if t in ('确定','确认','跳过','放弃领取')
             and 425<=y<=534 and 480<=x<=924]
    if len(choices)==1:return ('skip',*choices[0])


def same_round_prompt(before,after):
    # The blank-area prompt stays in place while the round banner fades in.
    old,new=stage(before),stage(after)
    if old not in ('interlude','begin','win'):return False
    if new==old:return True
    return (old=='interlude' and new in ('begin','win') and
            match(before,'blanks') and match(after,'blanks') and match(after,'desk'))


SUBMIT_POINTS={'play':(817,462),'discard':(461,462)}
SUBMIT_PIXELS={(2*x,2*y):action for action,(x,y) in SUBMIT_POINTS.items()}


def check_table_button(before,after,action):
    """A gold shimmer changes the fill while the lettering stays fixed."""
    from vine_vision import corr
    label='出牌' if action=='play' else '弃牌'
    if not all(match(g,action,.73) for g in (before,after)):
        return label+'按钮未核实',True
    x,_=SUBMIT_POINTS[action]
    # Compare the remaining count apart from the static button lettering.
    # Both images must have real text, not two matching blank regions.
    for title,region in ((label+'次数',np.s_[455:468,x+10:x+21]),
                         ('回合',np.s_[49:65,1094:1155]),
                         ('牌型预览',np.s_[65:83,590:693])):
        a,b=before[region],after[region]
        if min(a.std(),b.std())<12 or corr(b,a)<.94:
            return title+'变化或未核实',True
    return '',False


def delayed_click_check(a,b,pixel):
    """Return an explanation and whether a fresh frame can resolve uncertainty."""
    ga,gb=gray(a),gray(b)
    page=stage(ga) or entrance(ga)
    now=stage(gb) or entrance(gb)
    if pixel==(1280,1292) and page in ('interlude','begin','win') and same_round_prompt(ga,gb):
        return '',False
    if page!=now:
        if not now:return '暂时未识别到原页面',True
        return f'页面变化（{page or "未知"} → {now}）',False
    action=SUBMIT_PIXELS.get(pixel)
    if action and page!='table':return '未核实提交前牌桌',False
    if not page and guide_frame(ga):
        if not (1256<=pixel[0]<=1304 and 1238<=pixel[1]<=1374):
            return '教学页只能关闭提示',False
        title=np.s_[99:174,363:560]
        if not guide_frame(gb) or np.mean(cv2.absdiff(ga[title],gb[title])>40)>.03:
            return '内幕交换教学页已变化',False
    if page=='final_choice':
        if not (834<=pixel[0]<=1030 and 1268<=pixel[1]<=1316):
            return '末回合只能选择左侧结算',False
        if cv2.absdiff(ga[632:661,760:866],gb[632:661,760:866]).mean()>=14:
            return '末回合选项变化',True
    if page=='stamp_target' and pixel==(1610,1320):
        symbol=stamp_symbol(ga)
        if not symbol or stamp_symbol(gb)!=symbol:return '印章类型变化或未核实',True
        cards,picks=stamp_cards(a,ga)
        if not cards or not picks or stamp_cards(b,gb)!=(cards,picks):return '印章目标牌变化',True
        if not match(ga,'stamp_confirm') or not match(gb,'stamp_confirm'):return '印章确认按钮变化',True
        return '',False
    if pixel==(1604,1292) and page=='shop':
        return ('',False) if same_shop_next(ga,gb) else ('桌边商品或下一回合按钮未核实',True)
    if pixel==(2236,1320) and page=='start':
        return ('',False) if same_start_target(ga,gb) else ('角色或关卡未核实',True)
    x,y=pixel[0]//2,pixel[1]//2
    if page=='table':
        picked=lifted(ga)
        if picked!=lifted(gb):return '选牌状态变化',False
        original=read_hand(a,allow_selected=True)
        if not original:return '原手牌不完整',False
        cards=read_hand(b,allow_selected=True)
        if not cards:return '未重新读齐八张手牌',True
        if original!=cards:return '手牌变化',False
        if action:
            if not picked:return '没有选中的牌',False
            return check_table_button(ga,gb,action)
        # A hover animates the card under the pointer. Match the actual hand
        # and the lift state of the intended slot instead of its artwork.
        for j,left in enumerate(positions()):
            if (x,y)==(left+36,557 if j in picked else 588):
                return '',False
    crop=(slice(max(0,y-18),y+18),slice(max(0,x-45),x+45))
    if cv2.absdiff(ga[crop],gb[crop]).mean()>=14:return '点击位置画面变化',True
    return '',False


def same_shop_next(before,after):
    from vine_vision import corr
    if stage(before)!='shop' or stage(after)!='shop':return False
    # Ignore the gold gradient on Next only. Check its lettering, balance
    # and the four offer slots independently while the cursor was busy.
    for x,y,r,b in ((237,29,271,55),(770,635,838,655)):
        a=before[y:b,x:r]
        if a.std()<8 or corr(after[y:b,x:r],a)<.94:return False
    for x in (295,655):
        for y in (189,338):
            tile=np.s_[y:y+128,x:x+97]
            if np.mean(cv2.absdiff(before[tile],after[tile])>34)>.035:return False
    return True


def same_start_target(before,after):
    """The gold glint animates even while the same Start button is idle."""
    from vine_vision import corr
    level=selected_difficulty(before)
    if level is None or selected_difficulty(after)!=level:return False
    count=cleared(before)
    if count is None or cleared(after)!=count or locked(before,level) or locked(after,level):return False
    # Both frames already match the start button. Recheck character and stage title.
    return all(before[y:b,x:r].std()>8 and corr(after[y:b,x:r],before[y:b,x:r])>.88
               for x,y,r,b in ((210,470,474,612),(966,65,1190,114)))


def selected_difficulty(g):
    if stage(g)!='start':return None
    found=[i for i in range(8) if match(g,'edge',.76,
           (26,round(119+73.5*i),70,round(160+73.5*i)))]
    return found[0] if len(found)==1 else None


def bill(v,img,failed=False):
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    # Loss has three buttons, placing the fee and claim 64 px farther right.
    dx=64 if failed else 0
    if stage(g)!=('lost_options' if failed else 'claim'):return None
    if not match(g,'fee',.75,(760+dx,610,836+dx,642)):return None
    pair=fraction(digits(v,img,(585,388,692,415)))
    money=balance(v,img)
    if not pair or money is None:return None
    n,limit=pair
    if not 1<=n<=limit<=6:return None
    if digits(v,img,(590,481,689,505))!=str(n*5000):return None
    # The single digit 5 often disappears from the OCR detector.
    from vine_vision import BANK,corr
    scores=sorted(((corr(g[612:638,793+dx:856+dx],BANK['cost'+str(k)]),k) for k in range(1,7)),reverse=True)
    if scores[0][1]!=n or scores[0][0]<.86 or scores[0][0]-scores[1][0]<.018:return None
    if n>1 and digits(v,img,(830+dx,612,868+dx,640))!=str(n*5):return None
    return n,limit,money


LAGERS={'族中秘闻':'完美拉格','同族':'同心拉格','三二互证':'烟熏拉格','四家族':'四彩拉格',
        '连环':'五月拉格','三方':'三花拉格','双发':'双料拉格','成对':'琥珀拉格','散证':'孤独拉格'}
CLASSIC_SHOP=('公信之冠','同谋','节俭','偶数至上','首秀','储君之冠','安可','双射之冠','流淌之冠','众者之冠','饱和集',
                 '穷途之冠','偶合之冠','镜中之冠','节律之冠','长风之冠','血亲之冠','三位之冠','承继之冠',
                 '同心拉格','五月拉格','烟熏拉格','双料拉格','三花拉格','赋权','生息','趋光',
                 '琥珀拉格','四彩拉格','孤独拉格','完美拉格')


def shop_order(strategy,played):
    if strategy=='classic':return CLASSIC_SHOP
    common=[LAGERS[name] for name,_ in played.most_common(2) if name in LAGERS]
    focus=['同盟','同乐之冠','血亲之冠','同心拉格']
    scoring=['公信之冠','同谋','节俭','穷途之冠','储君之冠']
    color=['金月之冠','长风之冠','霜雪之冠','血蔷之冠']
    if strategy=='flush':
        priority=focus+['挑剔','完美拉格']+scoring+color+common+['生息','趋光']
    else:
        priority=['同盟']+scoring+common+focus+['挑剔','烟熏拉格','完美拉格']+color
    return tuple(dict.fromkeys(priority+list(CLASSIC_SHOP)))


def shop_pick(v,img,bought,order=CLASSIC_SHOP):
    cash=shop_funds(v,img)
    if not cash:return None
    options=store_offers(v,img)
    # Do not replace or sell an existing informant or refresh a store.
    for name in order:
        for title,cost,x,y in options:
            if title!=name or cost!=COST[name] or cash<cost or name in bought:continue
            if name in SLOTS|SEALS:
                box=(148,136,289,173) if name in SLOTS else (1000,266,1162,307)
                marker='知情者' if name in SLOTS else '火漆印章'
                cap=5 if name in SLOTS else 2
                text=''.join(t for t,_,_ in v.words(img,*box,.78,3))
                if name in SLOTS and '偶合之冠' in bought and text.endswith('/6'):cap=6
                if text not in [marker+str(j)+'/'+str(cap) for j in range(cap)]:continue
            return name,x,y,cash
    return None


def gray(a):
    return cv2.cvtColor(a,cv2.COLOR_BGR2GRAY)


def require(ok,reason):
    if not ok:raise core.BotError(reason)


RECHECK_DELAY=3.5
RECHECK_NOTE='识别复核 · 等待 3.5 秒，画面稳定后自动继续'
RESUME_NOTE='识别复核 · 连续两帧已核实，继续当前步骤'


class FrameTimeout(core.BotError):
    """No stable match, distinct from a stop request or an input failure."""


class ResumablePageChange(core.BotError):
    """A click was blocked because an accidental touch changed the page.

    Vine's state loop can re-read the new screen and continue. No click was
    sent by this attempt, so it is safe to resume from the recognized page.
    """


class Vine:
    def __init__(self,bridge,report,options,reader):
        self.b=bridge
        self.report=report
        self.b.vine_report=report
        self.skipped_seals=set()
        self.exchange_closed=False
        self.opt=options
        if options.cursor_sync and not options.advice:self.b.cursor_sync=True
        self.v=reader
        self.done=self.spent=self.started=0
        self.rhythm_runs=0
        self.upgrades=0
        self.seen=set()
        self.played=Counter()
        self.current_level=None
        self.difficulty=None
        self.owned=set()
        self.marks={}
        self.last_play=None

    def pause(self,t):
        if self.b.stop.wait(t):raise core.AbortRequested('已停止红藤秘弈')

    def sample(self):
        raw=self.b.raw()
        require(raw.shape[1]>=1280,'红藤秘弈需要至少 1280 × 720')
        return color720(raw)

    def poll(self,probe,timeout,stable):
        end=time.monotonic()+timeout
        last=None
        hits=0
        missing=False
        extended=False
        while True:
            now=time.monotonic()
            # A WGC + HDR fallback can spend 3 s obtaining just one frame.
            # Finish an interrupted read or a pending match, never replay input.
            if now>=end:
                if now>=end+6 or not (missing or hits):break
                if not extended:
                    self.report('识别复核 · 等待采集恢复并核对连续画面')
                    extended=True
            self.pause(.075)
            try:a=self.sample()
            except (StaleFrame,CaptureUnavailable):
                hits=0
                missing=True
                continue
            missing=False
            result=probe(a,gray(a))
            if extended and hits and result!=last:break
            hits=hits+1 if result and result==last else int(bool(result))
            if hits>=stable:return result,a
            last=result
        return None

    def wait(self,probe,reason,timeout=5,stable=2):
        # This one-time tutorial can interrupt entry, settlement or level selection.
        # Resume the same wait after dismissal without replaying its preceding action.
        if not self.opt.advice and not self.exchange_closed:
            def observe(a,g):
                return probe(a,g) or exchange_guide(self.v,a,g)
            found=self.wait_stable(observe,reason,timeout,stable)
            guide=found[0]
            if not isinstance(guide,ExchangeGuide):return found
            self.report('关闭「红藤秘弈-内幕交换」教学提示，继续当前步骤')
            self.exchange_closed=True
            self.click(guide.x,guide.y,.45)
        return self.wait_stable(probe,reason,timeout,stable)

    def wait_stable(self,probe,reason,timeout,stable):
        found=self.poll(probe,timeout,stable)
        if found:return found
        # Repeat only the read, never the action that led here. Discard all
        # earlier hits. F8, invalid windows and spending guards still abort.
        self.report(RECHECK_NOTE)
        self.pause(RECHECK_DELAY)
        found=self.poll(probe,3,max(2,stable))
        if not found:raise FrameTimeout(reason)
        self.report(RESUME_NOTE)
        return found

    def click(self,x,y,delay=.19):
        click720(self.b,x,y)
        self.pause(delay)

    def approach(self):
        def position(a,g):
            if stage(g) in ('hero','start'):return 'entered'
            return marker(g)

        walk=Approach(stall_limit=5)
        while True:
            state,img=self.wait(position,'未确认红藤秘弈牌桌标记或 F 提示，请面向牌桌重试',
                                45 if not walk.steps else 4)
            if state=='entered':return
            if state=='close':
                self.report('已靠近红藤秘弈牌桌 · 按 F 进入')
                activate_entry('F 红藤秘弈',True,lambda:marker(gray(self.sample()))=='close',
                               lambda _:self.b.interact('F'),self.pause,self.report)
                self.wait(lambda a,g:stage(g) in ('hero','start'),
                          '未进入角色或关卡页，请走近牌桌后重试',12)
                return
            if not walk.advance(table_position(gray(img))):
                raise core.BotError('未出现 F 红藤秘弈提示，已停止前进')
            self.report(f'正在走向牌桌 · 第 {walk.steps} 步')
            self.b.interact('near')
            self.pause(.35)

    def same_difficulty(self,state):
        if state=='hero':
            require(stage(gray(self.sample()))=='hero','未确认红蔷薇入口')
            self.click(1107,632,.5)
        def here(a,g):
            current=selected_difficulty(g)
            if current is None or cleared(g) is None or locked(g,current):return
            who=actor(self.v,a,g,False)
            if not who or (self.current_level and who!=self.current_level[0]):return
            if self.difficulty is not None and locked(g,self.difficulty):return
            return who,current
        (who,current),_=self.wait(here,'未识别原角色和所选难度')
        if self.difficulty is None:
            # A mid-round start has no earlier level screen to restore.
            self.difficulty=current
            self.current_level=(who,current)
            self.report(f'沿用游戏当前选中关卡 · 角色 {who:02d} · 第 {current+1}/8 关')
        if current!=self.difficulty:
            self.click(106,round(120+73.5*self.difficulty),.4)
        self.wait(lambda a,g:here(a,g)==(who,self.difficulty),'未能恢复本局难度，未开局')
        self.click(1118,660,.5)

    def settlement(self,failed=False):
        opt=self.opt
        require(not failed or opt.auto_shares,'未开启自动领奖，不领取失败奖励')
        if not opt.claim:
            def skip(a,g):
                return stage(g)=='claim' and match(g,'skip')
            self.wait(skip,'未确认跳过按钮，未领取')
            self.click(468,659,.35)
            self.report('已选择跳过体力奖励')
            return
        old=None
        cap=None if opt.until_empty else opt.budget or opt.rounds*opt.shares*5
        def read(a):return bill(self.v,a,failed) if failed else bill(self.v,a)
        def probe(a,g):
            current=read(a)
            # A disabled claim button may hide the fee or the share selector.
            if current is None and opt.until_empty and stage(g)==('lost_options' if failed else 'claim'):
                money=balance(self.v,a)
                if money is not None and money<5:return 0,0,money
            return current
        for _ in range(6):
            current,img=self.wait(probe,'未核对到份数、费用、奖励和余额，未领取')
            n,limit,money=current
            if opt.until_empty and money<5:return money
            if old:
                expected=old[0]+(1 if old[0]<desired else -1)
                require(current==(expected,*old[1:]),'份数或余额未按预期变化，未领取')
            else:
                available=money if cap is None else min(money,cap-self.spent)
                desired=min(limit,available//5) if opt.auto_shares else opt.shares
                require(1<=desired<=limit and money>=desired*5,'份数上限或空闲行程不足，未领取')
            if n==desired:break
            more=n<desired
            require(match(gray(img),'more' if more else 'less',.74),'未确认加减按钮，未领取')
            require(read(self.sample())==current,'账单变化，未调节份数')
            self.click(753 if more else 530,350,.27)
            old=current
        require(n==desired and (cap is None or self.spent+n*5<=cap),'超过本次领取上限')
        require(read(self.sample())==current,'账单变化，未领取')
        self.report(f'核对完成 · {n} 份 · 消耗 {n*5} 点 · {n*5000:,} 银币')
        # The cursor may wait for the user to finish moving. If delayed, check
        # the entire bill again in the bridge, not just the button graphic.
        self.b.payment_check=lambda frame:read(frame)==current
        try:self.click(872 if failed else 808,659,.4)
        finally:self.b.payment_check=None
        def paid(a,g):
            return ((loss_receipt(g) if failed else stage(g)=='receipt') and balance(self.v,a)==money-n*5 and
                    any(t==str(n*5000) for t,_,_ in self.v.words(a,340,382,935,425,.76,3)))
        self.wait(paid,'已点击领取，未确认到账。请手动核对，不会重复领取',12)
        self.spent+=5*n
        spend=str(self.spent) if cap is None else f'{self.spent}/{cap}'
        self.report(f'已核对到账 · 累计消耗 {spend} 点 · 剩余 {money-n*5} 点')
        return money-n*5

    def set_selection(self,cards,chosen,goal):
        # Only ordinary card toggles can be retried. Identify all eight
        # faces and lifted slots, independent of hover and scenery animation.
        require(len(cards)==8 and len(set(goal))==len(goal) and all(0<=i<8 for i in goal),
                '未核实八张手牌或目标牌位，未选牌')
        def selection(a,g):
            if stage(g)=='table' and read_hand(a,allow_selected=True)==cards:
                return lifted(g)
        _,img=self.wait(lambda a,g:selection(a,g)==chosen,'手牌或选牌与计划不符，未操作',3)
        removals=[j for j in reversed(chosen) if j not in goal]
        additions=[j for j in goal if j not in chosen]
        for j in removals+additions:
            remove=j in chosen
            target=tuple(i for i in chosen if i!=j) if remove else tuple(sorted((*chosen,j)))
            action='取消选择' if remove else '选中'
            def result(a,g):
                seen=selection(a,g)
                if seen==target:return 'done'
                if seen==chosen and time.monotonic()>=retry_at:return 'missed'
            def already_done(a):
                return selection(a,gray(a))==target
            for attempt in range(3):
                if attempt:
                    self.report(f'选牌复核 · 第 {j+1} 张未{action}，手牌和选中位置未变，准备补点 {attempt}/2')
                self.b.card_retry=already_done if attempt else None
                try:self.click(positions()[j]+36,557 if remove else 588,.23)
                finally:self.b.card_retry=None
                # A delayed success is valid throughout the wait. Only two
                # stable reads of the original state after the grace period
                # permit another toggle. Unknown and changed hands never do.
                retry_at=time.monotonic()+1.45
                status,img=self.wait(result,f'第 {j+1} 张{action}后未核对到原手牌或预期选择，未继续',4)
                if status=='done':break
            else:
                raise core.BotError(f'第 {j+1} 张未能{action}，补点两次仍无响应，未提交')
            chosen=target
        return img

    def select_stamp(self,name,cards,idx):
        chosen=()
        def selected(a,g):
            if stamp_symbol(g)!=name or stamp_cards(a,g)!=(cards,chosen):return False
            if chosen and len(chosen)<len(idx):return True
            if chosen and not match(g,'stamp_confirm'):return False
            return stamp_caption(self.v,a,g,name)
        self.wait(selected,'未核实印章选择页和目标牌，未确认')
        for j in idx:
            self.click(positions()[j]+36,557,.23)
            chosen=tuple(sorted((*chosen,j)))
            self.wait(selected,'印章目标未确认',2)

    def recover_stamp(self,name,cards):
        """Only before confirmation. Never toggle a target or use a seal twice."""
        def original(a,g):
            if stage(g)=='table' and read_hand(a)==cards:
                return counters(self.v,a)
        def location(a,g):
            if stamp_symbol(g)==name:return 'cancel'
            if stage(g)=='stamp_popup' and stamp_popup(g,name):return 'dismiss'
            if stage(g)=='table' and read_hand(a)==cards:return 'table'
        found=self.poll(location,3,2)
        if not found:return False
        if found[0]=='cancel':self.click(471,659,.35)
        elif found[0]=='dismiss':self.click(700,347,.35)
        settled=self.poll(original,5,2)
        if not settled or settled[0][0]!=self.round:return False
        self.skipped_seals.add(name)
        self.report('印章复核 · 未提交，已核实原手牌，本回合跳过该印章继续出牌')
        return True

    def stamp(self,name,x,choice,cards):
        self.click(x,177)
        try:
            self.wait(lambda a,g:stamp_popup(g,name),'未确认印章名称或使用按钮')
            self.click(x,268,.34)
            self.select_stamp(name,cards,choice.picks)
        except FrameTimeout as exc:
            self.report(f'印章复核 · {exc}，正在核对能否安全返回牌桌')
            if self.recover_stamp(name,cards):return
            raise
        # After this click only verify the result, never retry the action.
        self.click(805,660,.45)
        self.confirm_stamp(name,cards,choice.picks)

    def confirm_stamp(self,name,cards,picks):
        # The tray can still contain a second copy of the same seal. Verify
        # the effect on the target cards before crediting any bonus.
        targets={mark_key(cards,j) for j in picks}
        suit={'moon':'Y','rose':'R'}.get(name)
        expected=sorted(c[0]+suit if suit and j in picks else c for j,c in enumerate(cards))
        def applied(a,g):
            if stage(g)!='table':return
            hand=read_hand(a)
            if not hand or sorted(hand)!=expected:return
            if name=='quill':
                if any(isinstance(k,int) for k in targets) and hand!=cards:return
                if not targets.issubset(quill_marks(g,hand)):return
            return hand
        try:
            self.wait(applied,'未确认印章生效后的手牌，未出牌',2)
        except FrameTimeout:
            # The use was submitted once. If the original table is stable
            # again, replan without this seal for the rest of the round.
            def original(a,g):
                if stage(g)=='table' and read_hand(a)==cards:
                    return counters(self.v,a)
            stable=self.poll(original,3,2)
            if not stable or stable[0][0]!=self.round:raise
            self.skipped_seals.add(name)
            self.report('印章复核 · 已回到原牌桌，本回合跳过该印章，按当前手牌继续')
            return
        if name=='quill':
            self.marks.update(dict.fromkeys(targets,name))
        self.report('印章复核 · 已核实目标牌，按当前手牌继续')

    def shop(self,img):
        if self.opt.shop:
            order=shop_order(self.opt.strategy,self.played)
            purchased=set()
            for _ in range(4):
                offer=shop_pick(self.v,img,purchased|self.owned,order)
                if not offer:break
                name,x,y,cash=offer
                current=self.sample()
                if stage(gray(current))!='shop' or offer!=shop_pick(self.v,current,purchased|self.owned,order):
                    self.report('桌边服务 · 商品或余额变化，跳过本轮剩余购买')
                    break
                expected=cash-COST[name]
                self.report(f'桌边服务 · 购买{name} · 秘密线索 {cash} → {expected}')
                self.click(x,y,.65)
                observed=None
                def updated(a,g):
                    nonlocal observed
                    if stage(g)!='shop':return
                    observed=shop_funds(self.v,a)
                    if observed==expected:return 'balance'
                    if shop_slot_empty(self.v,a,x,y):return 'empty'
                try:
                    result,img=self.wait(updated,'未核实桌边商品或余额',8)
                except FrameTimeout:
                    amount='未读到' if observed is None else str(observed)
                    self.report(f'桌边服务 · {name}未确认，余额{amount}，不补点，跳过本轮剩余购买')
                    break
                purchased.add(name)
                if name in SLOTS:self.owned.add(name)
                if name not in SLOTS|SEALS:self.read_levels=True
                if name.endswith('拉格'):self.upgrades+=1
                if result=='empty':
                    self.report(f'桌边服务 · {name}所在商品位已空，余额未核实，跳过本轮剩余购买')
                    break
                self.report(f'桌边服务 · 已核实{name}扣款，剩余 {expected} 条秘密线索')
        # Only the recognized shop has a Next button. If the game has moved
        # on, give control back to the round loop without another click.
        def destination(a,g):
            page=stage(g)
            return page if page in ('shop','begin','table') else None
        page,_=self.wait(destination,'未确认桌边下一回合按钮或新牌局，未点击',8)
        if page=='shop':self.click(802,646,.5)

    def clear_selection(self,img):
        cards=read_hand(img,allow_selected=True)
        picked=lifted(gray(img))
        require(cards and picked,'未确认选牌，未操作')
        self.report(f'已选 {len(picked)} 张 · 取消选择后重新计算')
        return self.set_selection(cards,picked,())

    def play(self,img):
        cards=read_hand(img,allow_selected=self.opt.advice)
        require(cards,'未读到完整的 8 张手牌')
        g=gray(img)
        nums=counters(self.v,img)
        if not nums and not self.opt.advice:
            # The last eight cards can stay visible while scores animate, even
            # after there are no plays left. Let the next panel take over.
            def actionable(a,g):
                page=stage(g)
                if page and page!='table':return 'transition'
                if page=='table' and read_hand(a):return counters(self.v,a)
            nums,img=self.wait(actionable,'未能核对回合、弃牌次数或双方分数',8)
            if nums=='transition':return
            cards=read_hand(img)
            g=gray(img)
        require(nums,'未能核对回合、弃牌次数或双方分数')
        current,ours,target,discards,plays,total=nums
        if current!=self.round:
            self.skipped_seals.clear()
            self.seen.clear()
            self.round=current
            self.last_play=None
        if self.read_levels:
            require(not self.opt.advice and match(g,'rules_icon',.75),'未确认牌型按钮')
            check=self.sample()
            require(stage(gray(check))=='table' and read_hand(check)==cards,'读取牌型前画面变化，未点击')
            self.click(96,38,.32)
            _,panel=self.wait(lambda a,g:stage(g)=='rules','未确认牌型表，已停止')
            self.levels=levels(self.v,panel)
            require(stage(gray(self.sample()))=='rules','牌型表已关闭，未点击')
            self.read_levels=False
            self.click(639,647,.32)
            return
        # Re-read the frontmost HUD after OCR. Never click into a changed hand.
        order=informants(g)
        # Slot-specific marks never carry over to a different deal.
        self.marks={k:v for k,v in self.marks.items() if isinstance(k,str) and cards.count(k)<2}
        self.marks.update(quill_marks(g,cards))
        effects=list(order)
        for title,key in SHOP_EFFECTS.items():
            if title in self.owned and key not in effects:
                if 'unknown' in effects:effects[effects.index('unknown')]=key
                elif len(effects)<5+int('偶合之冠' in self.owned):effects.append(key)
        rules=Rules(self.levels,tuple(effects),discards,self.marks,
                    rhythm_runs=self.rhythm_runs,upgrades=self.upgrades)
        seals=stamps(g)
        available=seals.keys()-self.skipped_seals
        self.seen.update(cards)
        key,move=plan(cards,rules,target-ours,plays,discards,available,
                      strategy=self.opt.strategy,seen=self.seen)
        label={'rose':'生息转红','moon':'趋光转黄','quill':'赋权'}.get(key,move.name)
        self.report(f'回合 {current}/{total} · {ours}/{target} · {label} {move.text(cards)}'+
                    (f' · 预计 {move.score:,}' if move.score else '')+
                    (f' · {move.reason}' if move.reason else ''))
        if self.opt.advice:return
        if self.last_play==(nums,cards):
            def advanced(a,g):
                page=stage(g)
                if page and page!='table':return page
                hand=read_hand(a) if page=='table' else ()
                if hand and hand!=cards:return hand
            self.wait(advanced,'提交后未核实新手牌，不重复出牌',0)
            return
        def same(a,g):
            return read_hand(a)==cards and informants(g)==order and stamps(g)==seals
        self.wait(same,'手牌或知情者变化，已暂停',2)
        if key:
            self.report(f'印章复核 · 第 {current} 回合，准备使用{label}，目标 {move.text(cards)}')
            self.stamp(key,seals[key],move,cards)
            return
        chosen=self.set_selection(cards,(),move.picks)
        discard=move.name=='弃牌'
        action='discard' if discard else 'play'
        if discard:require(discards>0,'无弃牌次数')
        def ready_to_submit(a,g):
            return (stage(g)=='table' and lifted(g)==move.picks and match(g,action,.73)
                    and read_hand(a,allow_selected=True)==cards)
        if not discard and preview(self.v,chosen)!=move.name:
            self.wait(lambda a,g:ready_to_submit(a,g) and preview(self.v,a)==move.name,
                      '游戏预览与计算牌型不一致，未出牌',0)
        self.wait(ready_to_submit,'手牌、选中状态或按钮已变化，未提交',2)
        self.last_play=nums,cards
        self.click(*SUBMIT_POINTS[action],delay=1.25 if discard else 1.0)
        if not discard:self.played[move.name]+=1
        # Only a submitted run counts. The bonus persists across rounds of this game.
        if 'rhythm' in effects and move.name in ('连环','族中秘闻'):
            self.rhythm_runs+=1

    def after_result(self,again,*,settled=False):
        # Advancing requires a verified return to selection. Repeating can
        # use the result screen's retry button, which preserves the difficulty.
        advance=again and self.opt.advance
        if not self.opt.claim and not settled:
            def after_skip(a,g):
                s=stage(g)
                if s in ('start','hero','begin'):return s
                if s=='claim':return None
                if retry_page(g):return 'receipt'
                return skip_dialog(self.v.words(a,320,188,966,554,.81,2))
            state,_=self.wait(after_skip,'已点跳过，未确认跳过结果，未消耗体力',9)
            if isinstance(state,tuple):
                current=self.sample()
                require(after_skip(current,gray(current))==state,'跳过确认界面已变化，未继续')
                self.click(*state[1:],.4)
                state,_=self.wait(after_skip,'跳过后未找到重试入口，未自动继续',9)
            if state!='receipt':
                if advance:
                    require(state in ('start','hero'),'未返回关卡选择，不能逐关挑战')
                    return start_next(self,state,stage,selected_difficulty)
                if not again and state in ('start','hero'):return
                if again and state=='begin':return
                if again and state in ('start','hero'):
                    self.same_difficulty(state)
                    return
                raise core.BotError('当前难度的重新挑战按钮未出现，已停止')
        g=gray(self.sample())
        require(retry_page(g),'结算页已变化，未重试')
        if advance:
            self.click(467,659,.55)
            screen,_=self.wait(lambda a,g:stage(g) if stage(g) in ('hero','start') else None,
                               '未返回角色或关卡选择页',15)
            return start_next(self,screen,stage,selected_difficulty)
        if again:
            self.report('重新挑战 · 沿用本局难度')
            self.click(810,659,.5)
        else:self.click(467,659,.35)

    def defeat_options(self,state):
        if state=='loss':
            self.wait(lambda a,g:stage(g)=='loss','失败结算已改变，未点击')
            self.click(640,666,.45)
        self.wait(lambda a,g:stage(g)=='lost_options','未确认失败结算页，未继续',8)

    def retry_defeat(self,paid):
        g=gray(self.sample())
        if paid:
            require(loss_receipt(g),'失败领奖页已变化，未重试')
            # A post-payment page can use the two-button layout.
            if match(g,'retry') and match(g,'leave'):x=810
            elif match(g,'loss_again'):x=649
            else:raise core.BotError('已领取，未核实失败页的重新挑战按钮，停止重试')
        else:
            require(stage(g)=='lost_options','失败结算页已变化，未重试')
            x=649
        self.report('失败后重试原关卡 · '+('已领取奖励' if paid else '跳过体力奖励'))
        self.click(x,660,.65)

    def budget_stop(self,money):
        if not self.opt.until_empty and self.spent>=self.opt.budget:return '已用完体力预算'
        if money<5:return f'空闲行程剩余 {money} 点，不足 5 点，已暂停'
        return ''

    def summary(self,reason):
        count=str(self.started) if self.opt.auto_shares else f'{self.started}/{self.opt.max_starts}'
        spend=f'{self.spent}/{self.opt.budget}' if self.opt.budget and not self.opt.until_empty else str(self.spent)
        return (f'{reason} · 已开局 {count} 次 · 通关 {self.done} 次'
                f' · 消耗 {spend} 点空闲行程')

    def pending_skip(self,a,g):
        # At startup a generic confirmation from a different activity must
        # never be accepted. Require the Red Vine result behind the dimmer.
        from vine_vision import BANK,corr
        for label in ('success','skip','claim'):
            t=BANK[label]
            x,y=BANK['xy_'+label]
            h,w=t.shape
            if corr(g[y-4:y+h+4,x-4:x+w+4],t)<.78:return False
        return bool(skip_dialog(self.v.words(a,320,188,966,554,.81,2)))

    def resume_result(self,state,img):
        if state=='loss_receipt' and not self.opt.retry_loss:
            return '上局失败，未开启重试'
        if self.opt.auto_shares:
            money=balance(self.v,img)
            require(money is not None,'未核实空闲行程余额，未开局')
            reason=self.budget_stop(money)
            if reason:return reason
        self.report('已识别上局结算 · 不重复领取，从下一局开始计数')
        if state=='loss_receipt':
            self.retry_defeat(True)
        elif self.after_result(True,settled=True) is False:
            return '没有后续已解锁角色'

    def run(self):
        limit=self.opt.max_starts
        # Balance mode renews the time and operation limits only on a new round.
        steps=(limit or 1)*230
        self.b.deadline=time.monotonic()+(limit or 1)*1200
        self.owned=set()
        self.levels={}
        self.marks={}
        self.read_levels=False
        self.round=0
        self.last_play=None
        last=''
        entry=True
        playing=False
        settling_final=False
        nav={'hero':(1107,632),'start':(1118,660)}
        dismissed=set()
        while steps>0:
            steps-=1
            def ready(a,g):
                s=stage(g,self.v) if entry and not last else stage(g)
                if s=='loading' and (last or not entry):return ''
                if entry and not last and not s:
                    s=entrance(g,self.v)
                    if not s and not self.opt.advice and self.pending_skip(a,g):s='skip_pending'
                if s=='table':
                    resume=entry or last=='rules' or last in OVERLAYS
                    if not read_hand(a,allow_selected=resume):return ''
                if settling_final and s not in ('victory','claim','start','hero'):return ''
                if last=='retry' and s in ('final_choice','victory','claim'):raise core.BotError('未进入新牌局，禁止重复结算')
                if last=='retry' and s in ('loss','lost_options','receipt','skipped','loss_receipt'):return ''
                if s==last and s!='table':return ''
                return s
            reason=('未识别红藤进度，请关闭其他弹窗，等待游戏画面稳定后重试' if entry and not last
                    else '等待画面超时，请确认八张手牌、当前难度或结算界面')
            if settling_final:reason='已点结算，未等到通关统计、奖励或选关页，不重复点击'
            timeout=45 if last in ('map','start','retry','loading') else 30 if settling_final or last=='table' else 15
            s,img=self.wait(ready,reason,timeout)
            try:
                if self.opt.advice and s!='table':return '请在牌桌发完 8 张牌后使用提示'
                if s=='loading':
                    self.report('正在加载红藤秘弈 · 等待牌局画面')
                    last=s
                    continue
                if s in SIDE_PAGES:
                    require(entry and s not in dismissed,'未能关闭红藤漫游页面，未重复点击')
                    label,x,y=SIDE_PAGES[s]
                    self.report(f'关闭{label} · 返回角色选择')
                    require(stage(gray(self.sample()))==s,'红藤漫游页面已变化，未点击')
                    self.click(x,y,.45)
                    dismissed.add(s)
                    last=s
                    continue
                if s in PATH or s=='venue':
                    require(entry and not last,'已离开本次牌局，不会重新进场')
                    if not self.opt.auto_enter:
                        return '自动进入牌桌已关闭，请从角色、关卡或牌桌开始'
                    reach_table(self,s)
                    last='venue'
                    continue
                returned=settling_final and s in ('start','hero')
                if returned:
                    self.done+=1
                    self.report('结算已返回选关，未操作体力奖励')
                    if limit is not None and self.started>=limit:return self.summary('已达到开局次数')
                if self.opt.auto_shares and s in ('start','hero'):
                    money=balance(self.v,img,menu=True)
                    require(money is not None,'未核实空闲行程余额，未开局')
                    reason=self.budget_stop(money)
                    if reason:return self.summary(reason)
                if self.opt.advance and entry and s in ('start','hero'):
                    if not start_next(self,s,stage,selected_difficulty):
                        return self.summary('没有后续已解锁角色')
                    entry=False
                    last='start'
                    continue
                if s in ('receipt','skipped','loss_receipt'):
                    require(entry and last in ('','loading'),'结算状态与本局不符，未重试或领取')
                    reason=self.resume_result(s,img)
                    if reason:return self.summary(reason)
                    entry=False
                    last='retry'
                    continue
                if not playing and s in ROUND_STAGES:
                    if entry and not self.opt.advice:
                        self.report(f'中途接手 · {ROUND_STAGES[s]} · 当前局计入本次计划')
                        self.read_levels=s not in ('rules','final_choice','victory','claim','loss','lost_options','skip_pending')
                    entry=False
                    require(limit is None or self.started<limit,'开局次数已用完')
                    self.rhythm_runs=0
                    self.upgrades=0
                    self.seen.clear()
                    self.played.clear()
                    self.report(f'红藤打法 · {STRATEGIES[self.opt.strategy]}')
                    self.started+=1
                    playing=True
                    if self.opt.until_empty:
                        steps=230
                        self.b.deadline=time.monotonic()+1200
                        self.report(f'第 {self.started} 局 · 已消耗 {self.spent} 点 · 空闲行程不足 5 点时暂停')
                    elif self.opt.budget:
                        self.report(f'第 {self.started} 局 · 剩余体力预算 {self.opt.budget-self.spent} 点')
                    else:self.report(f'开局 {self.started}/{limit} · 已通关 {self.done} 次')
                if last=='retry' and s in ('start','hero'):
                    self.same_difficulty(s)
                    last='start'
                    continue
                if returned:
                    if self.opt.advance:
                        if not start_next(self,s,stage,selected_difficulty):
                            return self.summary('没有后续已解锁角色')
                    else:self.same_difficulty(s)
                elif s in nav:
                    require(entry,'已离开当前挑战，不会切换难度')
                    self.report({'hero':'当前角色 · 打开关卡选择','start':'开始当前选中难度'}[s])
                    if s=='hero':
                        self.pause(.38)
                        require(character_page(gray(self.sample())),'角色页变化，未点击挑战')
                    if s=='start':
                        self.difficulty=selected_difficulty(gray(img))
                        who=actor(self.v,img,gray(img),False)
                        if who and self.difficulty is not None:self.current_level=(who,self.difficulty)
                    self.click(*nav[s],.45)
                    if s=='start':entry=False
                elif s=='final_choice':
                    point,_=self.wait(lambda a,g:settlement_target(self.v,a,g),
                                      '未核实末回合、结算和红藤尽头按钮，未点击',8)
                    self.report('识别复核 · 末回合通过，选择左侧「结算」，等待奖励或选关')
                    self.click(*point,.45)
                    settling_final=True
                elif s in ('begin','interlude','win'):
                    current=gray(self.sample())
                    if stage(current)=='final_choice':continue
                    require(same_round_prompt(gray(img),current),'回合画面已变化，未点击')
                    self.click(640,646,.45)
                elif s=='shop':
                    self.shop(img)
                elif s in OVERLAYS:
                    require(stage(gray(self.sample()))==s,'牌桌弹窗变化，未操作')
                    # Cancel the unfinished target or dismiss just the tooltip.
                    # Do not consume, sell or confirm a seal on the user's behalf.
                    if s=='stamp_target':self.click(471,659,.35)
                    else:self.click(700,347,.35)
                    self.wait(lambda a,g:stage(g)=='table','未返回牌桌，请手动关闭详情页')
                elif s=='table':
                    if not self.opt.advice and lifted(gray(img)):
                        img=self.clear_selection(img)
                    self.play(img)
                    if self.opt.advice:return '仅提示 · 已在事务记录显示建议'
                elif s=='rules':
                    self.levels=levels(self.v,img)
                    self.read_levels=False
                    require(stage(gray(self.sample()))=='rules','牌型表已关闭，未点击')
                    self.click(639,647,.3)
                elif s=='victory':
                    self.wait(lambda a,g:stage(g)=='victory','通关统计已变化，未点击')
                    self.report('竞秘成功 · 查看奖励选项')
                    self.click(640,666,.45)
                elif s in ('loss','lost_options'):
                    import re
                    words=self.v.words(img,465,200,830,310,.76,3)
                    progress=next((m[0] for t,_,_ in words if (m:=re.search(r'[1-9][0-9]?/[1-9][0-9]?',t))),None)
                    where=f' · 回合 {progress}' if progress else ''
                    if self.opt.auto_shares:
                        require(not self.spent or self.round>0,'未确认新一局出牌，不重复领取')
                        self.report(f'竞秘失败{where} · 核对可领份数')
                        self.defeat_options(s)
                        reason=self.budget_stop(self.settlement(failed=True))
                        if reason or not self.opt.retry_loss:
                            return self.summary(reason or '失败后已领取，未开启重试')
                    else:
                        self.report(f'竞秘失败{where} · 本局计入开局次数')
                        if not self.opt.retry_loss or self.started>=limit:
                            return self.summary(f'竞秘失败{where}，保留结算页')
                        self.defeat_options(s)
                    self.retry_defeat(self.opt.auto_shares)
                elif s in ('claim','skip_pending'):
                    require(not (self.done or self.spent) or self.round>0,'未确认新一局出牌，已停止重复结算')
                    if s=='skip_pending':
                        require(not self.opt.claim,'正在确认跳过奖励，与领奖设置冲突，请手动处理')
                        money=None
                    else:money=self.settlement()
                    self.done+=1
                    reason=self.budget_stop(money) if self.opt.auto_shares else ''
                    if reason and self.opt.until_empty:return self.summary(reason)
                    again=(limit is None or self.started<limit) and not reason
                    if self.after_result(again) is False:return self.summary('没有后续已解锁角色')
                    if not again:return self.summary(reason or '已达到开局次数')
                else:raise core.BotError('不在可开始的牌局中，已停止')
                if returned or s in ('claim','skip_pending','loss','lost_options'):
                    settling_final=False
                    playing=False
                    entry=False
                    self.owned.clear()
                    self.levels.clear()
                    self.marks={}
                    self.round=0
                    self.last_play=None
                    self.read_levels=False
                    s='start' if returned else 'retry'
                last=s
            except ResumablePageChange as exc:
                self.report(f'识别复核 · {exc} · 重新识别当前画面后继续')
                last=''
                continue
        raise core.BotError('超过本次牌局操作上限，已停止')
