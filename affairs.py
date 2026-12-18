"""Window-only navigation for 城中动向 / 万能事务. All coordinates below are 720p."""
from pathlib import Path
import time
import re
from dataclasses import dataclass
import cv2
import numpy as np

from spcoffee import coffee_bot as core
from vision import ANCHORS,locate,named_target
from combat import active
from viewport import task_frame

with np.load(Path(__file__).with_name('affairs_hud.npz')) as archive:
    T = {k:archive[k] for k in archive}


def color720(frame):
    return task_frame(frame)


def gray720(frame):
    if frame.shape[:2] != (720,1280):
        frame = task_frame(frame)
    return cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY) if frame.ndim==3 else frame


def visible(g,key,threshold=.80,region=None,bank=T,*,dimmed=False):
    t = bank[key]
    h,w = t.shape
    if region is None:
        x,y = bank['xy_'+key]
        region = (max(0,x-5),max(0,y-5),x+w+5,y+h+5)
    x,y,r,b = region
    roi = g[y:b,x:r]
    _,value,_,(u,v) = cv2.minMaxLoc(cv2.matchTemplate(roi,t,cv2.TM_CCOEFF_NORMED))
    # Correlation alone also matches a disabled or dimmed control behind a modal.
    if value < threshold:
        return False
    patch = roi[v:v+h,u:u+w]
    if dimmed:
        # Only for identifying the page underneath a confirmation dialog.
        return .18*t.std() < patch.std() < .72*t.std()
    return patch.std() > t.std()*.72 and patch.max() >= t.max()*.74


def cafe_entry(g,reader=None):
    if visible(g,'heading'):
        point=named_target(g,reader,'咖啡工坊',T['card'],(38,441,188,599),.80)
        if point:return 'affairs',point
    if visible(g,'map'):
        point=named_target(g,reader,'快速移动',T['travel'],(950,580,1216,703),.80)
        if point:return 'map',point
    return '',None


def screen_name(g):
    return cafe_entry(g)[0] or service_screen(g)


# In the same HUD row the F keycap can be smaller than its usual 37 px
# while the adjacent icon and title stay the same size.
_F_KEYS = tuple(cv2.resize(ANCHORS['f'],(size,size),interpolation=cv2.INTER_AREA)
                for size in (37,33,35,31,39))


def interaction_key(g):
    row=cv2.resize(g[353:400,600:661],(122,94))
    for t in _F_KEYS:
        _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(row,t,cv2.TM_CCOEFF_NORMED))
        if score<=.79:continue
        patch=row[y:y+t.shape[0],x:x+t.shape[1]]
        if patch.max()>=.74*t.max() and patch.std()>.50*t.std():
            return True
    return False


def service_screen(g):
    if visible(g,'cafe'):
        if visible(g,'start') and (visible(g,'daily') or visible(g,'last_row')):
            return 'daily'
        if visible(g,'peak') and visible(g,'peak_start'):
            return 'peak'
    # A failed run shares the exit, retry and obtained labels with a receipt.
    # Require both failure texts before allowing the left button to be used.
    if visible(g,'failed',.88) and visible(g,'failure_note',.85):
        if visible(g,'exit') and visible(g,'retry') and visible(g,'obtained') and not visible(g,'claim'):
            return 'failed'
        return 'settling'
    if visible(g,'complete'):
        if visible(g,'exit') and visible(g,'retry') and visible(g,'obtained'):
            return 'receipt'
        claim=visible(g,'claim')
        if claim and visible(g,'chest'):
            return 'claim'
        if (not claim and not visible(g,'obtained')
                and all(visible(g,key,.82) for key in ('score_label','score_orders','score_continue'))):
            return 'score'
        return 'settling'
    if visible(g,'complete',dimmed=True) and visible(g,'claim',dimmed=True):
        return 'settling'
    if visible(g,'counter',.78) and interaction_key(g) and not active(g):
        return 'counter'
    return ''


def can_skip_exit(g):
    return (service_screen(g)=='claim' and visible(g,'skip_exit',.86)
            and visible(g,'retry',.82,(548,630,742,693)))


def coffee_skip_prompt(frame,g,reader):
    # A generic "放弃奖励" dialog elsewhere in the game must never authorize a click.
    if reader is None or not all(visible(g,k,.80,dimmed=True) for k in ('complete','skip_exit','claim')):
        return None
    from vine import skip_dialog
    words=reader.words(color720(frame),320,188,966,554,.81,2)
    prompt=skip_dialog(words)
    return prompt[1:] if prompt else None


