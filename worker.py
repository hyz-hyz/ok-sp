from screen import Capture, locate, w, is_game, cv2, read_only, StaleFrame
from vision import Vision,Seen
from entry import STAGE_NAMES, recognize as recognize_entry
from viewport import Viewport, task_frame
from combat import Guard
from daily_vision import navigation, weekly_complete
from hotel import Hotel, room
from hotel_route import roster
from quest import Quest, LABELS, MOVES
from actions import Gate, perform, background_input, DEFAULTS, BasicAttack, background_combat
from simple_combat import Setup
import threading
import time
import logging
import pythoncom
from PySide6.QtCore import QObject, Signal

CLOCK=time.monotonic
class Worker(QObject):
    status=Signal(str)
    event=Signal(str)
    preview=Signal(object)
    objective=Signal(str)
    ocr_text=Signal(str)
    halted=Signal(str)

    def __init__(self):
        super().__init__()
        self.cfg=self.edition_config(DEFAULTS)
        self.live=False
        self.preparing=False
        self.checked=None
        self.combat_paused=False
        self.attack=BasicAttack()
        self.version=0
        self.exit=threading.Event()
        self.probe=False
        self.thread=threading.Thread(target=self.run,name='SilverPalace',daemon=True)

    def edition_config(self,cfg):
        return dict(cfg)

    def configure(self,cfg,live,prepare=False):
        # Keep a verified window across F8 pauses inside a run. A fresh
        # game window, disabling combat or a new setup request invalidates it.
        paused_hotel=self.cfg.get('hotel')
        if not cfg.get('auto_combat') or prepare or (self.live and not live and not paused_hotel):
            self.checked=None
        self.live=False
        self.preparing=False
        self.version+=1
        self.attack.release()
        self.cfg=self.edition_config(cfg)
        self.live=live
        self.preparing=prepare and not live and cfg.get('auto_combat',False)
        if not (live or self.preparing) or not cfg.get('auto_combat'):
            self.combat_paused=False

    def combat_focus(self,bg):
        if bg:self.attack.release()
        if not self.cfg.get('auto_combat') or not (self.live or self.preparing):return
        if self.combat_paused==bg:return
        self.combat_paused=bg
        self.event.emit('游戏已切至后台 · 自动战斗已暂停' if bg else
                        '自动战斗恢复 · 重新确认战斗画面')

    def cancel_setup(self):
        self.preparing=False
        self.combat_paused=False
        self.version+=1

    def check_combat(self,setup,cam,h,bg,layout,small,version):
        def valid():
            return (version==self.version and (self.live or self.preparing) and
                    not self.exit.is_set() and (w.GetForegroundWindow()!=h)==bg and
                    (not bg or background_combat(self.cfg)) and not read_only(h))
        if not valid():
            setup.suspend()
            return
        step=setup.observe(small,CLOCK())
        if step is None:
            self.status.emit('核对简化模式 · 请停在大世界、菜单或战斗设置页')
            self.exit.wait(.10)
            return
        if not valid():return
        if setup.ready:
            self.checked=h
            self.preparing=False
            message='已开启游戏辅助化解，简化进攻已开启 · '+('战斗时长按普攻' if self.live else '按 F8 启动助手')
            self.status.emit(message)
            self.event.emit(message)
            return
        def refresh():
            if not valid():return False
            img=cam.grab(h)
            if Viewport.detect(img)!=layout:return False
            fresh=task_frame(layout.frame(img))
            return setup.propose(fresh)==step
        options=dict(self.cfg,prepare_combat=True)
        dispatch=background_input if bg else perform
        if refresh() and dispatch(h,step.action,step.seen(),options,valid,layout):
            self.event.emit('自动战斗 · '+step.label)
            setup.record(step,CLOCK())

    def run(self):
        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
        try:
            self.loop()
        except Exception as e:
            logging.exception("Capture thread failed")
            self.halted.emit("初始化失败 · "+str(e))
        finally:
            pythoncom.CoUninitialize()

    def loop(self):
        cam=Capture()
        guard=Guard()
        attack=self.attack
        setup=Setup()
        hotel=Hotel()
        quest=Quest()
        prev_task=None
        h=0
        last=-1
        gate=Gate()
        vision=None
        update=0
        last_bg=None
        previous_layout=None
        try:
            while not self.exit.wait(.025):
                if not self.live and not self.preparing and not self.probe :
                    attack.release()
                    cam.close()
                    self.exit.wait(.09)
                    continue
                version=self.version
                cfg=self.cfg
                probe=self.probe
                self.probe=False
                if version!=last:
                    attack.release()
                    setup=Setup()
                    last=version
                    gate=Gate()
                    guard.reset()
                    quest=Quest()
                    hotel=Hotel()
                    prev_task=None
                try:
                    # A minimized game may stop rendering. Keep the verified window
                    # for restoration but release input and discard all pending cues.
                    if h and w.IsWindow(h) and w.IsIconic(h):
                        self.combat_focus(True)
                        last_bg=True
                        guard.reset()
                        gate=Gate()
                        setup.suspend()
                        quest.interrupt()
                        hotel.interrupt()
                        cam.close()
                        self.status.emit('游戏已最小化 · 自动战斗已暂停')
                        self.exit.wait(.15)
                        continue
                    if not h or not is_game(h):
                        attack.release()
                        setup=Setup()
                        self.checked=None
                        h=locate()
                        quest=Quest()
                        hotel=Hotel()
                        guard.reset()
                        gate=Gate()
                        if not h:
                            self.combat_focus(True)
                            cam.close()
                            self.status.emit('未找到游戏，请启动或还原白银之城')
                            self.exit.wait(.45)
                            continue
                    observing=read_only(h)
                    bg=w.GetForegroundWindow()!=h
                    bg_allowed=cfg['background'] and not observing and not probe
                    bg_combat=bg_allowed and background_combat(cfg)
                    self.combat_focus(bg and not bg_combat)
                    if bg!=last_bg:
                        attack.release()
                        setup.suspend()
                        gate=Gate()
                        quest.interrupt()
                        hotel.interrupt()
                        guard.reset()
                        last_bg=bg
                    if not probe and bg and not cfg["background"]:
                        self.status.emit("已布防 · 切回游戏后继续")
                        gate=Gate()
                        cam.close()
                        self.exit.wait(.16)
                        continue
                    if vision is None:
                        self.status.emit("正在载入中文识别模型…")
                        vision=Vision()
                    try:
                        raw=cam.grab(h)
                    except StaleFrame:
                        attack.release()
                        guard.reset()
                        quest.interrupt()
                        hotel.interrupt()
                        gate.hits=0
                        self.status.emit("画面暂停，等待新帧")
                        self.exit.wait(.35)
                        continue
                    except RuntimeError:
                        attack.release()
                        guard.reset()
                        quest.interrupt()
                        hotel.interrupt()
                        cam.close()
                        gate=Gate()
                        self.status.emit("等待新画面 · 若游戏已最小化，请还原窗口")
                        self.exit.wait(.6)
                        continue
                    stamp=CLOCK()
                    layout=Viewport.detect(raw)
                    if previous_layout is not None and previous_layout!=layout:
                        attack.release()
                        guard.reset()
                        gate=Gate()
                        setup.suspend()
                        quest.interrupt()
                        hotel.interrupt()
                    previous_layout=layout
                    raw=layout.frame(raw)
                    small=task_frame(raw)
                    stage=recognize_entry(raw,False,vision) if probe else None
                    if probe=='ocr' and stage.kind in ('auth','saved_login'):
                        self.ocr_text.emit(STAGE_NAMES[stage.kind])
                    elif probe=='ocr':
                        # Explicit, one-shot OCR. Exclude the UID strip, never log the text.
                        rows=vision.words(small,0,0,1280,673,.78,1.25)
                        self.ocr_text.emit('  ·  '.join(s for s,_,_ in rows) or '当前画面未识别出文字')
                    battle=guard.observe(small,stamp,cfg['dodge_ms'] if cfg['dodge'] else 0,
                                         prompts_only=cfg.get('auto_combat',False))
                    task_seen=None
                    auto=cfg.get('auto_combat',False)
                    hotel_on=cfg.get('hotel',False)
                    if bg and auto and not probe and not observing and not bg_combat:
                        attack.release()
                        guard.reset()
                        hotel.interrupt()
                        self.status.emit('自动战斗已暂停 · 等待切回游戏')
                        self.exit.wait(.14)
                        continue
                    need_setup=auto and not probe and (self.preparing or self.checked!=h)
                    if need_setup and hotel_on and small is not None:
                        # The room HUD proves location, never the state of 辅助化解.
                        # Do not enter a fight with unchecked in-game defense.
                        gray=cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
                        if battle or room(gray) or roster(gray):
                            attack.release()
                            hotel.interrupt()
                            setup.suspend()
                            self.status.emit('旅馆已暂停 · 请回大世界核对简化模式和辅助化解，或打开战斗设置页')
                            self.exit.wait(.14)
                            continue
                    if need_setup:
                        attack.release()
                        if observing:
                            raise RuntimeError('请用管理员版助手核对简化模式')
                        if battle:
                            self.status.emit('等待退出战斗后核对简化模式')
                            self.exit.wait(.18)
                        else:
                            self.check_combat(setup,cam,h,bg,layout,small,version)
                        continue
                    allowed=lambda: not observing and self.live and version==self.version and not self.exit.is_set()
                    basic=bool(auto and (not bg or bg_combat) and battle)
                    if not battle and attack.locked:
                        state=navigation(small)
                        stage=room(cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)) if hotel_on else ''
                        if state=='world' or (stage and stage!='lobby') or weekly_complete(small):
                            attack.end_battle()
                        elif (auto and not state and not probe and not observing and CLOCK()-stamp<.16
                              and attack.sustain(h,bg,allowed,layout,cfg)):
                            continue
                    if not basic or observing or probe:attack.release()
                    quest_on=cfg.get('quest',False) and not hotel_on
                    controller=quest
                    if probe and stage.kind in STAGE_NAMES:
                        seen=Seen(STAGE_NAMES[stage.kind],point=tuple(2*n for n in stage.point))
                    elif hotel_on:
                        controller=hotel
                        picture=small if raw.shape[1]>=1280 else None
                        seen=task_seen=hotel.observe(picture,battle,vision,cfg,stamp)
                        if hotel.result_hits>=2 and self.live and version==self.version and not probe:
                            attack.release()
                            self.live=False
                            self.halted.emit('希尔伯特旅馆已到退房页，任务结束，请手动结算')
                            continue
                        # Keep the hotel objective, progress and warning checks even
                        # when the game's simplified rotation handles skills.
                        basic=basic and (seen.action=='attack' or
                                         ((attack.held or attack.posted) and battle[0].startswith('按键提示')
                                          and seen.label.endswith(battle[0])))
                        if not basic:attack.release()
                    elif auto and battle:
                        title,point,react=battle
                        quest.interrupt()
                        seen=Seen('简化模式 · 长按普攻' if title=='战斗中' else title,
                                  react if react and cfg.get(react) else '',point)
                    elif battle:
                        title,point,react=battle
                        seen=Seen(title,react if react and cfg[react] else '',point)
                        quest.last=None
                        quest.scene='战斗中 · 暂停寻路'
                        if quest_on and cfg['quest_fight'] and title=='战斗中':
                            task_seen=quest.combat(small,vision,stamp)
                            if task_seen:seen=task_seen
                    else:
                        quest.goal=''
                        quest.combat_hits=0
                        quest.last_combat=-10
                        pending=gate.pending>stamp
                        if quest_on and not pending:
                            task_seen=quest.scan(raw,vision,cfg,stamp,bg,probe=probe)
                        if task_seen:
                            seen=task_seen
                            gate=Gate()
                        else:
                            quest.last=None
                            seen=vision.scan(raw,cfg,pending)
                    if hotel_on or quest_on:
                        if hotel_on:
                            current=seen.label.split(' · 普攻')[0]
                        elif quest_on:
                            current=quest.scene or '等待任务追踪栏'
                        if prev_task!=current:
                            self.objective.emit(current)
                            prev_task=current
                    mode=("后台" if bg else "前台")+("仅识别" if observing or probe else "运行")
                    self.status.emit(f"{mode} · {cam.method} · {seen.label} / {layout.label}")
                    if probe or stamp>=update:
                        pic=cv2.resize(raw,(640,360),interpolation=cv2.INTER_AREA)
                        pic[337:,:139]=0
                        if seen.point and cfg.get('show_marks',True):
                            x,y=[i//4 for i in seen.point]
                            cv2.circle(pic,(x,y),12,(132,240,76),2)
                        self.preview.emit(pic)
                        update=stamp+.6
                    if probe:
                        guard.reset()
                        quest.interrupt()
                        hotel.interrupt()
                        self.event.emit("仅识别    "+seen.label)
                        continue
                    if observing:
                        guard.reset()
                        quest.interrupt()
                        hotel.interrupt()
                        if not battle:self.exit.wait(.19)
                        continue
                    if not allowed() or CLOCK()-stamp>.85 or (w.GetForegroundWindow()!=h)!=bg:
                        attack.release()
                        gate.hits=0
                        guard.reset()
                        quest.interrupt()
                        hotel.interrupt()
                        continue
                    if basic:
                        gate=Gate()
                        if CLOCK()-stamp>=.16:
                            attack.release()
                            continue
                        holding=attack.update(h,bg,allowed,layout,cfg)
                        if seen.action not in ('guard','dodge'):continue
                        cfg=dict(cfg,holding_attack=holding)
                    if hotel_on:
                        move=seen.action if CLOCK()-stamp<(.16 if battle else .4) else None
                    elif battle:
                        gate=Gate()
                        move=seen.action if CLOCK()-stamp<.16 else None
                    elif task_seen:
                        move=controller.choose(seen,CLOCK()) if CLOCK()-stamp<.50 else None
                    else:
                        move=gate.choose(seen,cfg,CLOCK())
                    dispatch=background_input if bg else perform
                    if bg and move in ('attack','guard','dodge'):
                        if not (bg_allowed and battle):continue
                        cfg=dict(cfg,verified_battle=True)
                    if move and dispatch(h,move,seen,cfg,allowed,layout):
                        # Prompt reactions are already debounced by Guard.
                        if not basic:
                            if task_seen:controller.record(seen,CLOCK())
                            else:gate.record(seen,move,CLOCK())
                        name={**LABELS,'hotel_card':'按 1','hold':'长按左键','Space':'空格','guard':'右键化解','dodge':'Shift 闪避'}[move]
                        if move not in MOVES and move!='attack':
                            self.event.emit(('后台投递    ' if bg else '前台    ')+seen.label+'    →    '+name)
                    if not battle:
                        if hotel_on and hotel.route.in_menu:self.exit.wait(.015)
                        else:self.exit.wait(.055 if task_seen else (.13 if seen.label.startswith('探索') else .19))
                except Exception as e:
                    attack.release()
                    self.preparing=False
                    cam.close()
                    logging.exception("Probe or input error")
                    self.live=False
                    self.halted.emit(str(e))
        finally:
            attack.release()
            cam.close()
