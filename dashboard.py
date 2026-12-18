"""OK-SP task views and local tools for the Standard edition."""
import json
import os
from pathlib import Path

import psutil
from update_ui import VERSION, RELEASES
from actions import DEFAULTS
from race_vision import COURSES
from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout
from qfluentwidgets import (FluentIcon as Icon, ComboBox, SpinBox, ListWidget,
                            Theme, setTheme, setThemeColor)
from panel_kit import (Button, Glyph, label, caption, layout, surface, scroll, toggle, rule)
from task_view import Tasks
from vine import VinePlan
from vine_rules import DEFAULT_STRATEGY,STRATEGIES

ROOT = Path(__file__).resolve().parent
THEMES = {'dark':Theme.DARK, 'light':Theme.LIGHT, 'system':Theme.AUTO}
COMBAT_HINT = '跟随「后台运行」设置。开战时按一次鼠标中键锁定，按住左键直到战斗结束。最小化暂停，F8 停止。游戏设置会保留。'


def line(container, space=12):
    row=QHBoxLayout()
    row.setSpacing(space)
    container.addLayout(row)
    return row


def card(stack):
    item=surface()
    stack.addWidget(item)
    return layout(item, margins=(18,15,18,15), gap=12)


def form(stack, icon, title, summary='', widget=None):
    row=line(stack,14)
    row.addWidget(Glyph(icon, 'manual', 19))
    labels=QVBoxLayout()
    labels.setSpacing(3)
    labels.addWidget(label(title,14,True))
    if summary:
        labels.addWidget(caption(summary))
    row.addLayout(labels,1)
    if widget is not None:
        row.addWidget(widget)
    return row


def control(icon, text, callback, primary=False):
    return Button('go' if primary else 'secondary',text,icon,callback,36)


def number(lo, hi, value, step=1, suffix=''):
    item=SpinBox()
    item.setRange(lo,hi)
    item.setSingleStep(step)
    item.setValue(value)
    item.setFixedWidth(174 if suffix==' ms' else 142)
    item.setSuffix(suffix)
    return item


def field(stack, title, hint, widget=None, *, warning=""):
    if stack.count():
        rule(stack)
    row=line(stack,12)
    row.setContentsMargins(16,11,15,11)
    labels=QVBoxLayout()
    labels.setSpacing(2)
    labels.addWidget(label(title,14,True,wrap=True))
    if hint:
        labels.addWidget(caption(hint))
    if warning:
        labels.addWidget(label(warning,13,True,ink='danger',wrap=True))
    row.addLayout(labels,1)
    if widget is not None:
        widget.setAccessibleName(title)
        row.addWidget(widget)


def page(p, key, title):
    area=scroll()
    body=layout(area.widget(), margins=(22,19,22,24), gap=14)
    body.setAlignment(Qt.AlignTop)
    body.addWidget(label(title,24,True))
    p.pages[key]=area
    p.content.addWidget(area)
    return body


