"""Screen-only regression checks for in-game combat settings and cues."""
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from combat import ANCHORS, Guard, defense_prompt, defense_keys
from simple_combat import T, VERIFIED, Setup, Step


def paste(g,t,x,y):
    h,w=t.shape[:2]
    g[y-h//2:y-h//2+h,x-w//2:x-w//2+w]=t


def hud(icon='',caption='',stage=1):
    g=np.zeros((720,1280),np.uint8)
    for name,x,y in (('guard',1210,395),('dash',1197,424),('hp',548,667),('e',1200,600)):
        paste(g,ANCHORS[name],x,y)
    if icon:paste(g,ANCHORS['key_'+icon][stage],640,470)
    if caption:paste(g,ANCHORS['text_'+caption][stage],640,489)
    return cv2.cvtColor(g,cv2.COLOR_GRAY2BGR)


class CombatPrompts(unittest.TestCase):
    def test_legend_and_color_alone_do_not_trigger_auto(self):
        img=hud()
        self.assertEqual(defense_keys(img),{'guard':'鼠标右键','dodge':'Shift'})
        guard=Guard()
        with patch.object(guard,'cue',return_value=('guard',(320,120))) as flash:
            self.assertEqual(guard.observe(img,1,prompts_only=True),('战斗中',(),''))
            flash.assert_not_called()

    def test_key_and_label_must_match(self):
        for key,text in [('guard',''),('','guard'),('dodge','guard'),('guard','dodge'),('dodge','')]:
            with self.subTest(icon=key,caption=text):
                self.assertEqual(defense_prompt(hud(key,text)),('',()))
        a=hud('guard','guard')
        a[325:480,1110:]=0
        self.assertIsNone(Guard().observe(a,1,prompts_only=True))

    def test_prompt_fires_immediately_once_then_rearms(self):
        guard=Guard()
        def react(move,now,stage=1):
            return guard.observe(hud(move,move,stage),now,600,prompts_only=True)[2]
        for move in ('guard','dodge'):
            guard.reset()
            self.assertEqual(react(move,0,0),move)
            self.assertEqual(react(move,.06,1),'')
            self.assertEqual(react(move,.22,2),'')
            self.assertEqual(react('',.32),'')
            self.assertEqual(react(move,.39),'')
            self.assertEqual(react('',.61),'')
            self.assertEqual(react(move,.75),move)

    def test_new_prompt_overrides_delayed_flash(self):
        g=Guard()
        g.pending=(1.1,(400,230))
        self.assertEqual(g.observe(hud('guard','guard'),1)[2],'guard')
        self.assertIsNone(g.pending)
        self.assertEqual(g.observe(hud('dodge','dodge'),1.15)[2],'dodge')


def settings(tab,choice,*,top=False,opened=False,selected=''):
    g=np.zeros((720,1280),np.uint8)
    for name,x,y in [('config',50,43),('close',1230,42),('combat',91,51),('tab_on',tab,43)]:
        paste(g,T[name],x,y)
    first=364 if top else 254
    for i in range(5 if top else 6):
        y=first+65*i
        paste(g,T['label'+str(i)],80 if i<3 else 96,y)
        paste(g,T['simple' if i==0 else choice if i==1 else 'on'],1087,y)
        paste(g,T['open' if opened and i==1 else 'shut'],1221,y)
    if opened:
        up=first+65+58
        paste(g,T['on'],1087,up)
        paste(g,T['off'],1087,up+49)
        if selected:paste(g,T['selected'],1220,up if selected=='on' else up+49)
    return cv2.cvtColor(g,cv2.COLOR_GRAY2BGR)


def exit_frame(state):
    g=np.zeros((720,1280),np.uint8)
    if state=='menu':
        paste(g,T['menu'],238,202)
        paste(g,T['gear'],1039,217)
    if state=='world':
        paste(g,T['esc'],1225,69)
        paste(g,T['f1'],889,69)
    return cv2.cvtColor(g,cv2.COLOR_GRAY2BGR)


class DefenseSetup(unittest.TestCase):
    def test_esc_retries_only_on_confirmed_layer(self):
        s=Setup()
        top=settings(795,'on',top=True)
        self.assertEqual(s.propose(top).action,'scroll_down')
        step=s.propose(settings(795,'on'))
        self.assertEqual(step,Step(VERIFIED,'menu'))
        self.assertFalse(step.seen().point)
        s.record(step,1)
        for img in (settings(795,'off',top=True),settings(795,'on',opened=True,selected='on'),
                    exit_frame('unknown')):
            self.assertIsNone(s.propose(img))
        self.assertIsNone(s.observe(top,2))
        self.assertIsNone(s.observe(top,3))
        self.assertEqual(s.observe(top,3.5),step)
        s.record(step,3.5)
        for t in (6,6.2):self.assertIsNone(s.observe(top,t))
        menu=exit_frame('menu')
        self.assertIsNone(s.observe(menu,7))
        back=s.observe(menu,7.2)
        self.assertEqual(back.action,'menu')
        s.record(back,7.2)
        self.assertIsNone(s.propose(top))
        self.assertIsNone(s.observe(menu,10))
        self.assertEqual(s.observe(menu,10.2),back)
        s.record(back,10.2)
        for t in (13,13.2):self.assertIsNone(s.observe(menu,t))
        world=exit_frame('world')
        self.assertIsNone(s.observe(world,13.4))
        self.assertFalse(s.observe(world,13.6).action)
        self.assertTrue(s.ready)

    def test_exit_timeout_distinguishes_completed_check(self):
        s=Setup()
        s.record(s.propose(settings(795,'on')),1)
        with self.assertRaisesRegex(RuntimeError,'退出后未识别到大世界'):
            s.observe(exit_frame('unknown'),16)
        self.assertFalse(s.ready)

    def test_sword_center_and_tab_transition(self):
        s=Setup()
        for x in (726,795,817):
            g=np.zeros((720,1280),np.uint8)
            paste(g,T['config'],50,43)
            paste(g,T['close'],1230,42)
            paste(g,T['tab'],795,43)
            def propose():return s.propose(cv2.cvtColor(g,cv2.COLOR_GRAY2BGR))
            self.assertIsNone(propose())  # a partial edge alone is not a tab
            paste(g,T['tab_on'][11:39,12:40],x,43)
            self.assertIsNone(propose())  # wait for the active ring
            ring=T['tab_on'].copy()
            ring[10:40,11:41]=0
            paste(g,ring,x-60,43)
            self.assertEqual(propose(),Step('切换战斗设置 · E 键 · 相距 1 页','settings_next'))
            paste(g,T['tab_on'][11:39,12:40],880,43)
            self.assertIsNone(propose())
            g[:,860:900]=0
            paste(g,T['combat'],91,51)
            self.assertIsNone(propose())
            paste(g,T['combat']*0,91,51)
            paste(g,T['tab_on'],x,43)
            self.assertIsNone(propose())
            self.assertEqual(s.propose(settings(x,'on')).label,VERIFIED)

    def test_keyboard_tabs_follow_the_selection_until_combat(self):
        def frame(current,target,extra=0):
            g=np.zeros((720,1280),np.uint8)
            paste(g,T['config'],50,43)
            paste(g,T['close'],1230,42)
            ring=T['tab_on'].copy()
            ring[10:40,11:41]=0
            paste(g,ring,current,43)
            if extra:paste(g,ring,extra,43)
            paste(g,T['tab_on'][11:39,12:40],target,43)
            return cv2.cvtColor(g,cv2.COLOR_GRAY2BGR)
        s=Setup()
        for i in range(7):
            x=817 if i<5 else 795
            img=frame(x-60*(7-i),x)
            self.assertIsNone(s.observe(img,i))
            step=s.observe(img,i+.15)
            self.assertEqual(step.action,'settings_next')
            self.assertEqual(step.seen().point,())
            s.record(step,i+.2)
        img=settings(795,'on')
        self.assertIsNone(s.observe(img,7))
        self.assertEqual(s.observe(img,7.15).label,VERIFIED)
        self.assertEqual(s.propose(frame(786,726)).action,'settings_prev')
        self.assertIsNone(s.propose(frame(390,810,450)))
        self.assertIsNone(s.propose(frame(420,810)))
        self.assertIsNone(s.propose(frame(810,810)))

    def test_tab_retry_is_bounded_and_dropdown_is_not_retried(self):
        s=Setup()
        step=Step('切换战斗设置 · E 键 · 相距 7 页','settings_next')
        with patch.object(s,'propose',return_value=step):
            s.record(Step('打开游戏设置'),0)
            s.record(step,1)
            for now in (2,2.9):self.assertIsNone(s.observe(None,now))
            self.assertEqual(s.observe(None,3.5),step)
            s.record(step,3.5)
            self.assertIsNone(s.observe(None,6))
            with self.assertRaisesRegex(RuntimeError,'切换战斗设置'):s.observe(None,6.5)
        img=settings(817,'on',top=True)
        paste(img,cv2.cvtColor(T['open'],cv2.COLOR_GRAY2BGR),1221,364)
        step=s.propose(img)
        self.assertEqual(step,Step('收起操作模式','click',1087,364))
        s.record(step,7)
        self.assertIsNone(s.observe(img,10))
        with self.assertRaisesRegex(RuntimeError,'收起操作模式'):s.observe(img,11)

    def test_off_to_on_and_never_turn_off(self):
        for tab in (726,795):
            s=Setup()
            self.assertEqual(s.propose(settings(tab,'off')),Step('展开辅助化解','click',1087,319))
            self.assertEqual(s.propose(settings(tab,'off',top=True,opened=True,selected='off')),
                             Step('开启辅助化解','click',1087,487))
            self.assertEqual(s.propose(settings(tab,'on',opened=True,selected='on')),
                             Step('收起辅助化解','click',1087,319))
            self.assertEqual(s.propose(settings(tab,'on')).label,VERIFIED)
            for selected in ('','on'):
                self.assertIsNone(s.propose(settings(tab,'off',opened=True,selected=selected)))