def counter_position(g):
    """Track the sign across camera heights, including a clipped overhead cup."""
    from vine_entry import movement_hud
    if interaction_key(g) or visible(g,'counter',.78) or not movement_hud(g):
        return None
    for scale in (1.,1.05,1.1,1.15,1.2,1.25,1.3,1.35,1.4,1.45,1.5,1.55,1.6,.95):
        label = cv2.resize(T['sign'],None,fx=scale,fy=scale)
        point = locate(g,label,(427,0,855,345),.64)
        if not point:
            continue
        x,y = point
        if y<60 and scale>=1.35 and locate(g,label,(427,0,855,80),.80)==point:
            return point
        cup = cv2.resize(T['cup_sign'],None,fx=scale,fy=scale)
        if locate(g,cup,(x-36,max(0,y-96),x+36,y-12),.70):
            return point
    # Close to the machine a hat may cover 咖啡. Require both 工坊 and a
    # strong cup at the same scale and spacing. This only permits walking.
    for scale in (1.45,1.4,1.5,1.35,1.3,1.25,1.55,1.6):
        label=cv2.resize(T['sign'],None,fx=scale,fy=scale)
        half=label.shape[1]//2
        tail=locate(g,label[:,half:],(427+half,0,855,345),.81)
        if not tail:continue
        x,y=tail[0]-half//2,tail[1]
        cy=y-round(38*scale)
        if cy<22:continue
        cup=cv2.resize(T['cup_sign'],None,fx=scale,fy=scale)
        if locate(g,cup,(x-34,max(0,cy-34),x+34,cy+34),.84):
            return x,y


def counter_ahead(g):
    return counter_position(g) is not None


class CoffeeInputBusy(core.AbortRequested):
    """A verified press could not begin while the user was active."""


class _SelectionInterrupted(core.BotError):
    def __init__(self,order,message):
        super().__init__(message)
        self.order=order


class _SettlementVisible(Exception):
    """The order timer expired during an ingredient check."""


class CafeAnalyzer(core.Analyzer):
    """Secondary two-label check for scaled or compressed order panels."""
    def _detect_step(self,gray):
        g = gray720(gray)
        if visible(g,'beans') and visible(g,'cups'):
            return self.config.steps[0],{'step1':100}
        if visible(g,'base') and visible(g,'syrup'):
            return self.config.steps[1],{'step2':100}
        return super()._detect_step(gray)

    def pending_selection(self,frame,order):
        """Read the live order, even when Step2 normally uses a saved Step1 row."""
        gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
        step,_=self._detect_step(gray)
        if step is None and service_screen(gray720(gray)) in ('score','settling','failed','receipt','claim'):
            raise _SettlementVisible
        if step is None or step.name!=order.step.name:
            return None
        candidates=self._get_candidate_descriptors(gray,step)
        live=self._match_targets(gray,step,candidates)
        def targets(matches):
            return [(m.slot_index,m.candidate_index) for m in matches]
        if not live or targets(live)!=targets(order.target_matches):
            return None
        wanted={m.candidate_index for m in live}
        pending=set()
        for index,candidate in enumerate(step.candidates):
            marker=self.marker_rect(candidate).crop(gray)
            if self.marker_lit(marker):
                if index not in wanted:return None
            elif index in wanted:
                # A fading or partly rendered check must not be toggled off.
                if np.percentile(marker,90)>.8*self.config.marker_settings.min_p90:
                    return None
                pending.add(index)
        return pending