def trigger_pages(p,cfg):
    tasks=p.tasks

    def add(key, details, options, extra=None, action=None):
        def enable():
            master=p.buttons[key]
            master.setChecked(not master.isChecked())
        def reset():
            for name, _, _ in options:
                if name in p.buttons:
                    widget=p.buttons[name]
                    with QSignalBlocker(widget):
                        widget.setChecked(DEFAULTS[name])
            if extra:
                with QSignalBlocker(extra):
                    extra.setValue(DEFAULTS[options[-1][0]])
            p.sync()
        body=tasks.detail_page(key,action or Button('go','启用任务',Icon.POWER_BUTTON,enable,36),reset)
        formbox=tasks.forms[key]
        for name, title, hint in options:
            if name in ('hold','dodge_ms','hotel_click_ms'):
                item=extra
                item.valueChanged.connect(p.sync)
            else:
                item=toggle(cfg[name],title)
                p.buttons[name]=item
                item.checkedChanged.connect(p.sync)
            field(formbox,title,hint,item)
        info=caption(details)
        body.addWidget(info)
        return info

    p.delay=number(0,600,cfg['dodge_ms'],25,' ms')
    p.combat_state=add('auto_combat',
        COMBAT_HINT,[
        ('guard','辅助化解','看到画面中央的「化解」和右键提示时，保持左键按下，同时按一次右键。'),
        ('dodge','辅助闪避','看到画面中央的「闪避」和 Shift 提示时，保持左键按下，同时按一次 Shift。'),
        ('dodge_ms','红光闪避延时','仅单独使用红光识别时生效。屏幕按键提示会立即响应。')],p.delay)
    field(tasks.forms['auto_combat'],'游戏内简化模式',
          '启用任务会打开游戏内的辅助化解、进攻辅助、自动处决、大招和切人。上方开关分别控制助手是否按键。')
    add('talk','推进对话和跳过剧情可独立启用。跳过剧情会确认弹窗，操作可能无法撤销。',[
        ('skip','跳过剧情','检测到跳过按钮时自动点击并确认。')])
    add('quest','在游戏中追踪一个任务，再到「窗口采集」核对目标。开启自动战斗后，击敌任务普攻停用。',[
        ('navigate','跟随标记移动','分段调整方向，距离没有缩短时停步。'),
        ('quest_fight','击敌任务普攻','仅处理有未完成击敌计数的战斗。')])
    p.hotel_delay=number(40,400,cfg['hotel_click_ms'],20,' ms')
    p.hotel_go=control(Icon.PLAY_SOLID,'运行任务',p.toggle_hotel,True)
    p.hotel_status=add('hotel','请先进入旅馆，把层级、难度和编队配置到「登记入住」（中途开始是「续订客房」）出现，再点「运行任务」。助手只识别并点击这个按钮，配置有问题请自己处理。跟随「后台运行」设置。商店、事件和结算由你操作，F8 停止。',[
        ('hotel_start','自动跑向沙漏并开战','对准蓝色或红色沙漏，分段靠近。确认「F 开启战斗」后按一次 F。'),
        ('hotel_route','自动选卡和过门（测试）','需开启上方开战选项。三选一默认选首张，优先普通战斗门。编队由你自己配置。'),
        ('hotel_click_ms','点击延迟','点击进入旅馆、选卡和选门后最少等待的时间。仍会核对两帧画面，漏点时可调高。')],p.hotel_delay,p.hotel_go)


