import os,sys,time,json,logging,traceback,ctypes
from pathlib import Path
ROOT=Path(__file__).resolve().parent
# PyAppify stores the Standard checkout and its ignored user files here.
PACKAGED=(ROOT.name=='working' and ROOT.parent.name=='ok-sp' and ROOT.parent.parent.name=='apps')
HOME=CONFIG=ROOT
LOGS=RUNTIME=ROOT/'runtime'
os.chdir(HOME)
for directory in (CONFIG,LOGS,RUNTIME):
    directory.mkdir(exist_ok=True)
if sys.stdout is None or PACKAGED:
    sys.stdout=sys.stderr=open(LOGS/'assistant.log',"a",encoding="utf-8",buffering=1)
from screen import w, is_game, locate, read_only
from actions import down, DEFAULTS
from worker import Worker
from coffee import Coffee
from daily import Daily
from daily_vision import Plan as DailyPlan, DEFAULT_NAME, DEFAULT_BUDGET
from entry import AUTH,STOP
import launcher_ui
from race import RacePlan
from vine import VinePlan
from vine_rules import DEFAULT_STRATEGY
from affairs import Plan
from panel_kit import Shell
import psutil
from PySide6.QtCore import Qt,QTimer,Signal,QLockFile
from PySide6.QtGui import QPixmap,QImage,QIcon
from PySide6.QtWidgets import QApplication,QMessageBox
from qfluentwidgets import FluentIcon, Theme, setTheme
import dashboard
from update_ui import Updates

