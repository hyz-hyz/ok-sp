"""Cooldowns, foreground gestures and window-specific background input."""
import ctypes as c
from dataclasses import dataclass
from viewport import client_point, physical_shape
import logging
import time
import threading
import win32api
import win32con as wc
import win32process
from screen import u, w, is_game

DEFAULTS=dict(background=True, talk=True, skip=False,
              auto_combat=False, combat_background=True, guard=True, dodge=True, dodge_ms=200, hold=1150,
              quest=False, navigate=True, quest_fight=False,
              hotel=False, hotel_start=False, hotel_route=False, hotel_click_ms=100,
              cursor_sync=True)
class Gate:
    def __init__(self):
        self.last=None
        self.hits=0
        self.until=0
        self.pending=0
        self.tried=None
        self.fallback=0
        self.failed=0
        self.no_target=0
        self.latch=None

    def choose(self, seen, cfg, now):
        key=(seen.action,seen.label)
        if not seen.action:
            self.hits=0
            self.no_target+=1
            if self.no_target>=3:
                self.latch=None
                self.tried=None
            return
        self.no_target=0
        if self.last==key and (not seen.point or max(abs(a-b) for a,b in zip(self.point,seen.point)) < 45):
            self.hits+=1
        else:
            self.hits=1
        self.last,self.point=key,seen.point
        if now<self.until or self.hits<2:
            return
        if seen.action=='space':
            return 'Space'
        if seen.action in ('skip','next','confirm'):
            return 'click'

    def record(self, seen, move, now):
        self.until=now+(.65 if move=='hold' else .84)
        self.hits=0
        if seen.action=='skip':
            self.pending=now+4
        elif seen.action=='confirm':
            self.pending=0

class Mouse(c.Structure):
    _fields_=[('x',c.c_long),('y',c.c_long),('data',c.c_ulong),('flags',c.c_ulong),('time',c.c_ulong),('extra',c.c_size_t)]
class Key(c.Structure):
    _fields_=[('vk',c.c_ushort),('scan',c.c_ushort),('flags',c.c_ulong),('time',c.c_ulong),('extra',c.c_size_t)]
class Event(c.Union):
    _fields_=[('mouse',Mouse),('key',Key)]
class Input(c.Structure):
    _fields_=[('kind',c.c_ulong),('event',Event)]

WHEEL={'scroll_down':-120,'scroll_up':120}
SETTINGS_KEYS=('settings_prev','settings_next')
SCANS={'settings_prev':0x10,'settings_next':0x12,'hotel_card':2,'menu':1,'todo':60,'F':33,'Space':57,'dodge':42,'walk':17,'near':17,'left':30,'right':32,'back':31}
VIRTUAL={'settings_prev':ord('Q'),'settings_next':ord('E'),'hotel_card':ord('1'),'menu':wc.VK_ESCAPE,'todo':wc.VK_F2,'F':ord('F'),'Space':wc.VK_SPACE,'dodge':wc.VK_SHIFT,
         'walk':87,'near':87,'left':65,'right':68,'back':83}
DURATION={'walk':.46,'near':.16,'left':.20,'right':.20,'back':.20}
COFFEE_SETTLE=.100
COFFEE_PRESS=.096
CURSOR_STILL=.100
CURSOR_WAIT=10.
log=logging.getLogger('coffee_bot')

def duration(move,cfg,default):
    if move=='click' and cfg.get('coffee_click'):return COFFEE_PRESS
    return cfg['hold']/1000 if move=='hold' else DURATION.get(move,default)
def send(key,up):
    if key in SCANS:
        inp=Input(1,Event(key=Key(0,SCANS[key],8 | (2 if up else 0),0,0)))
    elif key=='lock_on':
        inp=Input(0,Event(mouse=Mouse(0,0,0,wc.MOUSEEVENTF_MIDDLEUP if up else wc.MOUSEEVENTF_MIDDLEDOWN,0,0)))
    elif key=='guard':
        inp=Input(0,Event(mouse=Mouse(0,0,0,16 if up else 8,0,0)))
    elif key in ('hold','click','attack'):
        inp=Input(0,Event(mouse=Mouse(0,0,0,4 if up else 2,0,0)))
    else:
        raise ValueError('未知操作')
    if u.SendInput(1,c.byref(inp),c.sizeof(Input))!=1:
        raise RuntimeError("系统拒绝输入，请检查助手与游戏权限是否一致")