def daily_page(p,cfg):
    from daily_vision import GROUPS,TIER,DEFAULT_NAME,DEFAULT_BUDGET,MAX_BUDGET,target_label,training_unit,budget_limit
    tasks=p.tasks
    def combo(items,index=0):
        select=ComboBox()
        select.setFixedWidth(181)
        select.addItems(list(items))
        select.setCurrentIndex(index)
        return select

    def reset():
        for option in (p.daily_launch,p.daily_rewards,p.daily_coffee,p.daily_food,p.daily_double):
            option.setChecked(True)
        p.daily_estate.setChecked(False)
        p.daily_exit.setChecked(False)
        p.daily_auto_combat.setChecked(True)
        p.daily_spend.setChecked(False)
        p.daily_group.setCurrentIndex(0)
        p.daily_name.setCurrentIndex(0)
        p.daily_tier.setCurrentIndex(0)
        p.daily_budget.setValue(DEFAULT_BUDGET)
        p.daily_status.setText('等待开始  ·  跟随「后台运行」设置，F8 停止')

    p.daily_go=control(Icon.PLAY_SOLID,'运行任务',p.start_daily,True)
    p.daily_status=label('等待开始  ·  跟随「后台运行」设置，F8 停止',13,True,wrap=True)
    content=tasks.detail_page('daily',p.daily_go,reset)
    box=tasks.forms['daily']
    from PySide6.QtWidgets import QGridLayout, QWidget
    from qfluentwidgets import CheckBox
    p.daily_fee=caption()

    choices=QWidget()
    grid=QGridLayout(choices)
    grid.setContentsMargins(0,0,0,0)
    grid.setHorizontalSpacing(12)
    grid.setVerticalSpacing(6)
    def check(title,value,index,tip):
        c=CheckBox(title)
        c.setChecked(value)
        c.setToolTip(tip)
        grid.addWidget(c,index//2,index%2)
        return c
    p.daily_launch=check('启动并进入游戏',cfg['daily_launch'],0,'手动登录后自动继续，可从小月卡领取或关闭页接手')
    p.daily_spend=check('按预算清体力',cfg['daily_spend'],1,'记住勾选状态，按本次上限刷历练，不购买精力')
    p.daily_estate=check('一键派遣',cfg['daily_estate'],2,'先领左上角地产收益，再打开右侧协助并一键派遣。进行中不召回。')
    p.daily_rewards=check('领取日常奖励',cfg['daily_rewards'],3,'历练和派遣后检查城中漫游，再领侦探行令和阶段计划')
    field(box,'每日任务内容','先刷历练，再派遣、领奖。保留上次勾选。',choices)
    content.addWidget(p.daily_fee)
    targets=surface('inset')
    content.addWidget(targets)
    box=layout(targets)
    last=cfg.get('daily_name',DEFAULT_NAME)
    idx=next((i for i,names in enumerate(GROUPS.values()) if last in names),0)
    p.daily_group=combo(GROUPS,idx)
    p.daily_group.setFixedWidth(204)
    field(box,'刷什么','选择历练分类。',p.daily_group)
    p.daily_name=ComboBox()
    p.daily_name.setFixedWidth(204)
    field(box,'目标副本','勾选「按预算清体力」后才会刷本。',p.daily_name,
          warning='首次请手动跑到副本入口，解锁传送点后才能快速移动。')
    p.daily_coffee=toggle(cfg['daily_coffee'],'峰值营业补活跃')
    field(box,'用咖啡工坊补活跃','活跃不足 100、精力消耗不足 150 且空闲行程任务未完成时，做一局峰值营业，消耗 10 点空闲行程。',p.daily_coffee)
    p.daily_food=toggle(cfg['daily_food'],'使用绿色消耗品')
    field(box,'使用绿色消耗品补活跃','活跃不足 100、精力消耗不足 150 且任务为 0/1 时，使用库存最多的绿色消耗品 1 个。',p.daily_food)
    p.daily_exit=toggle(False,'完成后退出')
    field(box,'完成后退出','任务完成后退出游戏和助手。',p.daily_exit)
    area=card(content)
    area.addWidget(label('历练副本',16,True))
    p.daily_auto_combat=toggle(cfg['daily_auto_combat'],'历练自动战斗')
    form(area,Icon.GAME,'历练自动战斗','跟随「窗口采集 → 后台运行」。关闭此项后由你战斗，结束后助手继续领奖。',p.daily_auto_combat)
    p.daily_tier=combo(TIER,cfg['daily_tier'] if cfg['daily_tier'] in range(7) else 0)
    p.daily_budget=number(30,MAX_BUDGET,cfg['daily_budget'],30,' 点')
    p.daily_budget_preference=p.daily_budget.value()
    p.daily_double=toggle(cfg['daily_double'],'优先双倍')
    form(area,Icon.GAME,'难度','未解锁时停止。',p.daily_tier)
    form(area,Icon.SETTING,'本次体力上限','按余额自动刷整份，不购买或补充体力。',p.daily_budget)
    form(area,Icon.ADD,'优先领双倍','最后只够一份时改领单倍。',p.daily_double)
    area.addWidget(caption('开启历练自动战斗后，进本前会确认简化模式，开启辅助化解和四项进攻辅助。游戏设置会保留。化解和闪避按键沿用「自动战斗」的配置。'))
    p.daily_options=(p.daily_launch,p.daily_estate,p.daily_rewards,p.daily_spend,p.daily_coffee,p.daily_food,
                     p.daily_group,p.daily_name,p.daily_tier,p.daily_budget,p.daily_double,p.daily_auto_combat,p.daily_exit)

    def summary(*_):
        group=p.daily_group.currentText()
        name=p.daily_name.currentText()
        unit=training_unit(group)
        budget=p.daily_limit()
        if p.daily_spend.isChecked():
            text=f'{group}  /  {name}  /  {p.daily_tier.currentText()}    ·    每份 {unit} 点，按余额最多刷 {budget} 点'
            text+='  ·  '+('自动战斗' if p.daily_auto_combat.isChecked() else '手动战斗')
            if budget%unit:text+=f'，请输入 {unit} 的倍数'
        else:text='未勾选清体力，跳过历练'
        rewards=p.daily_rewards.isChecked()
        if rewards and p.daily_coffee.isChecked():text+='  ·  空闲行程最多 10 点'
        if rewards and p.daily_food.isChecked():text+='  ·  绿色消耗品最多 1 个'
        for switch in (p.daily_coffee,p.daily_food):switch.setEnabled(rewards and not p.entering)
        if p.daily_exit.isChecked():text+='  ·  完成后退出游戏和助手'
        area.parentWidget().setVisible(p.daily_spend.isChecked())
        p.daily_fee.setText(text)
        if hasattr(p,'theme_selector'):
            tasks.refresh()
            p.save_config()

    def change_group(*_,initial=False):
        group=p.daily_group.currentText()
        names=GROUPS[group]
        with QSignalBlocker(p.daily_name):
            p.daily_name.clear()
            for name in names:
                p.daily_name.addItem(target_label(name),userData=name)
            p.daily_name.setCurrentIndex(names.index(last) if initial and last in names else 0)
        unit=training_unit(group)
        # A 60-point dungeon can use only 180 of a 210-point cap. Switching
        # categories must not turn that rounding into a user preference.
        with QSignalBlocker(p.daily_budget):
            p.daily_budget.setRange(unit,budget_limit(group))
            p.daily_budget.setSingleStep(unit)
            p.daily_budget.setValue(max(unit,p.daily_budget_preference//unit*unit))
        summary()
    def edit_budget(value):
        p.daily_budget_preference=value
        summary()
    p.daily_group.currentIndexChanged.connect(change_group)
    p.daily_name.currentIndexChanged.connect(summary)
    p.daily_tier.currentIndexChanged.connect(summary)
    p.daily_budget.valueChanged.connect(edit_budget)
    for option in (p.daily_spend,p.daily_rewards,p.daily_launch,p.daily_estate):
        option.toggled.connect(summary)
    for option in (p.daily_auto_combat,p.daily_coffee,p.daily_food,p.daily_double,p.daily_exit):
        option.checkedChanged.connect(summary)
    change_group(initial=True)

    content.addWidget(caption('可从小月卡、历练、派遣或奖励页接手。接手当前历练时，单份费用相符才按预算领取，下一局刷所选副本。只开「启动并进入游戏」时，回到大世界后结束。'))


def manual_pages(p,cfg):
    daily_page(p,cfg)
    tasks=p.tasks
    def reset_vine():
        p.vine_mode.setCurrentIndex(0)
        p.vine_strategy.setCurrentIndex(list(STRATEGIES).index(DEFAULT_STRATEGY))
        p.vine_claim.setChecked(False)
        p.vine_rounds.setValue(1)
        p.vine_budget.setValue(5)
        for w in (p.vine_enter,p.vine_retry):
            w.setChecked(True)
        p.vine_status.setText('等待开始  ·  F8 停止')
    p.vine_go=control(Icon.PLAY_SOLID,'自动闯关',lambda:p.start_vine(False),True)
    content=tasks.detail_page('vine',p.vine_go,reset_vine)
    box=tasks.forms['vine']
    p.vine_enter=toggle(cfg['vine_auto_enter'],'自动进入牌桌')
    field(box,'自动进入牌桌','从大世界打开城中动向，经万能事务传送，走近牌桌后按 F。',p.vine_enter)
    p.vine_enter.checkedChanged.connect(p.save_config)
    p.vine_mode=ComboBox()
    p.vine_mode.addItem('重复当前关卡',userData='repeat')
    p.vine_mode.addItem('逐关挑战 · 自动换角色',userData='advance')
    p.vine_mode.setFixedWidth(204)
    field(box,'挑战模式','可中途接手。逐关挑战先打完当前局，再继续未通关关卡。',p.vine_mode)
    p.vine_strategy=ComboBox()
    for strategy,title in STRATEGIES.items():
        p.vine_strategy.addItem(title,userData=strategy)
    if cfg['vine_strategy'] in STRATEGIES:
        p.vine_strategy.setCurrentIndex(list(STRATEGIES).index(cfg['vine_strategy']))
    p.vine_strategy.setFixedWidth(204)
    field(box,'打牌策略','默认同色优先会留三、四张同色牌追同族；综合速通兼顾同色和高分牌型；也可切回原版估分。',p.vine_strategy)
    p.vine_strategy.currentIndexChanged.connect(p.save_config)
    p.vine_rounds=number(0,VinePlan.MAX_ROUNDS,1)
    field(box,'开局次数',f'不领奖时，0 表示最多 {VinePlan.MAX_ROUNDS} 局。开启领奖后，0 表示忽略体力预算。',p.vine_rounds)
    p.vine_retry=toggle(True,'失败后自动重试')
    field(box,'失败后自动重试','失败后继续挑战原关卡。关闭后首败即停。',p.vine_retry)
    p.vine_claim=toggle(False,'领取体力奖励')
    field(box,'领取体力奖励','胜负都领，每份 5 点。开局次数为 0 时，领到不足 5 点就暂停。',p.vine_claim)
    p.vine_budget=number(5,300,5,5,' 点')
    field(box,'体力预算','开启领奖且开局次数大于 0 时生效。',p.vine_budget)
    p.vine_fee=caption()
    content.addWidget(p.vine_fee)
    reminder=label('若多次失败，请前往「内幕交换」购买道具。',13,ink='danger',wrap=True)
    reminder_font=reminder.font()
    reminder_font.setBold(True)
    reminder_font.setUnderline(True)
    reminder.setFont(reminder_font)
    content.addWidget(reminder)
    p.vine_claim.checkedChanged.connect(p.vine_hint)
    p.vine_claim.checkedChanged.connect(lambda:tasks.refresh())
    p.vine_mode.currentIndexChanged.connect(p.vine_hint)
    p.vine_retry.checkedChanged.connect(p.vine_hint)
    p.vine_rounds.valueChanged.connect(p.vine_hint)
    p.vine_budget.valueChanged.connect(p.vine_hint)
    p.vine_hint()
    row=line(content)
    p.vine_status=caption('等待开始  ·  F8 停止')
    row.addWidget(p.vine_status,1)
    p.vine_tip=control(Icon.VIEW,'只看建议',lambda:p.start_vine(True))
    row.addWidget(p.vine_tip)
    p.vine_options=(p.vine_enter,p.vine_mode,p.vine_strategy,p.vine_retry,p.vine_rounds,p.vine_budget,p.vine_claim,p.vine_tip)

    def reset_coffee():
        p.cafe_claim.setChecked(False)
        p.cafe_entry_restore.setChecked(False)
        p.cafe_mode.setCurrentIndex(0)
        p.rounds.setValue(1)
        p.budget.setValue(20)
    p.brew=control(Icon.PLAY_SOLID,'开始制作',p.toggle_coffee,True)
    content=tasks.detail_page('coffee',p.brew,reset_coffee)
    box=tasks.forms['coffee']
    p.cafe_claim=toggle(False,'领取奖励')
    field(box,'领取奖励','关闭后照常制作，不领取奖励，也不消耗空闲行程。',p.cafe_claim)
    p.cafe_mode=ComboBox()
    p.cafe_mode.addItem('日常末关 · 理论与实践',userData='daily')
    p.cafe_mode.addItem('峰值营业',userData='peak')
    p.cafe_mode.setFixedWidth(204)
    field(box,'营业模式','可中途接手。先做完当前局，下一局按所选模式开局。',p.cafe_mode)
    p.rounds=number(1,15,1)
    p.budget=number(20,300,20,20,' 点')
    field(box,'最多局数','中途接手算一局，开启领奖后还受体力上限限制。',p.rounds)
    field(box,'体力上限','仅在领取奖励时生效。',p.budget)
    p.cafe_entry_restore=toggle(cfg['cafe_entry_restore'],'后台补点后归位')
    field(box,'后台补点后归位','入口、制作或续局漏点时，等鼠标空闲后补点归位。领奖除外。',p.cafe_entry_restore)
    p.cafe_entry_restore.checkedChanged.connect(p.save_config)
    p.fee_hint=caption()
    content.addWidget(p.fee_hint)
    p.cafe_claim.checkedChanged.connect(p.cafe_hint)
    p.cafe_claim.checkedChanged.connect(lambda:tasks.refresh())
    p.cafe_mode.currentIndexChanged.connect(p.cafe_hint)
    p.rounds.valueChanged.connect(p.cafe_hint)
    p.cafe_hint()

    start=list(COURSES).index('cathedral')
    p.race_only=control(Icon.PLAY_SOLID,'只比赛，不领奖',lambda:p.start_race(False),True)
    content=tasks.detail_page('race',p.race_only,lambda:p.race_course.setCurrentIndex(start))
    p.race_course=ComboBox()
    for track,(title,_) in COURSES.items():
        p.race_course.addItem(title,userData=track)
    p.race_course.setCurrentIndex(start)
    p.race_course.setFixedWidth(204)
    field(tasks.forms['race'],'选择赛道','每次只跑一场，共 2 圈。',p.race_course)
    content.addWidget(caption('试用功能。请从万能事务、对应接待员或所选赛道的赛前菜单开始。'))
    p.race_claim=control(Icon.ACCEPT,'比赛并领奖 · 25 体力',lambda:p.start_race(True))
    content.addWidget(p.race_claim,0,Qt.AlignRight)

def capture(p,cfg):
    stack=page(p,'capture','窗口采集')
    bar=card(stack)
    p.probe_button=control(Icon.CAMERA,'仅识别一次',p.probe,True)
    form(bar,Icon.GAME,'白银之城','自动适配 16∶9、16∶10 和超宽窗口。最小化时暂停采集。',p.probe_button)
    strip=line(stack)
    preview=card(strip)
    p.pic=QLabel('点击「仅识别一次」查看游戏画面')
    p.pic.setAlignment(Qt.AlignCenter)
    p.pic.setFixedSize(480,270)
    p.pic.setStyleSheet('background:#101016;color:#abb9c8;border-radius:6px;font:14px "Microsoft YaHei UI"')
    preview.addWidget(p.pic,0,Qt.AlignCenter)
    p.status=caption('已暂停  ·  不发送按键')
    p.status.setMaximumWidth(480)
    preview.addWidget(p.status)
    side=card(strip)
    side.parentWidget().setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
    background=toggle(cfg['background'],'后台运行')
    p.buttons['background']=background
    background.checkedChanged.connect(p.sync)
    form(side,Icon.VIDEO,'后台运行',widget=background)
    side.addWidget(caption('点击顶部游戏窗口栏可切换截图方式。游戏可能忽略后台输入。所有任务默认允许后台运行，关闭后切出暂停。'))
    p.ocr_result=caption()
    p.ocr_result.setTextInteractionFlags(Qt.TextSelectableByMouse)
    p.ocr_result.setAttribute(Qt.WA_TransparentForMouseEvents,False)
    p.ocr_result.hide()
    stack.addWidget(p.ocr_result)
    rule(side)
    side.addWidget(label('当前任务',14,True))
    p.goal=caption()
    side.addWidget(p.goal)
    side.addStretch()
    side.addWidget(control(Icon.HISTORY,'查看日志',lambda:p.switchTo(p.pages['logs'])))
    side.addWidget(control(Icon.SETTING,'任务设置',lambda:p.switchTo(p.pages['tasks'])))


def logs(p):
    stack=page(p,'logs','日志')
    p.task_state=caption()
    stack.addWidget(p.task_state)
    for name,attr in [('运行记录','events'),('万能事务记录','cafe_log')]:
        box=card(stack)
        entries=ListWidget()
        entries.setMinimumHeight(178)
        entries.setWordWrap(True)
        form(box,Icon.HISTORY,name,widget=control(Icon.BROOM,'清空',entries.clear))
        box.addWidget(entries,1)
        stack.setStretchFactor(box.parentWidget(),1)
        setattr(p,attr,entries)


def settings(p,cfg):
    from preferences_ui import build_settings
    build_settings(p,cfg)
    from about_ui import build_about
    build_about(p,'标准版',VERSION,RELEASES)


def setup(p,cfg):
    setTheme(THEMES[cfg['theme']],save=False)
    setThemeColor('#0078d4',save=False)
    p.build_shell()
    p.versions=label('标准版  '+VERSION,12,ink='chip')
    p.titleBar.hBoxLayout.insertSpacing(5,8)
    p.titleBar.hBoxLayout.insertWidget(6,p.versions,0,Qt.AlignVCenter)
    p.tasks=Tasks(p,cfg)
    p.pages['tasks']=p.tasks
    p.content.addWidget(p.tasks)
    manual_pages(p,cfg)
    trigger_pages(p,cfg)
    p.tasks.filter('all')
    capture(p,cfg)
    logs(p)
    settings(p,cfg)
    p.build_navigation()
    p.recolor()