class CafeBot(core.CoffeeBot):
    def __init__(self,config,*,retry_cursor=None):
        self.config = config
        self.analyzer = CafeAnalyzer(config)
        self.screen = self.input = None
        self.retry_cursor=retry_cursor

    def _run_hold_step(self,step,frame):
        if self.retry_cursor is not None and step.fire_control:
            control=step.fire_control
            fill=self.analyzer.detect_fire_fill_top(control.bar.crop(frame),control)
            if fill is not None:
                # An existing fill has a brighter edge than the stationary target.
                # Never interpret that edge as a fresh target or issue a second hold.
                core.log.info('制作复核 · 布粉已经开始，等待本次火候判定结束')
                return True
        return super()._run_hold_step(step,frame)

    def _confirm_selection(self,order,clicked):
        from screen import CaptureUnavailable,StaleFrame
        # The daily task keeps its original input policy. Manual runs can
        # retry by window message alone or with the cursor opt-in.
        if self.retry_cursor is None:
            return super()._confirm_selection(order,clicked)
        # A missed click still needs two full live readings before any retry.
        timeout=min(.65,self.config.marker_settings.click_confirm_timeout_seconds)
        def confirmed(matches):
            return self._wait_for_target_markers(matches,timeout,
                poll_interval_seconds=min(.05,self.config.poll_interval_seconds))

        try:
            if confirmed(order.target_matches):
                return True
        except (StaleFrame,CaptureUnavailable):
            pass

        def read():
            try:
                return self.analyzer.pending_selection(self.screen.grab(),order)
            except (StaleFrame,CaptureUnavailable):
                return None

        def stable():
            last=None
            for _ in range(8):
                current=read()
                if current is not None and current==last:
                    return current
                last=current
                if self.screen.stop.wait(.10):
                    raise core.AbortRequested('已停止咖啡工坊')
            raise _SelectionInterrupted(order,'未能确认同一订单和材料选中状态')

        names='、'.join(m.candidate.name for m in clicked)
        core.log.info('制作复核 · 等待选中标记超时，核对%s',names)
        pending=stable()
        eligible={m.candidate_index for m in clicked} & pending
        for attempt in (1,2):
            if not eligible:break
            if attempt==2:
                # Give a delayed release time to land, then require two new frames.
                if self.screen.stop.wait(.35):
                    raise core.AbortRequested('已停止咖啡工坊')
                pending=stable()
                eligible.intersection_update(pending)
            for match in clicked:
                index=match.candidate_index
                if index not in eligible:continue
                def still_missing(index=index,before=pending):
                    current=read()
                    return current is not None and index in current and current<=before
                core.log.info('制作复核 · %s 仍未选中，第 %d/2 次补点',match.candidate.name,attempt)
                try:
                    sent=self.input.click(match.candidate.click,entry_check=still_missing,
                                          retry_check=still_missing if self.retry_cursor else None)
                except CoffeeInputBusy as exc:
                    core.log.info('点击复核 · %s',exc)
                    raise _SelectionInterrupted(order,f'{match.candidate.name} 补点未按下，输入忙或目标被遮挡') from exc
                if sent is False:
                    # Ambiguous press or a changed screen. Only observe this item now.
                    eligible.discard(index)
                else:
                    try:
                        if confirmed((match,)):
                            eligible.discard(index)
                    except (StaleFrame,CaptureUnavailable):
                        pass
                # Never make an already selected item eligible again, even if it fades.
                pending=stable()
                eligible.intersection_update(pending)
        if pending:
            missing='、'.join(m.candidate.name for m in order.target_matches if m.candidate_index in pending)
            raise _SelectionInterrupted(order,f'仍未选中{missing}')
        core.log.info('制作复核 · 已确认%s，进入下一步',names)
        return True


def click720(bridge,x,y,**options):
    w,h = bridge.config.baseline
    return bridge.click((round(x*w/1280),round(y*h/720)),**options)



@dataclass(frozen=True)
class Plan:
    mode: str
    rounds: int
    budget: int
    exact_ten: bool=False
    retry_cursor: bool=False

    def __post_init__(self):
        if self.exact_ten and (self.mode,self.rounds,self.budget)!=('peak',1,10):
            raise ValueError('城中漫游只允许一局峰值营业，恰好 10 点')
        if self.mode not in ('daily','peak') or not 1<=self.rounds<=15 or (self.budget!=0 and not 2<=self.budget<=300):
            raise ValueError('营业设置超出范围')


@dataclass(frozen=True)
class Bill:
    balance: int
    count: int
    maximum: int
    cost: int
    coins: int
    adjustable: bool


def digits(v,img,rect):
    tokens = v.words(img,*rect,.85,4)
    return tokens[0][0] if len(tokens)==1 else ''


def fraction(text):
    m = re.fullmatch(r'(\d{1,3})/(\d{1,3})',text)
    if not m:
        return None
    a,b = map(int,m.groups())
    if b==0 or a>b:
        return None
    return a,b


def balance(v,img,menu=False):
    pair = fraction(digits(v,img,(1080,23,1150,56) if menu else (1150,26,1225,54)))
    if pair and pair[1]==300:
        return pair[0]


def bill(v,img,mode):
    g = gray720(img)
    if screen_name(g)!='claim' or not visible(g,'fee',.76,(803,607,885,640)):
        return None
    _,q,_,(x,_) = cv2.minMaxLoc(cv2.matchTemplate(g[610:640,847:920],T['ticket'],cv2.TM_CCOEFF_NORMED))
    if q<.81:
        return None
    left = 847+x+16
    money = balance(v,img)
    parts = fraction(digits(v,img,(585,388,692,415)))
    cost = digits(v,img,(left,610,left+39,639))
    coins = digits(v,img,(590,481,689,505))
    if (money is None or not parts or not re.fullmatch(r'[1-9]\d{0,2}',cost)
            or not re.fullmatch(r'[1-9]\d{2,6}',coins)):
        return None
    n,limit = parts
    cost,coins = int(cost),int(coins)
    if not n or coins!=cost*1000:
        return None
    if mode=='daily':
        if (n,limit,cost)!=(1,1,20):
            return None
    elif cost!=n*2:
        return None
    return Bill(money,n,limit,cost,coins,visible(g,'minus',.78))