def down(vk):
    return bool(u.GetAsyncKeyState(vk)&0x8000)

def background_combat(cfg):
    return bool(cfg and cfg.get('auto_combat') and cfg.get('background')
                and cfg.get('combat_background'))

def same_target(h,owner):
    try:
        return w.IsWindow(h) and win32process.GetWindowThreadProcessId(h)==owner
    except Exception:
        return False

class BasicAttack:
    """One held attack, released on HUD loss, intervention or focus change."""
    def __init__(self):
        self.held=None
        self.posted=None
        self.hits=0
        self.lock=threading.RLock()
        self.last=self.last_combat=0.
        self.locked=None

    def end_battle(self):
        # A short HUD loss or focus change releases input but must never
        # toggle the target off when we resume the same fight.
        with self.lock:
            self.release()
            self.locked=None

    def lock_on(self,h,owner,pos=None):
        if self.locked==(h,owner):return
        if pos is None:
            send('lock_on',False)
        else:
            w.PostMessage(h,wc.WM_MBUTTONDOWN,wc.MK_MBUTTON,pos)
        self.locked=(h,owner)
        try:
            time.sleep(.045)
        finally:
            if pos is None:send('lock_on',True)
            elif same_target(h,owner):w.PostMessage(h,wc.WM_MBUTTONUP,0,pos)

    def release(self):
        with self.lock:
            self.hits=0
            if self.posted:
                h,owner,pos=self.posted
                if same_target(h,owner):
                    w.PostMessage(h,wc.WM_LBUTTONUP,0,pos)
                self.posted=None
            if not self.held:return
            send('attack',True)
            self.held=None

    def watch(self):
        # The independent UI timer keeps polling even if the next WGC frame stalls.
        with self.lock:
            if not (self.held or self.posted):return
            if down(wc.VK_F8) or time.monotonic()-self.last>.32:
                self.release()
            elif self.held and self.held[0]!=w.GetForegroundWindow():
                self.release()
            elif self.posted:
                h,owner,_=self.posted
                if not same_target(h,owner) or w.GetForegroundWindow()==h or w.IsIconic(h):
                    self.release()

    def sustain(self,h,bg,allowed,shape,cfg):
        """Bridge skill animations only for an existing hold on a live frame."""
        with self.lock:
            now=time.monotonic()
            if now-self.last_combat>5 or down(wc.VK_ESCAPE):return False
            if bg:
                if not self.posted or not background_combat(cfg):return False
                ok=self._background(h,allowed,shape)
            else:
                if not self.held or w.GetCursorInfo()[0]:return False
                ok=self._update(h,bg,allowed,shape)
            if ok:self.last=now
            return ok

    def update(self,h,bg,allowed,shape,cfg=None):
        with self.lock:
            self.last=self.last_combat=time.monotonic()
            if bg:
                if self.held or not background_combat(cfg):
                    self.release()
                    return False
                return self._background(h,allowed,shape)
            if self.posted:
                self.release()
                return False
            return self._update(h,bg,allowed,shape)

    def _background(self,h,allowed,shape):
        # A separate window message pair. Never move, activate or inject desktop input.
        if not allowed() or not is_game(h) or down(wc.VK_F8) or w.IsIconic(h) or w.GetForegroundWindow()==h:
            self.release()
            return False
        _,_,width,height=w.GetClientRect(h)
        owner=win32process.GetWindowThreadProcessId(h)
        pos=((height//2)<<16)|(width//2)
        if (height,width)!=physical_shape(shape) or (self.posted and self.posted!=(h,owner,pos)):
            self.release()
            return False
        if self.posted:return True
        self.hits+=1
        if self.hits<2:return False
        if not allowed() or not same_target(h,owner) or w.GetForegroundWindow()==h or w.IsIconic(h):
            self.release()
            return False
        self.lock_on(h,owner,pos)
        if (not allowed() or down(wc.VK_F8) or not same_target(h,owner) or w.IsIconic(h)
                or w.GetForegroundWindow()==h or w.GetClientRect(h)!=(0,0,width,height)):
            self.release()
            return False
        w.PostMessage(h,wc.WM_LBUTTONDOWN,wc.MK_LBUTTON,pos)
        self.posted=(h,owner,pos)
        return True

    def _update(self,h,bg,allowed,shape):
        if (bg or not allowed() or not is_game(h) or down(wc.VK_F8) or
            any(down(k) for k in (2,4,16,17,18,91,92)) or w.GetForegroundWindow()!=h or w.IsIconic(h)):
            self.release()
            return False
        _,_,width,height=w.GetClientRect(h)
        identity=(h,win32process.GetWindowThreadProcessId(h),width,height)
        if (height,width)!=physical_shape(shape) or (self.held and identity!=self.held):
            self.release()
            return False
        if w.WindowFromPoint(w.GetCursorPos())!=h:
            self.release()
            return False
        if self.held:return True
        self.hits+=1
        if self.hits<2 or down(1) or not allowed():return False
        if w.GetForegroundWindow()!=h:return False
        self.lock_on(h,identity[1])
        if (not allowed() or not same_target(h,identity[1]) or w.GetForegroundWindow()!=h or w.IsIconic(h)
                or w.GetClientRect(h)!=(0,0,width,height) or w.WindowFromPoint(w.GetCursorPos())!=h
                or any(down(k) for k in (wc.VK_F8,1,2,4,16,17,18,91,92))):
            self.release()
            return False
        send('attack',False)
        self.held=identity
        return True

@dataclass
class InputAttempt:
    """Focus can change before a press, or while its release is still owed."""
    switched:bool=False
    pressed:bool=False
    cursor_busy:str=''
    cursor_moved:bool=False
    cursor_wait_timeout:bool=False


def mode_matches(h,background,attempt):
    if (w.GetForegroundWindow()!=h)==background:
        # Alt+Tab can block foreground input before Windows changes focus.
        if background or attempt is None or not any(down(k) for k in (9,18,91,92)):
            return True
    if attempt is not None:attempt.switched=True
    return False


def perform(h, move, seen, cfg, allowed, shape):
    if move not in SCANS and move not in WHEEL and move not in ('click','hold','guard','attack','turn_left','turn_right'):
        return False
    if move=='todo' and not cfg.get('daily_nav'):return False
    if move=='menu' and not (cfg.get('prepare_combat') or cfg.get('vine_entry')):return False
    if (move in WHEEL or move in SETTINGS_KEYS) and not cfg.get('prepare_combat'):return False
    height,width=physical_shape(shape)
    attempt=cfg.get('attempt')
    def safe():
        return (allowed() and mode_matches(h,False,attempt) and not down(0x77)
                and w.GetClientRect(h)==(0,0,width,height)
                and not any(down(k) for k in (17,18,91,92)))
    blocked={'guard':(2,16),'dodge':(16,2)}.get(move,(1,2,70,32))
    if move in SETTINGS_KEYS:blocked+=(16,69,81)
    if cfg.get('hotel') and move in ('walk','near','turn_left','turn_right','F') and not cfg.get('hotel_start'):
        return False
    if move=='hotel_card':
        if seen.action!=move or not all(cfg.get(k) for k in ('hotel','hotel_start','hotel_route')):return False
        blocked+=(49,50,51,52,16)
    if cfg.get('hotel') and move=='attack':
        blocked+=(16,49,50,51,52,69,81)
    if move in DURATION or move in ('turn_left','turn_right','attack'):
        blocked+=(87,65,83,68,16)
    if not safe() or not is_game(h) or any(down(k) for k in blocked):
        return False
    if move in ('turn_left','turn_right'):
        can_turn = (cfg.get('daily_nav') or cfg.get('quest') and cfg.get('navigate')
                    or cfg.get('hotel') and cfg.get('hotel_start'))
        if not (can_turn and seen.point and safe()):return False
        if w.WindowFromPoint(w.GetCursorPos())!=h:return False
        # Small relative yaw, followed by a fresh reading of the marker.
        if cfg.get('hotel') and cfg.get('hotel_route'):
            # Door targets are in 2560-wide coordinates. Recheck after a partial turn.
            dx=max(-730,min(730,round((seen.point[0]-1280)*1.8)))
        elif cfg.get('daily_nav') and cfg.get('weekly_nav'):
            # In the weekly arena the loop is a world object, not a HUD badge.
            dx=max(-1080,min(1080,round((seen.point[0]-1280)*2)))
        elif cfg.get('daily_nav'):
            # Reward badges sit on a HUD arc. A proportional partial turn
            # followed by another capture avoids dozens of tiny corrections.
            dx=max(-280,min(280,round((seen.point[0]-1280)*.56)))
        else:
            dx=max(-95,min(95,round((seen.point[0]-1280)*.11)))
        if (move=='turn_left')!=(dx<0):return False
        inp=Input(0,Event(mouse=Mouse(dx,0,0,1,0,0)))
        return safe() and u.SendInput(1,c.byref(inp),c.sizeof(Input))==1
    hotel_click=(move in ('click','hotel_card') and cfg.get('hotel') and cfg.get('hotel_route')
                 and not cfg.get('prepare_combat') and seen.label.startswith('希尔伯特旅馆 · '))
    if move=="click" or move in WHEEL:
        x,y=client_point(shape,seen.point)
        if not (0<=x<width and 0<=y<height):return False
        pos=w.ClientToScreen(h,(x,y))
        if not safe() or w.WindowFromPoint(pos)!=h:
            return False
        win32api.SetCursorPos(pos)
        if move=='click' and cfg.get('coffee_click'):
            time.sleep(COFFEE_SETTLE)
            if down(1) or down(2):return False
        else:
            time.sleep(.020 if hotel_click else .034)
        if not safe() or w.GetCursorPos()!=pos or w.WindowFromPoint(pos)!=h:
            return False
        if move in WHEEL:
            inp=Input(0,Event(mouse=Mouse(0,0,WHEEL[move]&0xffffffff,0x800,0,0)))
            return safe() and u.SendInput(1,c.byref(inp),c.sizeof(Input))==1
    if move in ("hold","guard","attack") and w.WindowFromPoint(w.GetCursorPos())!=h:
        return False
    if not safe():
        return False
    send(move,False)
    try:
        if attempt is not None:attempt.pressed=True
        until=time.monotonic()+duration(move,cfg,.040 if hotel_click else .058)
        while time.monotonic()<until:
            if not safe():
                return False
            time.sleep(.012)
    finally:
        send(move,True)
    return True

def cursor_message(h,x,y,pos,safe,target_exists,refresh,card_retry=False,attempt=None,coffee_retry=False):
    """Keep the short card gesture separate from the slower coffee menu retry."""
    settle=COFFEE_SETTLE if coffee_retry else .065 if card_retry else .025
    idle=lambda: not any(down(k) for k in (1,2,4,5,6,17,18,91,92))
    # Guarded coffee retries return to the bridge for a bounded wait and
    # fresh button checks. Never continue moving a cursor the user took over.
    guarded=coffee_retry and attempt is not None
    def idle_at(point):
        moved=w.GetCursorPos()!=point
        if not moved and idle():return True
        if guarded:attempt.cursor_busy='鼠标移动' if moved else '按键占用'
        return False
    quiet=.100 if coffee_retry else .030
    waiting=False
    wait_ticks=0
    max_wait_ticks=round(CURSOR_WAIT/CURSOR_STILL)
    def wait_still():
        nonlocal wait_ticks
        if wait_ticks==0:
            log.info('点击复核 · 后台点击暂停，等待鼠标停止移动 0.1 秒后继续（最多 10 秒）')
        while safe() and wait_ticks<max_wait_ticks:
            before=w.GetCursorPos()
            time.sleep(CURSOR_STILL)
            wait_ticks+=1
            if w.GetCursorPos()==before and idle():
                log.info('点击复核 · 鼠标已停止 0.1 秒，继续原点击')
                return before
        if wait_ticks>=max_wait_ticks and safe() and attempt is not None:
            attempt.cursor_wait_timeout=True
        return None
    # A transient cursor/input busy state must wait and resume, not abort the
    # task. Monitor for up to 10 seconds, resuming after 0.1 seconds of quiet.
    while safe():
        if waiting:
            old=wait_still()
            if old is None:return False
        else:
            old=w.GetCursorPos()
            time.sleep(quiet)
            quiet=.120 if coffee_retry else .100
        if not idle_at(old):
            if guarded:return False
            waiting=True
            continue
        if not safe():return False
        if refresh and not refresh():return False
        if not safe():return False
        if not idle_at(old):
            if guarded:return False
            waiting=True
            continue
        goal=w.ClientToScreen(h,(x,y))
        try:
            win32api.SetCursorPos(goal)
            if guarded:attempt.cursor_moved=True
            if coffee_retry and safe():w.PostMessage(h,wc.WM_MOUSEMOVE,0,pos)
            time.sleep(settle)
            if not idle_at(goal):
                if coffee_retry:return False
                waiting=True
                continue
            if not safe():return False
            w.PostMessage(h,wc.WM_LBUTTONDOWN,wc.MK_LBUTTON,pos)
            try:
                if attempt is not None:attempt.pressed=True
                time.sleep(COFFEE_PRESS if coffee_retry else settle)
            finally:
                if target_exists():w.PostMessage(h,wc.WM_LBUTTONUP,0,pos)
            # PostMessage is asynchronous. Let the game consume mouse-up at the
            # verified position before returning the cursor on a coffee retry.
            time.sleep(COFFEE_SETTLE if coffee_retry else .020)
            return safe()
        finally:
            # Never pull the cursor back out from under the user. A game that
            # grabbed it is handled by the still-cursor monitor, not by a wait here.
            if w.GetCursorPos()==goal and idle():win32api.SetCursorPos(old)
    return False


def cursor_click(h,x,y,pos,safe,target_exists,attempt=None):
    """Move the real cursor, click through window messages, then put it back.

    Unreal reads the real cursor for UMG buttons, so a plain WM_LBUTTONDOWN
    misses them. This follows ok-script's GenshinInteraction.do_click: one
    SetCursorPos, one WM_MOUSEMOVE, DOWN/UP, then restore. There is no idle
    wait and no retry loop, so a game that keeps pulling the cursor back can
    never trap the caller here.
    """
    if not safe():return False
    old=w.GetCursorPos()
    goal=w.ClientToScreen(h,(x,y))
    try:
        win32api.SetCursorPos(goal)
        time.sleep(.001)
        if not safe():return False
        w.PostMessage(h,wc.WM_MOUSEMOVE,0,pos)
        time.sleep(.025)
        if not safe():return False
        w.PostMessage(h,wc.WM_LBUTTONDOWN,wc.MK_LBUTTON,pos)
        try:
            if attempt is not None:attempt.pressed=True
            time.sleep(.020)
        finally:
            if target_exists():w.PostMessage(h,wc.WM_LBUTTONUP,0,pos)
        time.sleep(.020)
        return safe()
    finally:
        win32api.SetCursorPos(old)


def background_input(h, move, seen, cfg, allowed, shape):
    """Button messages target only the game. Cursor positioning is explicit opt-in."""
    daily=cfg.get('daily_nav') and cfg.get('prepare_combat')
    setup=cfg.get('prepare_combat') and background_combat(cfg)
    hotel=cfg.get('hotel') and not setup
    if move=='menu' and not (daily or setup or cfg.get('vine_entry')):return False
    if move=='todo' and not daily:return False
    if (move in WHEEL or cfg.get('prepare_combat')) and not (daily or setup):return False
    if move in SETTINGS_KEYS and not (daily or setup):return False
    if setup and move not in ('menu','click',*WHEEL,*SETTINGS_KEYS):return False
    if move=='hotel_card' and not hotel:return False
    if hotel:
        if seen.action!=move or not seen.label.startswith('希尔伯特旅馆 · '):return False
        if move not in ('attack','guard','dodge'):
            if not cfg.get('hotel_start'):return False
            if move in ('hotel_card','click','back'):
                if not cfg.get('hotel_route'):return False
            elif move not in ('walk','near','F','turn_left','turn_right'):return False
    if move=='attack' and not (cfg.get('verified_battle') and
                              (hotel or cfg.get('quest') and cfg.get('quest_fight'))):return False
    if move in ('guard','dodge'):
        if not cfg.get(move) or not cfg.get('combat_background'):return False
        if not cfg.get('verified_battle') and not background_combat(cfg):return False
    if not cfg.get('background') or not is_game(h) or not allowed():
        return False
    owner=win32process.GetWindowThreadProcessId(h)
    attempt=cfg.get('attempt')
    def target_exists():
        return same_target(h,owner)
    def safe():
        return (allowed() and target_exists() and not w.IsIconic(h)
                and mode_matches(h,True,attempt) and not down(wc.VK_F8)
                and w.GetClientRect(h)==(0,0,width,height))
    height,width=physical_shape(shape)
    if not safe():
        return False
    if (daily or setup) and move in WHEEL:
        x,y=client_point(shape,seen.point)
        if not (0<=x<width and 0<=y<height):return False
        sx,sy=w.ClientToScreen(h,(x,y))
        w.PostMessage(h,wc.WM_MOUSEMOVE,0,(y<<16)|x)
        if not safe():return False
        w.PostMessage(h,wc.WM_MOUSEWHEEL,(WHEEL[move]&0xffff)<<16,((sy&0xffff)<<16)|(sx&0xffff))
        return True
    if (daily or hotel) and move in ('turn_left','turn_right'):
        # A scoped mouse move only. Raw-input clients may ignore it.
        if not seen.point:return False
        x,_=client_point(shape,seen.point)
        cx,cy=width//2,height//2
        if not 0<=x<width or x==cx or (move=='turn_left')!=(x<cx):return False
        percent,gain=(42,2) if cfg.get('weekly_nav') else (11,.56)
        if hotel:percent,gain=(29,1.8) if cfg.get('hotel_route') else (4,.11)
        limit=width*percent//100
        dx=max(-limit,min(limit,round((x-cx)*gain)))
        w.PostMessage(h,wc.WM_MOUSEMOVE,0,(cy<<16)|cx)
        if not safe():return False
        w.PostMessage(h,wc.WM_MOUSEMOVE,0,(cy<<16)|(cx+dx))
        return True
    if move in VIRTUAL:
        vk=VIRTUAL[move]
        flags=(win32api.MapVirtualKey(vk,0)<<16)|1
        press=(wc.WM_KEYDOWN,vk,flags)
        release=(wc.WM_KEYUP,vk,flags|0xC0000000)
    elif move=='guard':
        pos=((height//2)<<16)|(width//2)
        held=wc.MK_LBUTTON if cfg.get('holding_attack') else 0
        press=(wc.WM_RBUTTONDOWN,wc.MK_RBUTTON|held,pos)
        release=(wc.WM_RBUTTONUP,held,pos)
    elif move in ('click','hold','attack'):
        # Grabbing uses the existing aim. Story buttons use client coordinates.
        x,y=seen.point if move=='click' else (1280,720)
        x,y=client_point(shape,(x,y))
        if not (0<=x<width and 0<=y<height):
            return False
        pos=(y<<16)|x
        press=(wc.WM_LBUTTONDOWN,wc.MK_LBUTTON,pos)
        release=(wc.WM_LBUTTONUP,0,pos)
        if move=='click':
            # Match OK-WW's window message sequence. This does not raise the
            # window or direct physical clicks to the desktop.
            w.PostMessage(h,wc.WM_ACTIVATE,wc.WA_ACTIVE,0)
            if not safe():return False
            # Unreal reads the real cursor for UMG buttons, so a message-only
            # click misses cards, buttons and menus. Verified retries keep the
            # guarded path that re-reads the screen before pressing.
            if cfg.get('cursor_sync',True):
                if cfg.get('refresh') or cfg.get('card_retry') or cfg.get('coffee_retry'):
                    return cursor_message(h,x,y,pos,safe,target_exists,cfg.get('refresh'),
                                          cfg.get('card_retry',False),attempt,
                                          coffee_retry=cfg.get('coffee_retry',False))
                return cursor_click(h,x,y,pos,safe,target_exists,attempt)
            w.PostMessage(h,wc.WM_MOUSEMOVE,0,pos)
            time.sleep(COFFEE_SETTLE if cfg.get('coffee_click') else .065 if cfg.get('card_retry') else .035)
    else:
        return False
    if not safe():
        return False
    w.PostMessage(h,*press)
    try:
        if attempt is not None:attempt.pressed=True
        until=time.monotonic()+duration(move,cfg,.085)
        while time.monotonic()<until:
            if not safe():
                return False
            time.sleep(.012)
    finally:
        if target_exists():
            w.PostMessage(h,*release)
    return True
