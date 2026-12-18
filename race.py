"""One verified race per start. No free driving outside race HUD."""
from dataclasses import dataclass
import time
import threading

from actions import SCANS,VIRTUAL,send,down
from affairs import visible,gray720,color720,click720,digits,balance
from screen import w,win32process
from spcoffee import coffee_bot as core
from race_vision import COURSES,features,Guide,get_hud,progress,race_hud

T=get_hud()
KEYMAP={'W':'walk','A':'left','D':'right','Space':'Space','Shift':'dodge'}


@dataclass(frozen=True)
class RacePlan:
    claim: bool=False
    course: str='cathedral'

    def __post_init__(self):
        if self.course not in COURSES:
            raise ValueError('未适配的赛道')


def stage(g,arriving=False,course='cathedral'):
    def has(key,q=.80,region=None):
        return visible(g,key,q,region,T)
    def track(key,q=.80,region=None):
        return has(key if course=='cathedral' else course+'_'+key,q,region)
    if visible(g,'heading') and has('card'):
        return 'affairs'
    if track('location_row',.78) and visible(g,'travel'):
        return 'travel' if track('location') else 'select'
    if has('header'):
        if track('course') and track('route') and has('first'):
            return 'course'
        if track('summary') and has('second'):
            return 'summary'
        if track('ready_course') and has('third'):
            return 'ready'
    if has('join') and has('leave'):
        # Focus can follow the cursor onto the lower Leave row.
        def selected(region):
            return any(has(k,.80,region) for k in ('join_key','join_key_alt'))
        upper=selected((616,337,644,365))
        lower=selected((616,387,644,415))
        if upper!=lower:
            return 'join' if upper else 'select_join'
        return ''
    if has('prompt',.78):
        return 'prompt'
    if has('score'):
        if has('continue'):
            return 'score'
        if has('chest'):
            if has('repeat_claim') and has('repeat_exit') and has('repeat_retry'):
                return 'repeat_claim'
            # The active button cycles between ivory and gold. Match the
            # dimmer part of the cycle separately, keeping disabled items out.
            if has('claim') or (has('claim_gold',.92) and g[645:673,762:851].mean()>.96*T['claim_gold'].mean()):
                return 'claim'
        if has('receipt') and has('exit') and has('retry'):
            return 'receipt'
    if arriving:
        region=(170,0,1060,198)
        variants=('arrival','npc') if course in ('cathedral','bridge') else ('arrival',)
        if any(track(k+'_name',.76,region) and track(k+'_type',.76,region)
               for k in variants):
            return 'approach'
    return ''


def reward(v,img,layout='claim'):
    g=gray720(img)
    if layout not in ('claim','repeat_claim') or stage(g)!=layout:
        return None
    shift=56 if layout=='repeat_claim' else 0
    if not visible(g,'repeat_fee' if shift else 'fee',.82,bank=T):
        return None
    money=balance(v,img)
    if (money is None or digits(v,img,(827+shift,608,866+shift,641))!='25'
            or digits(v,img,(590,539,689,567))!='25000'
            or digits(v,img,(624,451,656,473))!='1'):
        return None
    return money


class RaceKeys:
    """Only release keys this run pressed, through the original input channel."""
    def __init__(self,bridge):
        self.b=bridge
        self.held={}
        self.mode=None
        self.lock=threading.Lock()
        self.done=threading.Event()
        self.guarded_at=0
        self.failure=None
        self.guard=threading.Thread(target=self.watch,name='RaceKeyRelease',daemon=True)

    def watch(self):
        # Capture can block during device loss. Never keep steering through it.
        while not self.done.wait(.04):
            with self.lock:
                if not self.held:
                    continue
                try:
                    if self.b.check()!=self.mode or time.monotonic()-self.guarded_at>.55:
                        raise core.AbortRequested('焦点变化或取帧超时，已停止控马')
                except Exception as exc:
                    self.failure=exc
                    self._release()
                    return

    def close(self):
        self.done.set()
        self.guard.join()
        self.release()

    def post(self,key,up,bg):
        if not bg:
            send(key,up)
        elif w.IsWindow(self.b.h) and win32process.GetWindowThreadProcessId(self.b.h)==self.b.owner:
            flags=1|(SCANS[key]<<16)|(0xC0000000 if up else 0)
            w.PostMessage(self.b.h,257 if up else 256,VIRTUAL[key],flags)
        elif not up:
            raise core.AbortRequested('游戏窗口已改变')

    def release(self):
        with self.lock:
            self._release()

    def _release(self,keep=()):
        errors=[]
        for name in reversed(list(self.held)):
            if name not in keep:
                try:
                    self.post(KEYMAP[name],True,self.held[name])
                    del self.held[name]
                except Exception as exc:
                    errors.append(exc)
        if errors:
            raise errors[0]

    def set(self,wanted):
        with self.lock:
            if self.failure:
                raise self.failure
            self.guarded_at=time.monotonic()
            self._set(wanted)

    def _set(self,wanted):
        if not wanted:
            self._release()
            return
        bg=self.b.check()
        if self.mode is not None and bg!=self.mode:
            raise core.AbortRequested('竞赛中窗口焦点变化，停止控马')
        self.mode=bg
        if not bg and (any(down(k) for k in (17,18,91,92,83)) or
                       any(down(VIRTUAL[key]) for n,key in KEYMAP.items() if n not in self.held)):
            raise core.AbortRequested('检测到手动输入，停止控马')
        self._release(wanted)
        for name,key in KEYMAP.items():
            if name in wanted and name not in self.held:
                if self.b.check()!=bg:
                    raise core.AbortRequested('焦点变化，停止控马')
                self.post(key,False,bg)
                self.held[name]=bg