# Source screen, label and button center in the 720p view.
_MENU_ACTIONS={
    'exit_failure':('failed','营业失败 · 退出',(470,659)),
    'exit_receipt':('receipt','上局已领奖 · 退出',(470,659)),
    'to_daily':('peak','日常营业',(118,82)),
    'to_peak':('daily','峰值营业',(278,82)),
    'last_lesson':('daily','理论与实践',(131,592)),
}


def order_progressed(previous,current):
    """Allow a verified completion, a new step or a different order, never a retry loop."""
    if current.step.name!=previous.step.name:return True
    if not current.target_matches:return False
    old={m.slot_index:m.candidate_index for m in previous.target_matches}
    new={m.slot_index:m.candidate_index for m in current.target_matches}
    if new==old:
        return all(current.marker_states[i] for i in new.values())
    # A single missing icon during a transition does not identify a new order.
    return not any(current.marker_states) and any(new[i]!=old[i] for i in new.keys() & old.keys())


class Affairs:
    """Advance only after verifying the destination of each input."""
    def __init__(self,bridge,bot,report,plan,reader):
        self.plan = plan
        self.v = reader
        self.spent = self.done = self.coins = self.failures = 0
        self.bridge = bridge
        self.bot = bot
        self.report = report

    @property
    def manual(self):
        return self.plan is not None and not self.plan.exact_ten

    def wait(self,allowed,timeout,reason,allow_session=False,*,starting=False,stalled=None):
        from screen import CaptureUnavailable,StaleFrame
        start = time.monotonic()
        deadline = start+timeout
        last = None
        while time.monotonic()<deadline:
            try:
                frame = self.bridge.grab()
            except (StaleFrame,CaptureUnavailable):
                last = None
                self.pause(.15)
                continue
            g = gray720(frame)
            name,point = cafe_entry(g,self.v)
            if not name:name = service_screen(g)
            if name=='settling' and 'skip_pending' in allowed:
                point=coffee_skip_prompt(frame,g,self.v)
                if point:name='skip_pending'
            if not name and 'approach' in allowed:
                point = counter_position(g)
                if point:name = 'approach'
            if not name and allowed.intersection(('world','game_menu','city')):
                from vine_entry import menu_target,affairs_target,world
                if 'game_menu' in allowed:
                    point = menu_target(g,self.v)
                    if point:name = 'game_menu'
                if not name and 'city' in allowed:
                    point = affairs_target(g,self.v)
                    if point:name = 'city'
                if not name and 'world' in allowed and world(g) and not visible(g,'counter',.78):
                    name = 'world'
            if not name and allow_session:
                obs = self.bot.analyzer.analyze(frame)
                if obs.step:
                    name = 'playing'
                    # Two different steps across a transition do not confirm an order.
                    point=getattr(obs.step,'name',obs.step)
                    if isinstance(obs,core.Observation) and obs.step.action=='match_and_advance':
                        if obs.missing_required_categories() or (stalled is not None and not order_progressed(stalled,obs)):
                            last=None
                            self.pause(.08)
                            continue
                        point=(point,obs.clicks,obs.marker_states)
                elif self.plan is None and self.bot.analyzer.detect_entry(frame).is_menu:
                    name = 'menu'
            # A floating sign moves as the camera settles. The menu buttons must stay put.
            observed = (name,None if name=='approach' else point)
            # Keep the full loading timeout, but fail early on a persistent source menu.
            if starting and name in ('daily','peak') and observed==last and time.monotonic()-start>=4:
                raise core.BotError('仍停在营业菜单，请检查「开始制作」是否可用，未计入局数')
            stable=observed==last
            if name=='skip_pending' and last and last[0]==name:
                from vine_entry import same_entry
                stable=same_entry(last[1],point)
            if name in allowed and stable:
                if name=='playing' and self.manual:
                    if isinstance(obs,core.Observation) and obs.step.action=='match_and_advance':
                        targets={m.candidate_index for m in obs.target_matches}
                        if any(lit and i not in targets for i,lit in enumerate(obs.marker_states)):
                            raise core.BotError('已选材料与当前订单不符，请取消多选的材料后再接手')
                    title=obs.step if isinstance(obs.step,str) else obs.step.title
                    self.report(f'制作复核 · 已确认{title}')
                self.entry_point = point
                return name,frame
            last = observed
            self.pause(.15 if name in ('world','approach','counter') else .065)
        raise core.BotError(reason)

    def pause(self,delay):
        if self.bridge.stop.wait(delay):
            raise core.AbortRequested('已停止咖啡工坊')

    def entry_target(self,source):
        from vine_entry import menu_target,affairs_target
        frame=self.bridge.grab()
        g=gray720(frame)
        if source in _MENU_ACTIONS:
            page,_,point=_MENU_ACTIONS[source]
            if service_screen(g)!=page:return None
            if source=='last_lesson' and (not visible(g,'last_row') or visible(g,'lesson')):
                return None
            return point
        if source in ('daily','peak'):
            if service_screen(g)!=source or (source=='daily' and not visible(g,'lesson')):
                return False
            if not self.bot.analyzer.detect_entry(frame).is_menu:
                return False
            if self.plan.budget:
                available=balance(self.v,color720(frame),menu=True)
                if available is None or available<self.minimum:return False
            return True
        if source=='game_menu':return menu_target(g,self.v)
        if source=='city':return affairs_target(g,self.v)
        if source=='counter':return service_screen(g)=='counter'
        name,point=cafe_entry(g,self.v)
        if name==source:return point

    def click_entry(self,source,label,point,retry=False):
        from vine_entry import same_entry
        options={}
        if self.plan and not self.plan.exact_ten:
            def still_here():
                return same_entry(self.entry_target(source),point)
            announced=False
            def recheck():
                nonlocal announced
                if not announced:
                    self.report(f'入口复核 · 「{label}」等待输入空闲，同时复核当前画面')
                    announced=True
                return still_here()
            options['entry_check']=recheck
            if retry and self.plan.retry_cursor:
                options['retry_check']=still_here
        action='补点' if retry else '首次点击'
        if source in ('daily','peak'):
            # The engine's start button uses its own baseline, not 720p.
            self.report(f'入口复核 · {label} · {action}，等待制作画面')
            sent=self.bridge.click(self.bridge.config.entry.click,**options)
        else:
            x,y=point
            if retry and source=='game_menu':
                # Aim at the middle of the verified 城中动向 tile on retry.
                x,y=x-38,y-17
            self.report(f'入口复核 · {label} · {action} ({x}, {y}) · 720p')
            sent=click720(self.bridge,x,y,**options)
        if sent is False:
            self.report(f'入口复核 · 「{label}」仅检查下一页，不再点击')
            return False

    def menu_action(self,source):
        from vine_entry import activate_entry
        _,label,point=_MENU_ACTIONS[source]
        if self.plan.exact_ten:
            click720(self.bridge,*point)
            return
        activate_entry(label,point,lambda:self.entry_target(source),
                       lambda p:self.click_entry(source,label,p),self.pause,self.report,
                       retry=lambda p:self.click_entry(source,label,p,retry=True))

    def enter(self):
        from vine_entry import Approach,activate_entry
        allowed={'world','game_menu','city','affairs','map','approach','counter',
                 'daily','peak','menu','playing','claim','receipt','failed'}
        if self.manual:allowed.update(('score','skip_pending'))
        stage,frame=self.wait(allowed,30 if self.manual else 8,
                              '未确认咖啡工坊进度，请检查游戏画面或弹窗',True)
        if self.manual:
            self.report('中途接手 · '+{
                'world':'大世界','game_menu':'游戏菜单','city':'城中动向','affairs':'万能事务',
                'map':'工坊地图','approach':'前往柜台','counter':'柜台','daily':'日常营业',
                'peak':'峰值营业','playing':'继续当前订单，本局计入计划','claim':'待领奖结算',
                'receipt':'已领奖结算','failed':'营业失败','skip_pending':'跳过奖励确认','score':'营业评分',
            }[stage])
        if stage=='world':
            self.report('大世界 · 打开游戏菜单')
            self.bridge.interact('menu')
            self.pause(.4)
            stage,frame = self.wait({'game_menu'},8,'未找到游戏菜单中的城中动向')
        arrival = {'approach','counter','daily','peak'}
        for source,label,destination in (
                ('game_menu','城中动向',{'city'}),
                ('city','万能事务',{'affairs'}),
                ('affairs','咖啡工坊',{'map','counter','daily','peak'}),
                ('map','快速移动到柜台',arrival)):
            if stage!=source:
                continue
            if not self.entry_point:
                raise core.BotError(f'未确认「{label}」入口')
            self.report(f'咖啡工坊 · {label}')
            activate_entry(label,self.entry_point,lambda:self.entry_target(source),
                           lambda p:self.click_entry(source,label,p),self.pause,self.report,
                           retry=lambda p:self.click_entry(source,label,p,retry=True))
            if source=='map':
                stage,frame = self.wait(arrival,40,'请面向咖啡工坊柜台，等待 F 提示')
            else:
                stage,frame = self.wait(destination,12,f'未确认「{label}」已打开，请检查游戏是否响应')
            self.report(f'入口复核 · 已通过「{label}」')
        walk=Approach(stall_limit=4)
        while stage=='approach':
            if not walk.advance(self.entry_point):
                raise core.BotError('未出现 F 咖啡工坊提示，已停止前进')
            self.report(f'入口复核 · 走近柜台，第 {walk.steps} 步 · 标记 {self.entry_point}')
            self.bridge.interact('near')
            self.pause(.35)
            stage,frame = self.wait(arrival,4,'未找到柜台标记，已停止前进')
        return self.open_service(stage,frame)

    def result_click(self,action,point):
        """Only these three navigation targets can be retried. Never retry a debit."""
        from screen import CaptureUnavailable,StaleFrame
        from vine_entry import same_entry
        label={'score':'评分页空白处','replay':'重新挑战','skip_pending':'跳过奖励确认'}[action]
        if action!='score' and (not self.manual or self.plan.budget):
            raise core.BotError('跳过奖励与当前设置冲突，未操作')

        def target():
            frame=self.bridge.grab()
            g=gray720(frame)
            if action=='score':
                # Blank space above the button row, away from replay and claim.
                if service_screen(g)=='score':return (640,554)
            elif action=='replay':
                if service_screen(g)=='claim' and visible(g,'retry',.82,(548,630,742,693)):
                    return (640,659)
            else:
                return coffee_skip_prompt(frame,g,self.v)

        def unchanged():
            return same_entry(target(),point)

        # The caller already saw the source on two frames. Check again just
        # before input, including OCR of the confirmation and its button.
        for _ in range(3):
            try:
                current=target()
                break
            except (StaleFrame,CaptureUnavailable):
                self.pause(.10)
        else:
            raise core.BotError(f'「{label}」画面未刷新，未操作')
        if not same_entry(current,point):
            if action=='score':return  # Some score screens close automatically.
            raise core.BotError(f'「{label}」已变化，未操作')
        self.report(f'制作复核 · {label} · 首次点击')
        if click720(self.bridge,*current,entry_check=unchanged) is False or not self.manual:
            return
        # Recheck within the capture backend's 1.6 s still-frame limit.
        for _ in range(3):
            self.pause(.30)
            try:
                if not unchanged():return
            except (StaleFrame,CaptureUnavailable):
                return
        self.report(f'制作复核 · {label}仍在原位，补点一次')
        click720(self.bridge,*current,entry_check=unchanged,
                 retry_check=unchanged if self.plan.retry_cursor else None)

    def continue_score(self):
        self.result_click('score',(640,554))
        return self.wait({'claim','receipt','failed'},15,'已确认营业评分，未进入奖励页，未操作奖励')

    def skip_and_exit(self,stage):
        """Leave an unclaimed result once. Never use the reward or replay buttons."""
        if not self.manual or self.plan.budget:
            raise core.BotError('跳过奖励与当前设置冲突，请手动确认')
        destinations={'daily','peak','counter'}
        if stage=='claim':
            if not can_skip_exit(gray720(self.bridge.grab())):
                raise core.BotError('未确认「跳过并退出」，已保留奖励')
            self.report('入口复核 · 不领奖，跳过并退出')
            click720(self.bridge,414,659)
            stage,frame=self.wait(destinations|{'skip_pending'},15,'未确认跳过并退出，未重复点击')
            if stage!='skip_pending':return stage,frame
        self.result_click('skip_pending',self.entry_point)
        return self.wait(destinations|{'playing'},30,'未确认跳过奖励后的页面，已停止操作',True)

    def open_service(self,stage,frame):
        from vine_entry import activate_entry
        if stage=='score':
            stage,frame=self.continue_score()
        if stage=='failed' and not self.manual:
            raise core.BotError('咖啡营业失败，已保留结算页，未领取奖励')
        if self.manual and stage in ('failed','receipt'):
            self.menu_action('exit_failure' if stage=='failed' else 'exit_receipt')
            self.bot.analyzer.clear_recorded_order_row()
            stage,frame=self.wait({'daily','peak','counter'},15,'未确认退出结算后返回营业菜单')
            self.report('入口复核 · 已退出上局结算')
        elif self.manual and (stage=='skip_pending' or (stage=='claim' and not self.plan.budget)):
            if stage=='claim' and not can_skip_exit(gray720(frame)):
                return stage
            self.bot.analyzer.clear_recorded_order_row()
            stage,frame=self.skip_and_exit(stage)
        if stage=='counter':
            self.report('入口复核 · 已确认 F 咖啡工坊，按 F 进入')
            activate_entry('F 咖啡工坊',True,lambda:self.entry_target('counter'),
                           lambda _:self.bridge.interact(),self.pause,self.report)
            stage,frame = self.wait({'daily','peak'},12,'未打开咖啡工坊菜单')
            self.report('入口复核 · 已打开咖啡工坊营业菜单')
        if self.plan is None:
            if stage in ('daily','peak','menu'):
                self.report('只制作 · 沿用当前营业模式')
                self.bot._enter_from_menu()
            return stage
        return self.start_menu(stage,frame)

    def start_menu(self,stage,frame):
        if stage not in ('daily','peak'):
            return stage
        if stage!=self.plan.mode:
            self.menu_action('to_'+self.plan.mode)
            stage,frame = self.wait({self.plan.mode},6,'未能切换营业模式')
        if stage=='daily' and not visible(gray720(frame),'lesson'):
            if not visible(gray720(frame),'last_row'):
                raise core.BotError('没有找到末关「理论与实践」')
            self.menu_action('last_lesson')
            self.pause(.55)
            stage,frame = self.wait({'daily'},5,'未能切换日常关卡')
        if stage=='daily' and not visible(gray720(frame),'lesson'):
            raise core.BotError('未确认选中「理论与实践」')
        if self.plan.budget:
            available = balance(self.v,color720(frame),menu=True)
            if self.plan.exact_ten and (available is None or available<10):
                self.report('空闲行程不足 10 点或余额不清楚，跳过咖啡')
                return 'insufficient'
            if available is None or available < self.minimum:
                raise core.BotError('空闲行程不足或余额无法识别，未开局')
        if not self.bot.analyzer.detect_entry(frame).is_menu:
            raise core.BotError('开始制作按钮未通过复核')
        self.report(('理论与实践' if stage=='daily' else '峰值营业')+' · 开始制作')
        if self.plan.exact_ten:
            self.bridge.click(self.bridge.config.entry.click)
            return stage
        from vine_entry import activate_entry
        label='开始制作'
        activate_entry(label,True,lambda:self.entry_target(stage),
                       lambda p:self.click_entry(stage,label,p),self.pause,self.report,
                       retry=lambda p:self.click_entry(stage,label,p,retry=True))
        self.wait({'playing'},self.bridge.config.wait_for_first_step_seconds,
                  '未确认进入咖啡制作，未计入局数',allow_session=True,starting=True)
        self.report('入口复核 · 已进入咖啡制作')
        return stage

    @property
    def minimum(self):
        if self.plan.exact_ten:return 10
        return 20 if self.plan.mode=='daily' else 2

    def read_bill(self,previous=None):
        last = None
        deadline = time.monotonic()+5
        while time.monotonic()<deadline:
            frame = color720(self.bridge.grab())
            current = bill(self.v,frame,self.plan.mode)
            if current and current==last:
                if previous is None or (current.maximum==previous.maximum
                        and current.count==previous.count-1 and current.balance==previous.balance):
                    return current
            last = current
            self.bridge.stop.wait(.085)
        raise core.BotError('未确认份数、银币与空闲行程消耗，请手动查看结算')

    def collect(self):
        if not self.plan or not self.plan.budget:
            raise core.BotError('领取奖励已关闭')
        charge = self.read_bill()
        if self.plan.exact_ten and (self.done or self.spent or charge.balance<10 or charge.cost<10):
            raise core.BotError('峰值营业无法领取恰好 10 点，未确认领取')
        allowed = min(charge.balance,self.plan.budget-self.spent)
        while charge.cost>allowed:
            if (self.plan.mode!='peak' or not charge.adjustable or charge.count<2
                    or allowed<2 or charge.maximum>100):
                raise core.BotError('余额或剩余预算不足，已保留结算页')
            click720(self.bridge,530,350)
            self.bridge.stop.wait(.22)
            charge = self.read_bill(charge)
        if self.plan.exact_ten and (charge.count,charge.cost,charge.coins)!=(5,10,10000):
            raise core.BotError('未确认 5 份、10 点空闲行程，未确认领取')
        self.report(f'领取 {charge.count} 份 · 消耗 {charge.cost} 空闲行程')
        click720(self.bridge,864,660)
        # Never retry a debit. Require the receipt, actual reward and new balance.
        expires = time.monotonic()+9
        while time.monotonic()<expires:
            img = color720(self.bridge.grab())
            if screen_name(gray720(img))=='receipt':
                coins = digits(self.v,img,(592,384,685,421))
                after = balance(self.v,img)
                if coins==str(charge.coins) and after==charge.balance-charge.cost:
                    self.done += 1
                    self.spent += charge.cost
                    self.coins += charge.coins
                    self.report(f'已核对 {coins} 银币 · 空闲行程剩余 {after}')
                    click720(self.bridge,469,660)
                    return after
            self.bridge.stop.wait(.16)
        raise core.BotError('领取已点击一次，未确认到账，请手动查看，未重试')

    def replay(self,frame):
        """Continue only an unpaid plan with another round remaining."""
        g=gray720(frame)
        if (not self.manual or self.plan.budget or self.done>=self.plan.rounds
                or service_screen(g)!='claim' or not visible(g,'retry',.82,(548,630,742,693))):
            raise core.BotError('未确认中间的重新挑战按钮或剩余局数，已保留结算页')
        self.result_click('replay',(640,659))
        self.bot.analyzer.clear_recorded_order_row()
        destinations={'daily','peak','playing'}
        reason='未确认下一局开始，未领取奖励'
        stage,frame=self.wait(destinations|{'skip_pending'},35,reason,True)
        if stage=='skip_pending':
            self.result_click('skip_pending',self.entry_point)
            stage,frame=self.wait(destinations,35,reason,True)
        if stage!='playing':
            self.start_menu(stage,frame)

    def finish_session(self):
        results={'score','claim','receipt','failed'}
        while True:
            try:
                self.bot._run_session()
            except _SelectionInterrupted as exc:
                if not self.manual:raise
                self.report(f'制作复核 · {exc}，暂停点击，等待选中、换单或结算')
                self.bot.analyzer.clear_recorded_order_row()
                state,frame=self.wait(results|{'playing'},20,f'{exc}，20 秒内未确认进展，请检查游戏窗口',
                                      True,stalled=exc.order)
                if state!='playing':break
                self.report('制作复核 · 已确认订单进度，继续当前局')
                continue
            except _SettlementVisible:
                self.report('制作复核 · 选材料时已到结算，停止补点并核对结果')
            state,frame=self.wait(results,12,'未能确认营业结算，已停止')
            break
        if state=='score':
            state,frame=self.continue_score()
        if state=='failed':
            self.done+=1
            self.failures+=1
            self.report(f'制作复核 · 第 {self.done} 局营业失败，未领取奖励')
            if self.plan.exact_ten:
                raise core.BotError('峰值营业失败，已保留结算页，未领取奖励')
        return state,frame

    def run_unpaid(self):
        self.bridge.deadline = time.monotonic()+720
        entry=self.enter()
        if entry in ('claim','receipt'):
            return '未确认「跳过并退出」，保留当前奖励，未开局'
        for number in range(1,self.plan.rounds+1):
            self.bridge.deadline = time.monotonic()+720
            self.report(f'第 {number}/{self.plan.rounds} 局 · 不领取奖励')
            state,frame=self.finish_session()
            if state=='receipt':
                return '已在领取后的页面，未重复操作'
            if state=='claim':
                self.done+=1
                if number<self.plan.rounds:
                    # A session taken over mid-order may not be the configured mode.
                    if number==1 and entry=='playing':
                        if not can_skip_exit(gray720(frame)):
                            raise core.BotError('未找到「跳过并退出」，已保留结算页')
                        self.open_service(state,frame)
                    else:
                        self.replay(frame)
            elif number<self.plan.rounds:
                self.open_service(state,frame)
        result=f'已结束 {self.done} 局，其中营业失败 {self.failures} 局' if self.failures else f'已完成 {self.done} 局'
        return result+' · 未领取奖励，消耗 0 点空闲行程'

    def run(self):
        if self.plan is None:
            self.bridge.deadline = time.monotonic()+720
            if self.enter() not in ('claim','receipt'):
                self.bot._run_session()
            return '已到结算页 · 未领取奖励'
        if self.plan.budget==0:
            return self.run_unpaid()
        while self.done<self.plan.rounds and self.plan.budget-self.spent>=self.minimum:
            self.bridge.deadline = time.monotonic()+720
            stage = self.enter()
            if self.plan.exact_ten:
                if stage=='insufficient':return '未消耗空闲行程'
                if stage!='peak':raise core.BotError('未确认本次峰值营业开局，未领取')
            if stage=='receipt':
                return '已在领取后的页面，未重复操作'
            if stage!='claim':
                self.report(f'第 {self.done+1} 局 · 剩余预算 {self.plan.budget-self.spent}')
                state,_=self.finish_session()
                if state=='failed':continue
                if state!='claim':return '已在领取后的页面，未重复操作'
            after = self.collect()
            if (self.done==self.plan.rounds or after<self.minimum
                    or self.plan.budget-self.spent<self.minimum):
                break
            self.wait({'daily','peak'},10,'已领取，未能返回营业菜单')
            self.bot.analyzer.clear_recorded_order_row()
        result=f'已核对 {self.done-self.failures} 局'
        if self.failures:result+=f' · 营业失败 {self.failures} 局'
        return result+f' · 消耗 {self.spent} · 共 {self.coins:,} 银币'