class Panel(Shell):

    def __init__(self):
        super().__init__()
        icon_path=ROOT/'icons/ok-sp.ico'
        self.brand_icon=QIcon(str(icon_path)) if icon_path.is_file() else None
        self.setWindowTitle("OK-SP  ·  白银之城助手  ·  "+"标准版")
        self.worker=Worker()
        self.daily=Daily()
        self.entering=False
        self.coffee=Coffee()
        self.brewing=False
        self.advice_only=False
        self.racing=False
        self.running=False
        self.hotel_active=False
        self.buttons={}
        self.prev={}
        self.cfgpath=CONFIG/'settings-standard.json'
        cfg=dict(DEFAULTS,theme='dark',launcher_path='',launcher_setup_done=False,entry_record=True,daily_name=DEFAULT_NAME,daily_tier=0,
                 check_updates=True,daily_launch=True,daily_estate=False,daily_rewards=True,daily_coffee=True,daily_food=True,capture_preference="WGC",show_marks=True,monthly_prompt=True,
                 daily_spend=False,daily_double=True,daily_budget=DEFAULT_BUDGET,
                 daily_auto_combat=True,vine_auto_enter=True,vine_strategy=DEFAULT_STRATEGY,cafe_entry_restore=False)
        legacy=False
        try:
            data=json.loads(self.cfgpath.read_text(encoding='utf8'))
            legacy=isinstance(data,dict) and 'launcher_path' in data and 'launcher_setup_done' not in data
            cfg.update({k:v for k,v in data.items() if k in cfg and type(v)==type(cfg[k])})
            if 'cursor_sync' not in data and isinstance(data.get('vine_restore'),bool):
                # The old per-feature switch was the only cursor control.
                cfg['cursor_sync']=data['vine_restore']
            if 'daily_rewards' not in data:
                # Preserve an explicit opt-out when consolidating older reward choices.
                cfg['daily_rewards']=all(data.get(k,True) is True for k in ('daily_stages','daily_gifts','daily_pass'))
        except Exception:pass
        if cfg['theme'] not in dashboard.THEMES:cfg['theme']='dark'
        launcher_ui.load_preferences(self,cfg,legacy)
        dashboard.setup(self,cfg)
        from window_panel import WindowPanel,configure
        configure(self,cfg)
        self.window_panel=WindowPanel(self,LOGS)
        self.worker.ocr_text.connect(self.display_ocr)
        self.updates=Updates(self,PACKAGED)
        self.daily.progress.connect(self.entry_note)
        self.daily.login_required.connect(self.prompt_login)
        self.daily.finished.connect(self.entry_done)
        self.worker.objective.connect(self.goal.setText)
        self.worker.objective.connect(self.task_state.setText)
        self.note("后台向目标窗口发送消息。游戏可能忽略输入，请勿最小化。")
        if read_only(locate()):
            self.note("游戏权限较高，当前仅能识别。请右键以管理员身份运行 ok-sp.exe。" if PACKAGED
                      else "游戏权限较高，当前仅能识别。请改用管理员快捷方式。")
            self.status.setText("仅可识别  ·  游戏以管理员权限运行")
        self.worker.status.connect(self.status.setText)
        self.worker.status.connect(self.summary.setText)
        self.worker.event.connect(self.note)
        self.worker.halted.connect(self.halt)
        self.worker.preview.connect(self.picture)
        self.coffee.finished.connect(self.coffee_done)
        self.coffee.preview.connect(self.picture)
        self.coffee.event.connect(self.coffee_note)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.keys)
        self.timer.start(28)
        self.window_monitor=QTimer(self)
        self.window_monitor.timeout.connect(self.refresh_window)
        self.window_monitor.start(1000)
        self.sync()
        self.refresh_window()
        self.worker.thread.start()

    def change_theme(self,*_):
        theme=self.theme_selector.currentData()
        setTheme(dashboard.THEMES[theme],save=False)
        self.recolor()
        self.save_config()

    def system_theme(self,scheme):
        if self.theme_selector.currentData()=='system':
            setTheme(Theme.DARK if scheme==Qt.ColorScheme.Dark else Theme.LIGHT,save=False)
            self.recolor()

    def open_window_panel(self):
        self.window_panel.open_panel()

    def display_ocr(self,text):
        self.ocr_result.setText(text)
        self.ocr_result.show()

    def refresh_window(self):
        h=locate()
        if not h:
            state,color='未连接','#888b97'
        elif read_only(h):
            state,color='仅识别','#dc9c39'
        elif w.GetForegroundWindow()==h:
            state,color='前台','#2ac88a'
        else:
            state,color='后台','#4299ed'
        if self.connection.text()!=state:
            self.connection.setText(state)
            self.dot.setStyleSheet('QLabel[ink]{color:'+color+'}')
        if hasattr(self,'window_panel') and self.window_panel.isVisible():
            self.window_panel.status.setText(state)
        self.refresh_power()

    def refresh_power(self):
        stop=self.brewing or self.entering or self.worker.preparing or self.hotel_active
        title='停止任务' if self.brewing or self.entering or self.hotel_active else '停止检查' if stop else '暂停助手' if self.running else '启动助手'
        if self.power_text.text()!=title:
            self.power_text.setText(title)
            self.power_icon.symbol=FluentIcon.PAUSE_BOLD if self.running or stop else FluentIcon.POWER_BUTTON
            self.power_icon.refresh()
        self.start.setAccessibleName(title+' F8')
        self.summary.setText(self.status.text())

    def power(self):
        if self.entering:
            self.daily.stop.set()
            return
        if self.worker.preparing and not self.brewing:
            self.worker.cancel_setup()
            self.status.setText('已停止战斗设置检查')
            self.refresh_power()
        else:
            self.toggle()

    def picture(self,img):
        q=QImage(img.data,640,360,img.strides[0],QImage.Format_BGR888)
        self.pic.setPixmap(QPixmap.fromImage(q).scaled(480,270,Qt.KeepAspectRatio,Qt.SmoothTransformation))

    def note(self,msg):
        self.events.insertItem(0,time.strftime("%H:%M:%S")+"     "+msg)
        if self.events.count()>80:self.events.takeItem(80)

    def sync(self,*_):
        if self.entering:return
        cfg=self.worker.edition_config(DEFAULTS)
        cfg.update({k:v.isChecked() for k,v in self.buttons.items()})
        cfg.update(capture_preference=self.capture_preference,show_marks=self.show_marks,hotel=self.hotel_active,
                   cursor_sync=self.cursor_sync)
        cfg['combat_background']=cfg['background']
        cfg['dodge_ms']=self.delay.value()
        cfg['hotel_click_ms']=self.hotel_delay.value()
        self.delay.setEnabled(cfg['dodge'] and not self.brewing)
        for key in ('navigate','quest_fight'):
            self.buttons[key].setEnabled(cfg['quest'] and not self.brewing)
        editable=not (self.brewing or self.hotel_active)
        self.buttons['hotel_start'].setEnabled(editable)
        self.buttons['hotel_route'].setEnabled(editable and cfg['hotel_start'])
        self.hotel_delay.setEnabled(editable and cfg['hotel_start'] and cfg['hotel_route'])
        if cfg['auto_combat']:
            self.buttons['quest_fight'].setEnabled(False)
            cfg['quest_fight']=False
        if cfg['hotel']:
            self.goal.setText('希尔伯特旅馆 · '+('请显示选角页或房间进度，商店和结算由你操作。'
                              if cfg['hotel_start'] and cfg['hotel_route'] else '请显示房间进度，选卡和选门由你操作。'))
        else:
            self.goal.setText('等待任务追踪栏' if cfg['quest'] else '可点击「仅识别一次」核对游戏画面。')
        self.task_state.setText(self.goal.text())
        prepare=cfg['auto_combat'] and self.sender() is self.buttons['auto_combat'] and not self.brewing
        if self.hotel_active:
            for key in self.tasks.spec:
                if key in self.buttons and key!='auto_combat':cfg[key]=False
        self.worker.configure(cfg,self.running,prepare)
        if prepare:
            self.note('检查简化模式 · 辅助化解开 · 四项进攻辅助开 · F8 中止')
            self.status.setText('正在核对战斗设置 · 请停在大世界或战斗设置页')
        self.input_mode.setText('PostMessage' if cfg['background'] else 'SendInput')
        self.tasks.refresh()
        self.refresh_power()
        self.save_config()

    def save_config(self,*_):
        if '--self-test' in sys.argv:return
        cfg=dict(self.worker.cfg,theme=self.theme_selector.currentData(),check_updates=self.auto_update.isChecked(),
                 launcher_path=self.launcher_path,launcher_setup_done=self.launcher_setup_done,
                 entry_record=self.entry_record.isChecked(),
                 daily_name=self.daily_name.currentData(),daily_tier=self.daily_tier.currentIndex(),
                 daily_launch=self.daily_launch.isChecked(),daily_estate=self.daily_estate.isChecked(),
                 daily_spend=self.daily_spend.isChecked(),
                 daily_rewards=self.daily_rewards.isChecked(),daily_double=self.daily_double.isChecked(),
                 daily_coffee=self.daily_coffee.isChecked(),daily_food=self.daily_food.isChecked(),
                 monthly_prompt=self.monthly_prompt.isChecked(),
                 cursor_sync=self.cursor_sync,
                 daily_auto_combat=self.daily_auto_combat.isChecked(),
                 vine_strategy=self.vine_strategy.currentData(),
                 vine_auto_enter=self.vine_enter.isChecked(),
                 cafe_entry_restore=self.cafe_entry_restore.isChecked(),
                 daily_budget=self.daily_budget_preference)
        cfg.pop('combat_background',None)
        cfg.pop('hotel',None)
        if self.hotel_active:
            for key in self.tasks.spec:
                if key in self.buttons:cfg[key]=self.buttons[key].isChecked()
        cfg['quest_fight']=self.buttons['quest_fight'].isChecked()
        self.cfgpath.write_text(json.dumps(cfg,indent=2),encoding='utf8')

    def toggle_hotel(self):
        if self.entering or self.brewing:return
        if self.hotel_active:
            self.hotel_active=self.running=False
            for widget in self.hotel_locked:widget.setEnabled(True)
            self.hotel_locked=[]
            text='希尔伯特旅馆已停止 · 点击运行任务可再次接手'
        else:
            self.worker.cancel_setup()
            self.hotel_active=self.running=True
            self.hotel_locked=[w for w in (self.brew,self.cafe_claim,self.race_only,self.race_claim,
                               self.daily_go,self.vine_go,self.vine_tip,
                               *(self.buttons[k] for k in self.tasks.spec if k in self.buttons))
                               if w.isEnabled()]
            for widget in self.hotel_locked:widget.setEnabled(False)
            text='希尔伯特旅馆已启动 · 请勿最小化游戏，F8 停止'
        self.hotel_go.setText('停止任务    F8' if self.hotel_active else '运行任务')
        self.hotel_go.symbol=FluentIcon.PAUSE if self.hotel_active else FluentIcon.PLAY_SOLID
        self.hotel_go.refresh()
        self.sync()
        self.hotel_status.setText(text)
        self.status.setText(text)
        self.refresh_power()
        self.note(text)

    def toggle(self):
        if self.hotel_active:
            self.toggle_hotel()
            return
        if self.entering:
            self.daily.stop.set()
            return
        if self.brewing:
            self.coffee.stop.set()
            return
        self.running=not self.running
        self.sync()
        self.status.setText("已启动 · 等待游戏画面" if self.running else "已暂停  ·  不发送按键")
        self.refresh_power()
        self.note("已启动" if self.running else "已暂停")

    def daily_uses_items(self):
        return self.daily_spend.isChecked() or self.daily_exit.isChecked() or (self.daily_rewards.isChecked() and
                (self.daily_coffee.isChecked() or self.daily_food.isChecked()))

    def daily_limit(self):
        if not self.daily_spend.isChecked():return 0
        return self.daily_budget.value()

    def start_daily(self):
        if self.hotel_active:return
        if self.entering:
            self.daily.stop.set()
            return
        try:
            plan=DailyPlan(launch=self.daily_launch.isChecked(),estate=self.daily_estate.isChecked(),
                           rewards=self.daily_rewards.isChecked(),
                           coffee=self.daily_coffee.isChecked(),consumable=self.daily_food.isChecked(),
                           exit_after=self.daily_exit.isChecked(),monthly_prompt=self.monthly_prompt.isChecked(),
                           group=self.daily_group.currentText(),name=self.daily_name.currentData(),
                           tier=self.daily_tier.currentIndex(),double=self.daily_double.isChecked(),
                           budget=self.daily_limit(),
                           auto_combat=self.daily_auto_combat.isChecked(),
                           background=self.buttons['background'].isChecked(),
                           guard=self.buttons['guard'].isChecked(),dodge=self.buttons['dodge'].isChecked(),
                           dodge_ms=self.delay.value(),cursor_sync=self.cursor_sync)
        except ValueError as exc:
            self.entry_note(str(exc))
            return
        if self.brewing:return
        if self.running:self.toggle()
        self.worker.cancel_setup()
        self.entering=True
        self.entry_controls=[w for w in (*self.shared_controls(),self.delay,self.brew,
            self.race_only,self.race_claim,self.vine_go,*self.vine_options) if w.isEnabled()]
        for control in self.entry_controls:control.setEnabled(False)
        self.daily_go.setEnabled(True)
        self.daily_go.setText('停止任务    F8')
        self.refresh_power()
        self.tasks.refresh()
        self.entry_note(' → '.join(name for enabled,name in (
            (plan.launch,'登录'),(plan.budget,f'历练上限 {plan.budget} 点'),
            (plan.estate,'一键派遣'),(plan.rewards,'日常领奖')) if enabled))
        folder=RUNTIME/'entry' if self.entry_record.isChecked() else None
        if self.daily.begin(plan,self.launcher_path,folder) is False:
            self.entry_done('上一轮日常正在结束，请稍后再点「运行任务」')

    def prompt_login(self):
        if self.entering and not self.daily.stop.is_set():
            QApplication.alert(self,15000)
            QApplication.beep()

    def entry_note(self,text):
        print(time.strftime('%Y-%m-%d %H:%M:%S'),'每日任务',text,flush=True)
        self.daily_status.setText(text)
        self.status.setText(text)
        self.summary.setText(text)
        self.note('日常 · '+text)

    def task_stopped(self,manual=False):
        # A worker can see F8 before the panel's next hotkey poll. Consume
        # that edge here so it cannot start the assistant all over again.
        if down(0x77):
            self.prev[0x77]=True
            return
        if not manual and (self.isMinimized() or not self.isActiveWindow()):
            QApplication.alert(self,15000)

    def entry_done(self,text):
        was_running=self.entering
        self.entering=False
        for control in self.entry_controls:control.setEnabled(True)
        self.daily_go.setText('运行任务')
        self.daily_exit.setChecked(False)
        self.sync()
        self.entry_note(text)
        if self.daily.close_assistant and not self.daily.stop.is_set():
            self.close()
            return
        if was_running:
            self.task_stopped(self.daily.stop.is_set() or text==STOP)
            if not self.daily.stop.is_set() and (text==AUTH or '需要手动' in text):
                QApplication.beep()

    def cafe_hint(self,*_):
        claim=self.cafe_claim.isChecked()
        self.budget.setEnabled(claim and not self.brewing and not self.entering)
        if not claim:
            count=self.rounds.value()
            replay='中途成功则跳过奖励，失败则退出重开。' if count>1 else ''
            self.fee_hint.setText(f'制作 {count} 局，{replay}从待领奖页启动会跳过旧奖励。最后停在结算页，不消耗空闲行程。')
            return
        peak=self.cafe_mode.currentData()=='peak'
        self.budget.setMinimum(2 if peak else 20)
        self.budget.setSingleStep(2 if peak else 20)
        self.fee_hint.setText(('每份消耗 2 点，按剩余预算减份。' if peak else '每局消耗 20 点，自动选择末关。')+'核对本次预算后点「开始制作」。')

    def start_race(self,claim):
        self.toggle_coffee(race=RacePlan(claim,self.race_course.currentData()))

    def vine_hint(self,*_):
        paid=self.vine_claim.isChecked()
        rounds=self.vine_rounds.value()
        self.vine_budget.setEnabled(paid and rounds>0 and not self.brewing)
        self.vine_rounds.setEnabled(not self.brewing)
        total=self.vine_budget.value()
        if paid:
            retry='失败领奖后继续原关卡。' if self.vine_retry.isChecked() else '失败领奖后停止。'
            if rounds==0:
                self.vine_fee.setText('开局次数为 0，忽略体力预算。胜负都领，空闲行程不足 5 点时自动暂停。'+retry)
                return
            text=(f'本次最多消耗 {total} 点空闲行程，最多 {total//5} 份。不限制开局次数，余额不足一份时停止。'+retry
                  if total%5==0 else '体力预算必须为 5 的倍数，请调整后再开始。')
            self.vine_fee.setText(text)
            return
        count=rounds or VinePlan.MAX_ROUNDS
        fee='输赢都算一次，跳过体力奖励，消耗 0 点空闲行程。'
        retry=('失败后用剩余次数重试。' if self.vine_retry.isChecked() else '失败即停止。') if count>1 else '只打一次，结束即停。'
        self.vine_fee.setText(f'{self.vine_mode.currentText()}，最多 {count} 次。'+retry+fee)

    def start_vine(self,advice=False):
        if self.brewing:
            self.coffee.stop.set()
            return
        paid=self.vine_claim.isChecked() and not advice
        rounds=1 if advice else self.vine_rounds.value()
        budget=self.vine_budget.value() if paid and rounds else 0
        if budget%5:
            self.vine_status.setText('体力预算必须为 5 的倍数，尚未启动')
            return
        job=VinePlan(rounds=rounds,strategy=self.vine_strategy.currentData(),
                     shop=not advice,claim=paid,advice=advice,
                     cursor_sync=self.cursor_sync and not advice,
                     advance=self.vine_mode.currentData()=='advance' and not advice,
                     retry_loss=self.vine_retry.isChecked(),
                     auto_enter=self.vine_enter.isChecked() and not advice,
                     budget=budget)
        self.toggle_coffee(vine=job)

    def shared_controls(self):
        items=[self.hotel_go,self.monthly_prompt,self.hotel_delay,self.daily_go,*self.daily_options,self.entry_record,self.entry_browse,self.probe_button,self.cafe_claim,self.cafe_entry_restore,self.rounds,self.budget,self.cafe_mode,self.race_course,*self.buttons.values()]
        return items

    def toggle_coffee(self,*,race=None,vine=None):
        if self.entering or self.hotel_active:return
        if self.brewing:
            self.coffee.stop.set()
            return
        if self.running:self.toggle()
        self.worker.cancel_setup()
        self.brewing=True
        self.delay.setEnabled(False)
        self.racing=race is not None
        self.race_only.setEnabled(self.racing)
        self.race_claim.setEnabled(False)
        self.brew.setEnabled(not self.racing and not vine)
        for item in self.vine_options:item.setEnabled(False)
        self.vine_go.setEnabled(bool(vine))
        if vine:
            self.vine_go.setText('停止闯关    F8')
            self.vine_status.setText('正在读取手牌…' if vine.advice else '正在识别红藤秘弈当前进度…')
        elif self.racing:
            self.race_only.setText('停止竞赛    F8')
        else:
            self.brew.setText("停止咖啡工坊    F8")
        for item in self.shared_controls():
            item.setEnabled(False)
        self.tasks.refresh()
        self.refresh_power()
        self.cafe_log.clear()
        plan=vine or race
        self.vine_active=bool(vine)
        self.advice_only=bool(vine and vine.advice)
        self.coffee_note("正在识别当前进度 · F8 可随时停止" if vine and not vine.advice
                         else "等待游戏画面 · F8 可随时停止")
        if vine:
            plan_text=('忽略体力预算 · 胜负都领 · 不足 5 点暂停' if vine.until_empty else
                       f'体力预算 {vine.budget} 点 · 胜负都领' if vine.budget else
                       f'最多开局 {vine.max_starts} 次 · 不消耗体力')
            self.note('仅分析当前手牌' if vine.advice else
                      f'红藤秘弈 · {self.vine_mode.currentText()} · {plan_text}')
        elif self.racing:
            self.coffee_note(self.race_course.currentText()+" · 一场 · "+("领奖消耗 25 点体力" if race.claim else "不自动领取"))
        else:
            budget=self.budget.value() if self.cafe_claim.isChecked() else 0
            plan=Plan(self.cafe_mode.currentData(),self.rounds.value(),budget,
                      retry_cursor=self.cafe_entry_restore.isChecked())
            fee=f'体力上限 {budget} 点' if budget else '不领取奖励'
            self.note(f'{self.cafe_mode.currentText()} · 最多 {plan.rounds} 局 · {fee}')
        self.coffee.start(self.buttons["background"].isChecked(),plan,self.cursor_sync)

    def coffee_note(self,text):
        self.note(text)
        if PACKAGED and text.startswith(('入口复核','制作复核','点击复核','中途接手')):
            print(time.strftime('%Y-%m-%d %H:%M:%S'),'咖啡工坊',text,flush=True)
        if getattr(self,'vine_active',False) and '仅提示 ·' not in text:
            if PACKAGED and text.startswith(('桌边服务','选牌复核','识别复核','印章复核','回合 ')):
                print(time.strftime('%Y-%m-%d %H:%M:%S'),'红藤秘弈',text,flush=True)
            self.vine_status.setText(text)
        self.cafe_log.insertItem(0,time.strftime("%H:%M:%S")+"    "+text)
        if self.cafe_log.count()>80:self.cafe_log.takeItem(80)
        self.status.setText(("红藤 · " if getattr(self,'vine_active',False) else "骑术 · " if self.racing else "工坊 · ")+text[:42])

        self.refresh_power()

    def coffee_done(self,text):
        if PACKAGED and not self.vine_active and not self.racing:
            print(time.strftime('%Y-%m-%d %H:%M:%S'),'咖啡工坊',text,flush=True)
        if PACKAGED and self.vine_active:
            print(time.strftime('%Y-%m-%d %H:%M:%S'),'红藤秘弈',text,flush=True)
        was_running=self.brewing
        self.brewing=False
        self.vine_go.setText('自动闯关')
        self.vine_go.setEnabled(True)
        for item in self.vine_options:item.setEnabled(True)
        self.vine_hint()
        self.delay.setEnabled(self.buttons["dodge"].isChecked())
        self.brew.setText('开始制作')
        self.race_only.setText('只比赛，不领奖')
        for button in (self.brew,self.race_only,self.race_claim):
            button.setEnabled(True)
        for item in self.shared_controls():
            item.setEnabled(True)
        self.cafe_hint()
        self.sync()
        self.coffee_note(text)
        self.vine_active=False
        self.racing=False
        if was_running:self.task_stopped(self.coffee.stop.is_set() or self.advice_only)

    def halt(self,msg):
        was_running=self.running
        hotel=self.hotel_active
        if self.running:self.toggle()
        if hotel:self.hotel_status.setText(msg)
        self.status.setText(msg[:110])
        self.note(msg[:65])
        if was_running:self.task_stopped()

    def keys(self):
        if self.updates.installing or (QApplication.activeModalWidget() and not self.updates.busy()):return
        self.worker.attack.watch()
        self.daily.attack.watch()
        paused=self.worker.combat_paused and (self.running or self.worker.preparing)
        if paused!=getattr(self,'combat_was_paused',False):
            self.combat_was_paused=paused
            self.combat_state.setText('自动战斗已暂停 · 切回游戏并确认战斗画面后继续。' if paused else
                                      dashboard.COMBAT_HINT)
        for vk in (0x77,):
            now=down(vk)
            edge=now and not self.prev.get(vk,False)
            self.prev[vk]=now
            if not edge:continue
            if vk==0x77 and (self.entering or self.worker.preparing or self.brewing or self.running or self.isActiveWindow() or is_game(w.GetForegroundWindow())):
                self.power()

    def probe(self):
        self.worker.probe=True

    def closeEvent(self,event):
        if self.updates.installing:
            event.ignore()
            return
        self.updates.shutdown()
        self.daily.stop.set()
        self.daily.attack.release()
        if self.daily.thread:self.daily.thread.join(2)
        self.worker.live=False
        self.worker.cancel_setup()
        self.worker.attack.release()
        self.coffee.stop.set()
        if self.coffee.thread:self.coffee.thread.join(2)
        self.worker.exit.set()
        self.worker.live=False
        self.worker.thread.join(3)
        event.accept()