class Race:
    def __init__(self,bridge,report,plan,reader):
        self.b=bridge
        self.report=report
        self.plan=plan
        self.v=reader

    def wait(self,states,timeout,reason,arrival=False):
        until=time.monotonic()+timeout
        previous=''
        while time.monotonic()<until:
            img=color720(self.b.raw())
            current=stage(gray720(img),arrival,self.plan.course)
            if current==previous and current in states:
                return current,img
            previous=current
            self.b.stop.wait(.10)
        raise core.BotError(reason)

    def start(self):
        # Each action must transition to a different, verified page before continuing.
        name,row=COURSES[self.plan.course]
        sequence={
            'affairs':('皇家骑术竞技赛',(325,520),('select','travel')),
            'select':('选择'+name,(151,row),('travel',)),
            'travel':('快速移动到赛道',(1079,657),('approach','prompt','join','select_join')),
            'approach':('走近赛道接待员','near',('prompt','join','select_join')),
            'prompt':('与接待员对话','F',('join','select_join','course')),
            'select_join':('选中参加竞赛',(758,351),('join','course')),
            'join':('参加皇家骑术竞技赛','F',('course',)),
            'course':('核对'+name,(1082,640),('summary',)),
            'summary':('确认赛道',(1082,640),('ready',)),
            'ready':('使用当前骑手参赛',(1082,640),()),
        }
        states=set(sequence)-{'approach'}
        timeout=12
        while states:
            state,_=self.wait(states,timeout,f'未确认{name}的下一步，请检查赛道、接待员距离和窗口模式',
                              'approach' in states)
            label,move,states=sequence[state]
            self.report(label)
            if isinstance(move,str):
                self.b.interact(move)
            else:
                click720(self.b,*move)
            timeout=60 if state=='travel' else 15
            self.b.stop.wait(.25)

    def drive(self):
        guide=Guide(course=self.plan.course)
        device=RaceKeys(self.b)
        last_seen=time.monotonic()
        last_match=None
        last_report=-1
        device.guard.start()
        try:
            while True:
                img=color720(self.b.raw())
                now=time.monotonic()
                g=gray720(img)
                hud=race_hud(g,T)
                pct=progress(g,T) if hud else None
                if guide.high>=98 and (pct==100 or (not hud and now-last_seen>.3)):
                    device.release()
                    self.report('接近终点，已松键，等待成绩')
                    return
                if pct is None:
                    device.release()
                    if now-last_seen>(60 if guide.high<0 else 2.5):
                        raise core.BotError('未读到比赛进度，已停止')
                else:
                    last_seen=now
                    wanted=guide.keys(pct,features(img),now)
                    if wanted:
                        last_match=now
                    elif last_match is None:
                        last_match=now
                    if now-last_match>2.0:
                        raise core.BotError('赛道画面与演示不符，已停止')
                    if guide.last_advance is not None and now-guide.last_advance>9:
                        raise core.BotError('进度停滞，已松键，请手动接管')
                    device.set(wanted)
                    if guide.high//5>last_report:
                        last_report=guide.high//5
                        self.report(f'第 {guide.high//50+1} 圈 · {guide.high}% · '+
                                    (' + '.join(k for k in KEYMAP if k in wanted) or '重新定位'))
                self.b.stop.wait(.032)
        finally:
            device.close()

    def settle(self):
        layouts=('claim','repeat_claim')
        state,img=self.wait(('score',*layouts),40,'未确认比赛成功，未领取')
        if state=='score':
            click720(self.b,640,678)
            state,img=self.wait(layouts,12,'未出现领取页，未领取')
        if not self.plan.claim:
            return '比赛结束 · 已停在领取页，未消耗体力'
        before=reward(self.v,img,state)
        if before is None or before<25:
            raise core.BotError('无法核对奖励或空闲行程不足，未领取')
        self.b.stop.wait(.16)
        if reward(self.v,color720(self.b.raw()),state)!=before:
            raise core.BotError('领取信息变化，未领取')
        self.report('已核对 1 份 · 25 点空闲行程 · 25,000 银币')
        click720(self.b,865 if state=='repeat_claim' else 809,659)
        _,img=self.wait(('receipt',),12,'已点领取，未确认到账，请手动核对，不会重试')
        if not any(word=='25000' for word,_,_ in self.v.words(img,385,443,901,480,.82,3)):
            raise core.BotError('未核对到 25,000 银币，请手动检查奖励，不会重试')
        click720(self.b,470,660)
        return '领取结果显示 25,000 银币 · 已点退出'

    def run(self):
        self.b.deadline=time.monotonic()+550
        self.start()
        self.report('等待起跑 · 仅此一局')
        self.drive()
        return self.settle()
