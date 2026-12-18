"""Offline tests use only the bundled anonymous UI patches. No Win32 input."""
import unittest
from unittest.mock import patch
import cv2
import numpy as np

from hotel_route import Route, T, roster
from hotel import Hotel
from actions import DEFAULTS


def put(g,key,dx=0,dy=0):
    x,y=T['xy_'+key]
    h,w=T[key].shape
    g[y+dy:y+dy+h,x+dx:x+dx+w]=T[key]


def draw(*keys):
    g=np.zeros((720,1280),np.uint8)
    for key in keys:put(g,key)
    return g


class TestRoute(unittest.TestCase):
    def setUp(self):
        self.route=Route()
        self.clock=0.

    def action(self,g,stage=''):
        img=cv2.cvtColor(g,cv2.COLOR_GRAY2BGR)
        result=[]
        for _ in range(2):
            self.clock+=.3
            step=self.route.observe(img,g,stage,self.clock)
            if step and step.action:
                self.route.record(step.action,self.clock)
                result.append((step.action,step.point))
        return result

    def test_team_and_second_preset(self):
        team=draw('roster','partners','team_rule','leader')
        self.assertEqual(self.action(team),[('click',(2272,1078))])
        self.assertFalse(self.action(team))
        g=draw('preset','main_badge')
        self.assertFalse(self.action(g))
        put(g,'apply',dy=102)
        self.assertEqual(self.action(g),[('click',(1606,732))])
        self.assertFalse(self.action(g))
        team[640:680,1040:1240]=230
        put(team,'register')
        team[580:613,550:731:2]=160
        self.assertFalse(self.action(team))
        put(team,'success')
        empty=team.copy()
        put(empty,'empty',144)
        self.assertFalse(self.action(empty))
        self.assertEqual(self.action(team),[('click',(2280,1320))])
        self.assertFalse(self.action(team))

    def test_disabled_and_missing_rule(self):
        self.assertFalse(roster(draw('roster','partners')))
        pic=cv2.cvtColor(draw('roster','partners','team_rule'),cv2.COLOR_GRAY2BGR)
        for cfg in (DEFAULTS,dict(DEFAULTS,hotel=True,hotel_start=True),
                    dict(DEFAULTS,hotel=True,hotel_route=True)):
            hotel=Hotel()
            for t in (0,.1,.2):
                self.assertFalse(hotel.observe(pic,None,None,cfg,t).action)

    def test_select_only_recognized_three_card_page(self):
        g=draw('one','two','three')
        for stage in ('shop','buy','result','gift',''):
            self.assertFalse(self.action(g,stage))
        self.assertEqual(self.action(g,'cards'),[('click',(680,432))])
        put(g,'ok')
        self.assertFalse(self.action(g,'cards'))
        g[646:670,1066:1106]=220
        self.assertEqual(self.action(g,'cards'),[('click',(2292,1320))])
        self.assertFalse(self.action(g,'cards'))

    def test_two_different_card_pages_in_one_room(self):
        cards=draw('one','two','three')
        self.assertEqual(self.action(cards,'cards'),[('click',(680,432))])
        cards[646:670,1066:1106]=220
        put(cards,'ok')
        self.assertEqual(self.action(cards,'cards'),[('click',(2292,1320))])
        self.assertFalse(self.action(cards,'cards'))
        gift=draw('gift1','gift2','gift3')
        self.assertEqual(self.action(gift,'gift'),[('hotel_card',(680,432))])
        self.assertFalse(self.action(gift,'gift'))

    def test_recast_needs_the_arrow_and_enabled_button(self):
        g=draw('recast','recast_hint')
        g[646:670,1066:1106]=220
        put(g,'recast_ok')
        self.assertFalse(self.action(g,'cards'))
        put(g,'recast_arrow')
        self.assertFalse(self.action(g,'shop'))
        self.assertEqual(self.action(g,'cards'),[('click',(2292,1320))])
        self.assertFalse(self.action(g,'cards'))

    def test_background_hotel_setup_and_room_actions(self):
        from worker import Worker
        from simple_combat import Step
        from vision import Seen
        pic=np.zeros((720,1280,3),np.uint8)
        for auto,bg in ((True,True),(False,True),(False,False)):
            worker=Worker()
            worker.configure(dict(DEFAULTS,hotel=True,hotel_start=True,hotel_route=True,
                                  auto_combat=auto,background=bg),True)
            counter=iter(range(4))
            with (patch('worker.Capture') as cam,patch('worker.Vision'),patch('worker.w') as win,
                  patch('worker.is_game',return_value=True),patch('worker.locate',return_value=1),
                  patch('worker.read_only',return_value=False),patch('worker.perform') as foreground,
                  patch('worker.background_input') as send,patch('worker.Setup') as setup,
                  patch.object(worker.exit,'wait',side_effect=lambda _:next(counter,4)==4),
                  patch('worker.Guard.observe',return_value=None),
                  patch('worker.Hotel.observe',return_value=Seen('希尔伯特旅馆 · 开启战斗','F')),
                  patch('worker.Hotel.record')):
                win.GetForegroundWindow.return_value=2
                win.IsIconic.return_value=False
                cam.return_value.grab.return_value=pic
                setup.return_value.ready=False
                setup.return_value.observe.return_value=setup.return_value.propose.return_value=Step('打开游戏菜单','menu')
                worker.loop()
                foreground.assert_not_called()
                if bg:
                    self.assertEqual(send.call_args.args[1],'menu' if auto else 'F')
                    self.assertTrue(send.call_args.args[3]['background'])
                else:send.assert_not_called()

    def test_unverified_roster_waits_for_setup(self):
        from worker import Worker
        w=Worker()
        cfg=dict(DEFAULTS,hotel=True,hotel_start=True,hotel_route=True,auto_combat=True)
        w.configure(cfg,True)
        pic=cv2.cvtColor(draw('roster','partners','team_rule'),cv2.COLOR_GRAY2BGR)
        counter=iter(range(5))
        with patch('worker.Capture') as cam, patch('worker.Vision'), patch('worker.w') as win, \
             patch('worker.is_game',return_value=True),patch('worker.locate',return_value=1), \
             patch('worker.read_only',return_value=False),patch('worker.perform') as send, \
             patch.object(w.exit,'wait',side_effect=lambda _:next(counter,5)==5), \
             patch.object(w,'check_combat') as setup,patch('worker.Guard.observe',return_value=None):
            win.GetForegroundWindow.return_value=1
            win.IsIconic.return_value=False
            cam.return_value.grab.return_value=pic
            w.loop()
            send.assert_not_called()
            setup.assert_not_called()
            self.assertIsNone(w.checked)
            self.assertTrue(w.live)
        w.checked=1
        w.configure(cfg,False)
        w.configure(cfg,True)
        self.assertEqual(w.checked,1)
        w.configure(dict(cfg,auto_combat=False),True)
        self.assertIsNone(w.checked)

    def test_click_delay_and_duplicate_suppression(self):
        g=draw('one','two','three')
        img=cv2.cvtColor(g,cv2.COLOR_GRAY2BGR)
        for ms,expected in ((0,40),(40,40),(100,100),(280,280),(890,400)):
            route=Route()
            route.click_ms=ms
            self.assertFalse(route.observe(img,g,'cards',0).action)
            self.assertEqual(route.observe(img,g,'cards',.04).action,'click')
            route.record('click',.08)
            self.assertAlmostEqual(route.until,.08+expected/1000)
            for t in (.12,.16,.6,.9):
                self.assertFalse(route.observe(img,g,'cards',t).action)

    def test_route_wait_turns_into_manual_prompt(self):
        g=draw()
        img=cv2.cvtColor(g,cv2.COLOR_GRAY2BGR)
        first=self.route.observe(img,g,'cards',0)
        self.assertIn('等待三选一界面',first.label)
        self.assertNotIn('已停滞',first.label)
        self.assertNotIn('已停滞',self.route.observe(img,g,'cards',2.9).label)
        late=self.route.observe(img,g,'cards',3.0)
        self.assertIn('已停滞，请手动处理',late.label)
        self.assertFalse(late.action)
        self.assertIn('已停滞，请手动处理',self.route.observe(img,g,'cards',4.0).label)

    def test_recast_wait_also_times_out(self):
        g=draw('recast','recast_hint')
        img=cv2.cvtColor(g,cv2.COLOR_GRAY2BGR)
        self.assertIn('等待重塑结束',self.route.observe(img,g,'cards',0).label)
        self.assertIn('已停滞，请手动处理',self.route.observe(img,g,'cards',3.0).label)

    def test_selected_card_retries_confirm_then_stops(self):
        g=draw('one','two','three')
        img=cv2.cvtColor(g,cv2.COLOR_GRAY2BGR)
        route=Route()
        self.assertFalse(route.observe(img,g,'cards',0).action)
        pick=route.observe(img,g,'cards',.04)
        self.assertEqual(pick.action,'click')
        route.record(pick.action,.04)
        self.assertIn('等待选卡确认按钮点亮',route.observe(img,g,'cards',.2).label)
        self.assertNotIn('已停滞',route.observe(img,g,'cards',3.19).label)
        retry1=route.observe(img,g,'cards',3.2)
        self.assertFalse(retry1.action)
        self.assertIn('核对补点确认当前选卡',retry1.label)
        retry1=route.observe(img,g,'cards',3.24)
        self.assertEqual((retry1.action,retry1.point),('click',(2292,1320)))
        route.record(retry1.action,3.24)
        self.assertEqual(route.confirm_retries,1)
        self.assertIn('等待选卡确认按钮点亮',route.observe(img,g,'cards',3.4).label)
        self.assertFalse(route.observe(img,g,'cards',6.41).action)
        retry2=route.observe(img,g,'cards',6.44)
        self.assertEqual((retry2.action,retry2.point),('click',(2292,1320)))
        route.record(retry2.action,6.44)
        self.assertEqual(route.confirm_retries,2)
        self.assertIn('等待选卡确认按钮点亮',route.observe(img,g,'cards',6.6).label)
        self.assertNotIn('已停滞',route.observe(img,g,'cards',9.5).label)
        stopped=route.observe(img,g,'cards',9.61)
        self.assertIn('已停滞，请手动处理',stopped.label)
        self.assertFalse(stopped.action)
        self.assertIn('已停滞，请手动处理',route.observe(img,g,'cards',12.0).label)

    def test_room_transition_and_focus(self):
        with patch('hotel_route.doorway',return_value=('event',640,86)) as marker:
            g=draw('floor6')
            self.assertEqual(self.action(g,'doors'),[('walk',(1280,172))])
            marker.return_value=('final',640,98)
            self.assertFalse(self.action(g,'doors'))
            self.assertEqual(self.action(draw('floor7'),'doors'),[('walk',(1280,196))])
            self.route.interrupt()
            marker.return_value=None
            self.assertFalse(self.action(draw('floor7'),'doors'))
            self.assertFalse(self.action(draw(),'doors'))