def check_portable(app,win):
    """Exercise the shipped UI and OCR without polling hotkeys or capturing the game."""
    from vision import Vision
    from PySide6.QtGui import QPainter,QFont
    import numpy as np
    win.timer.stop()
    win.window_monitor.stop()
    win.setAttribute(Qt.WA_DontShowOnScreen)
    win.show()
    app.processEvents()
    if win.running or not win.worker.thread.is_alive() or win.grab().isNull():
        raise RuntimeError("标准版窗口初始化失败")
    image=QImage(540,120,QImage.Format_BGR888)
    image.fill(Qt.black)
    painter=QPainter(image)
    painter.setFont(QFont("Microsoft YaHei UI",32))
    painter.setPen(Qt.white)
    painter.drawText(36,84,"白银之城助手")
    painter.end()
    pixels=np.frombuffer(image.bits(),np.uint8).reshape(120,540,3)
    words=Vision().words(pixels,0,0,540,120)
    if not any("白银之城" in text for text,_,_ in words):
        raise RuntimeError("中文识别自检失败")
    print("OK-SP 自检通过",win.windowTitle(),words[0][0],flush=True)


if __name__=='__main__':
    if PACKAGED:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('OKSP.Standard')
    app=QApplication(sys.argv)
    lock=QLockFile(str(RUNTIME/'app.lock'))
    if not lock.tryLock(50):
        if '--self-test' in sys.argv:sys.exit(2)
        QMessageBox.information(None,"OK-SP","白银之城助手已运行。请在任务栏切换窗口。")
        sys.exit(0)
    win=Panel()
    if '--self-test' in sys.argv:
        try:
            check_portable(app,win)
        finally:
            win.close()
            lock.unlock()
        sys.exit(0)
    win.show()
    if '--daily' in sys.argv and '--test' not in sys.argv:
        QTimer.singleShot(2500,win.start_daily)
    for arg in sys.argv:
        if arg.startswith('--coffee-rounds=') and '--test' not in sys.argv:
            win.rounds.setValue(int(arg.split('=',1)[1]))
        if arg.startswith('--coffee-budget=') and '--test' not in sys.argv:
            win.budget.setValue(int(arg.split('=',1)[1]))
        if arg.startswith('--coffee-mode=') and '--test' not in sys.argv:
            win.cafe_mode.setCurrentIndex(win.cafe_mode.findData(arg.split('=',1)[1]))
    if '--coffee-claim' in sys.argv and '--test' not in sys.argv:
        win.cafe_claim.setChecked(True)
    if '--coffee' in sys.argv and '--test' not in sys.argv:
        QTimer.singleShot(2500,win.toggle_coffee)
    if '--test' not in sys.argv:
        launcher_ui.choose_launcher(win,first=True)
        QTimer.singleShot(1600,win.updates.startup)
    if '--test' in sys.argv:
        def finish():
            print(win.status.text(),win.worker.thread.is_alive(),win.size())
            win.grab().save(str(RUNTIME/'panel.png'))
            win.close()
        win.probe()
        QTimer.singleShot(6200,finish)
    app.exec()
    lock.unlock()
