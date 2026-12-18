"""Standalone Win32 test. Messages are restricted to an invisible local test window."""
import time,unittest
from unittest.mock import patch
from screen import w,win32api,win32con as wc
from actions import background_input, DEFAULTS, perform, BasicAttack
from vision import Seen

class Background(unittest.TestCase):
    def test_messages(self):
        events=[]
        def listener(h,msg,wp,lp):
            if msg in (wc.WM_MOUSEWHEEL,wc.WM_ACTIVATE,wc.WM_MOUSEMOVE,wc.WM_LBUTTONDOWN,wc.WM_LBUTTONUP,wc.WM_KEYDOWN,wc.WM_KEYUP,
                       wc.WM_RBUTTONDOWN,wc.WM_RBUTTONUP,wc.WM_MBUTTONDOWN,wc.WM_MBUTTONUP):
                events.append((msg,wp,lp & 0xffffffff))
                return 0
            return w.DefWindowProc(h,msg,wp,lp)
        window=w.WNDCLASS()
        window.lpfnWndProc=listener
        window.lpszClassName='OKSP_Offline_Message_Test'
        window.hInstance=win32api.GetModuleHandle(None)
        atom=w.RegisterClass(window)
        h=w.CreateWindow(atom,'OK-SP test',wc.WS_POPUP,0,0,1280,720,0,0,window.hInstance,None)
        try:
            with patch('actions.is_game',side_effect=lambda handle:handle==h),patch('actions.send') as physical,patch('actions.win32api.SetCursorPos') as cursor:
                def op(move,cfg=DEFAULTS,allowed=lambda:True):
                    ok=background_input(h,move,Seen("test","next",(1200,750)),cfg,allowed,(720,1280))
                    w.PumpWaitingMessages()
                    return ok
                self.assertFalse(op('F',dict(DEFAULTS,background=False)))
                # This test asserts the pure message sequence. Cursor syncing is
                # covered separately in test_cursor_click_default_on.
                for key in ('F','Space','click','hold'):
                    self.assertTrue(op(key,dict(DEFAULTS,hold=60,cursor_sync=False)))
                self.assertEqual([m for m,_,_ in events],[256,257,256,257,wc.WM_ACTIVATE,512,513,514,513,514])
                self.assertEqual([v for _,v,_ in events[:4]],[70,70,32,32])
                self.assertTrue(events[1][2]&0xc0000000==0xc0000000)
                self.assertEqual(events[4][1],wc.WA_ACTIVE)
                self.assertEqual(events[6][2],375<<16|600)
                self.assertEqual(events[8][2],360<<16|640)
                self.assertFalse(op('hold',allowed=iter([True,True,True,False]).__next__))
                self.assertEqual([m for m,_,_ in events[-2:]],[513,514])
                n=len(events)
                for key in ('guard','dodge','attack','hotel_e','hotel_q'):
                    self.assertFalse(op(key,dict(DEFAULTS,hotel=True,hotel_e=True,hotel_q=True)))
                self.assertEqual(len(events),n)
                for key,vk in [('walk',87),('near',87),('left',65),('right',68),('back',83)]:
                    self.assertTrue(op(key,dict(DEFAULTS,quest=True)))
                    self.assertEqual([(m,v) for m,v,_ in events[-2:]],[(256,vk),(257,vk)])
                self.assertFalse(op('turn_right',dict(DEFAULTS,quest=True)))
                self.assertFalse(op('attack',dict(DEFAULTS,quest=True,quest_fight=True)))
                daily=dict(DEFAULTS,prepare_combat=True,daily_nav=True)
                for key in ('menu','todo','scroll_down','turn_left'):
                    self.assertFalse(op(key))
                    self.assertTrue(op(key,daily))
                self.assertEqual([m for m,_,_ in events[-8:]],[256,257,256,257,512,522,512,512])
                self.assertEqual(events[-5][1],wc.VK_F2)
                self.assertFalse(op('turn_right',daily))
                self.assertTrue(DEFAULTS['background'] and DEFAULTS['combat_background'])
                setup=dict(DEFAULTS,auto_combat=True,prepare_combat=True,cursor_sync=False)
                for key in ('menu','scroll_up','click'):
                    self.assertTrue(op(key,setup))
                    self.assertFalse(op(key,dict(setup,background=False)))
                self.assertFalse(op('todo',setup))
                for key,vk in [('settings_next',ord('E')),('settings_prev',ord('Q'))]:
                    self.assertFalse(op(key))
                    self.assertFalse(op(key,dict(DEFAULTS,auto_combat=True)))
                    for opts in (daily,setup):
                        start=len(events)
                        self.assertTrue(op(key,opts))
                        self.assertEqual([(m,v) for m,v,_ in events[start:]],
                                         [(wc.WM_KEYDOWN,vk),(wc.WM_KEYUP,vk)])
                        self.assertTrue(events[-1][2]&0xc0000000==0xc0000000)
                        self.assertFalse(op(key,opts,allowed=lambda:False))
                physical.assert_not_called()
                cursor.assert_not_called()
                self.assertTrue(op('attack',dict(DEFAULTS,quest=True,quest_fight=True,verified_battle=True)))
                self.assertTrue(op('guard',dict(DEFAULTS,verified_battle=True)))
                hotel=dict(DEFAULTS,hotel=True,hotel_start=True,hotel_route=True,cursor_sync=False)
                def room(move,options=hotel):
                    seen=Seen('希尔伯特旅馆 · 测试',move,(1200,750))
                    ok=background_input(h,move,seen,options,lambda:True,(720,1280))
                    w.PumpWaitingMessages()
                    return ok
                for key in ('walk','turn_left','F','back','click','hotel_card'):
                    self.assertFalse(room(key,dict(hotel,hotel_start=False)))
                    self.assertTrue(room(key))
                self.assertEqual(events[-2][1],ord('1'))
                self.assertFalse(room('hotel_card',dict(hotel,hotel_route=False)))
                self.assertFalse(room('attack'))
                self.assertTrue(room('attack',dict(hotel,verified_battle=True)))
                # Background combat never uses the physical input route.
                cfg=dict(DEFAULTS,auto_combat=True,combat_background=True)
                attack=BasicAttack()
                def hold(opts):
                    return attack.update(h,True,lambda:True,(720,1280),opts)
                with patch('actions.down',return_value=False):
                    for disabled in ('background','auto_combat','combat_background'):
                        off=dict(cfg,**{disabled:False})
                        self.assertFalse(hold(off))
                        self.assertFalse(hold(off))
                        self.assertFalse(op('guard',off))
                        self.assertFalse(op('dodge',off))
                    n=len(events)
                    self.assertFalse(hold(cfg))
                    self.assertTrue(hold(cfg))
                    self.assertTrue(hold(cfg))
                    attack.last-=1
                    attack.watch()
                    self.assertTrue(op('guard',cfg))
                    self.assertTrue(op('dodge',cfg))
                    self.assertEqual([m for m,_,_ in events[n:]],
                                     [wc.WM_MBUTTONDOWN,wc.WM_MBUTTONUP,wc.WM_LBUTTONDOWN,wc.WM_LBUTTONUP,wc.WM_RBUTTONDOWN,
                                      wc.WM_RBUTTONUP,wc.WM_KEYDOWN,wc.WM_KEYUP])
                    self.assertEqual(events[-2][1],wc.VK_SHIFT)
                    self.assertIsNone(attack.posted)
                    self.assertFalse(op('dodge',dict(cfg,dodge=False)))
                    self.assertFalse(op('guard',dict(cfg,hotel=True)))
                physical.assert_not_called()
                cursor.assert_not_called()
        finally:
            w.DestroyWindow(h)
            w.UnregisterClass(atom,window.hInstance)

    def test_background_release_and_no_foreground_fallback(self):
        cfg=dict(DEFAULTS,auto_combat=True,combat_background=True)
        with patch('actions.w') as win,patch('actions.send') as physical,patch('actions.is_game',return_value=True), \
             patch('actions.win32process.GetWindowThreadProcessId',return_value=(2,3)) as pid, \
             patch('actions.down',return_value=False) as key:
            win.IsWindow.return_value=True
            win.GetForegroundWindow.return_value=30
            win.IsIconic.return_value=False
            win.GetClientRect.return_value=(0,0,1280,720)
            attack=BasicAttack()
            def hold():return attack.update(10,True,lambda:True,(720,1280),cfg)
            for stop in ('focus','minimized','F8','new owner'):
                attack.end_battle()
                self.assertFalse(hold())
                self.assertTrue(hold())
                if stop=='focus':win.GetForegroundWindow.return_value=10
                if stop=='minimized':win.IsIconic.return_value=True
                if stop=='F8':key.return_value=True
                if stop=='new owner':pid.return_value=(2,5)
                attack.watch()
                self.assertIsNone(attack.posted)
                if stop!='new owner':self.assertFalse(hold())
                self.assertEqual([c.args[1] for c in win.PostMessage.call_args_list],
                                 [519,520,513] if stop=='new owner' else [519,520,513,514])
                win.PostMessage.reset_mock()
                key.return_value=False
                win.GetForegroundWindow.return_value=30
                win.IsIconic.return_value=False
            physical.assert_not_called()

    def test_lock_once_per_fight_and_keep_hold_through_prompts(self):
        with (patch('actions.w') as win,patch('actions.send') as send,
              patch('actions.is_game',return_value=True),patch('actions.down',return_value=False),
              patch('actions.win32process.GetWindowThreadProcessId',return_value=(1,2))):
            win.GetForegroundWindow.return_value=win.WindowFromPoint.return_value=10
            win.IsIconic.return_value=False
            win.GetClientRect.return_value=(0,0,1280,720)
            attack=BasicAttack()
            def frame():return attack.update(10,False,lambda:True,(720,1280))
            self.assertFalse(frame())
            send.assert_not_called()
            self.assertTrue(frame())
            with patch.object(win,'GetCursorInfo',return_value=(0,0,(0,0))):
                def sustain():return attack.sustain(10,False,lambda:True,(720,1280),{})
                self.assertTrue(sustain())
                attack.last_combat-=6
                self.assertFalse(sustain())
            for move in ('guard','dodge'):
                self.assertTrue(frame())
                self.assertTrue(perform(10,move,Seen('提示',move,()),{},lambda:True,(720,1280)))
            self.assertEqual([c.args for c in send.call_args_list],
                [('lock_on',False),('lock_on',True),('attack',False),('guard',False),
                 ('guard',True),('dodge',False),('dodge',True)])
            win.GetForegroundWindow.return_value=20
            attack.watch()
            send.assert_called_with('attack',True)
            win.GetForegroundWindow.return_value=10
            frame()
            frame()
            self.assertEqual(sum(c.args==('lock_on',False) for c in send.call_args_list),1)
            attack.end_battle()
            frame()
            frame()
            attack.end_battle()
            self.assertEqual(sum(c.args==('lock_on',False) for c in send.call_args_list),2)
            send.assert_called_with('attack',True)

    def test_cursor_returns_to_original_location(self):
        from actions import cursor_message
        old,goal=(20,31),(803,218)
        with patch('actions.w') as win,patch('actions.win32api.SetCursorPos') as move, \
                patch('actions.down',side_effect=lambda vk:vk==27),patch('actions.time.sleep') as sleep:
            win.ClientToScreen.return_value=goal
            # The cursor moves, then stops for three 0.1 s samples before the
            # click is allowed to continue. Restore goes to the quiet position.
            win.GetCursorPos.side_effect=[old,(22,31),(22,31),(25,31),(25,31),
                                          (26,31),(26,31),(26,31),(26,31),(26,31),goal,goal]
            self.assertTrue(cursor_message(10,780,180,123,lambda:True,lambda:True,None))
            self.assertEqual([c.args[0] for c in move.call_args_list],[goal,(26,31)])
            self.assertEqual([c.args[1] for c in win.PostMessage.call_args_list],[513,514])
            self.assertEqual([c.args[0] for c in sleep.call_args_list],[.03,.1,.1,.1,.025,.025,.02])
            self.assertTrue(all(c.args[0]==10 for c in win.PostMessage.call_args_list))
            win.GetCursorPos.side_effect=[old,old,old,goal,(107,114)]
            move.reset_mock()
            self.assertTrue(cursor_message(10,780,180,123,lambda:True,lambda:True,None))
            # The game moved the cursor after the click. The guarded path never
            # drags it back over whatever the game or user did meanwhile.
            move.assert_called_once_with(goal)
            win.GetCursorPos.side_effect=[old,old]
            win.PostMessage.reset_mock()
            self.assertFalse(cursor_message(10,780,180,123,lambda:True,lambda:True,lambda:False))
            win.PostMessage.assert_not_called()

    def test_cursor_pause_timeout_after_ten_seconds(self):
        from actions import cursor_message, InputAttempt
        goal=(803,218)
        tick=[0]
        def moving():
            tick[0]+=1
            return (tick[0]%2,7)
        attempt=InputAttempt()
        with patch('actions.w') as win,patch('actions.win32api.SetCursorPos') as move, \
                patch('actions.down',return_value=False),patch('actions.time.sleep') as sleep:
            win.ClientToScreen.return_value=goal
            win.GetCursorPos.side_effect=lambda:moving()
            self.assertFalse(cursor_message(10,780,180,123,lambda:True,lambda:True,None,
                                            attempt=attempt))
            self.assertTrue(attempt.cursor_wait_timeout)
            move.assert_not_called()
            win.PostMessage.assert_not_called()
            waits=[c.args[0] for c in sleep.call_args_list]
            self.assertEqual(waits[0],.03)
            self.assertEqual(sum(w==.1 for w in waits),100)
            self.assertAlmostEqual(sum(waits),10.03,places=6)

    def test_cursor_timing_and_stop_during_refresh(self):
        from actions import cursor_message
        old,goal=(21,31),(803,218)
        with patch('actions.w') as win,patch('actions.win32api.SetCursorPos') as move, \
                patch('actions.down',return_value=False),patch('actions.time.sleep') as delay:
            win.ClientToScreen.return_value=goal
            win.GetCursorPos.side_effect=[old,old,old,goal,goal]
            self.assertTrue(cursor_message(10,780,180,123,lambda:True,lambda:True,None))
            waits=[call.args[0] for call in delay.call_args_list]
            self.assertAlmostEqual(waits[0],.03)
            self.assertAlmostEqual(sum(waits),.10)
            self.assertEqual([c.args[0] for c in move.call_args_list],[goal,old])
            move.reset_mock()
            delay.reset_mock()
            win.GetCursorPos.side_effect=[old,old,old,goal,goal]
            self.assertTrue(cursor_message(10,780,180,123,lambda:True,lambda:True,None,card_retry=True))
            self.assertAlmostEqual(sum(c.args[0] for c in delay.call_args_list),.18)
            self.assertEqual([c.args[0] for c in move.call_args_list],[goal,old])
            win.GetCursorPos.side_effect=[old,old]
            move.reset_mock()
            win.PostMessage.reset_mock()
            allowed=True
            def changed():
                nonlocal allowed
                allowed=False
                return True
            self.assertFalse(cursor_message(10,780,180,123,lambda:allowed,lambda:True,changed))
            move.assert_not_called()
            win.PostMessage.assert_not_called()

    def test_cursor_click_moves_clicks_and_restores(self):
        from actions import cursor_click
        old,goal=(11,12),(803,218)
        with patch('actions.w') as win,patch('actions.win32api.SetCursorPos') as move, \
                patch('actions.time.sleep') as sleep:
            win.ClientToScreen.return_value=goal
            win.GetCursorPos.return_value=old
            self.assertTrue(cursor_click(10,780,180,123,lambda:True,lambda:True))
            self.assertEqual([c.args[0] for c in move.call_args_list],[goal,old])
            self.assertEqual([c.args[1] for c in win.PostMessage.call_args_list],
                             [wc.WM_MOUSEMOVE,wc.WM_LBUTTONDOWN,wc.WM_LBUTTONUP])
            self.assertTrue(all(c.args[0]==10 for c in win.PostMessage.call_args_list))
            self.assertEqual([c.args[0] for c in sleep.call_args_list],[.001,.025,.020,.020])

    def test_cursor_click_restores_even_when_the_game_grabs_the_cursor(self):
        from actions import cursor_click
        goal=(803,218)
        with patch('actions.w') as win,patch('actions.win32api.SetCursorPos') as move, \
                patch('actions.time.sleep'):
            win.ClientToScreen.return_value=goal
            # The game keeps pulling the cursor away from where we put it.
            win.GetCursorPos.return_value=(640,360)
            cursor_click(10,780,180,123,lambda:True,lambda:True)
            # A grabbed cursor must never turn into an endless retry loop. The
            # click is sent exactly once and the position is restored once.
            self.assertEqual([c.args[0] for c in move.call_args_list],[goal,(640,360)])
            self.assertEqual([c.args[1] for c in win.PostMessage.call_args_list],
                             [wc.WM_MOUSEMOVE,wc.WM_LBUTTONDOWN,wc.WM_LBUTTONUP])

    def test_cursor_click_default_on_for_background_click(self):
        from actions import DEFAULTS
        self.assertTrue(DEFAULTS['cursor_sync'])
        with patch('actions.w') as win,patch('actions.win32api.SetCursorPos') as move, \
                patch('actions.win32process.GetWindowThreadProcessId',return_value=(1,2)), \
                patch('actions.is_game',return_value=True),patch('actions.down',return_value=False), \
                patch('actions.time.sleep'):
            win.IsWindow.return_value=True
            win.IsIconic.return_value=False
            win.GetForegroundWindow.return_value=99
            win.WindowFromPoint.return_value=10
            win.GetClientRect.return_value=(0,0,1280,720)
            win.GetCursorPos.return_value=(40,50)
            win.ClientToScreen.side_effect=lambda h,p:p
            cfg=dict(DEFAULTS,background=True)
            cfg.pop('cursor_sync')
            self.assertTrue(background_input(10,'click',Seen('测试','click',(600,400)),
                                             cfg,lambda:True,(720,1280)))
            # Missing key still syncs, so hand-built configs behave the same.
            self.assertEqual([c.args[0] for c in move.call_args_list],[(300,200),(40,50)])

    def test_foreground_click(self):
        with patch('actions.w') as win,patch('actions.win32api.SetCursorPos') as move,patch('actions.is_game',return_value=True),patch('actions.down',return_value=False),patch('actions.send') as send:
            win.GetForegroundWindow.return_value=win.WindowFromPoint.return_value=10
            win.GetClientRect.return_value=(0,0,1280,720)
            win.ClientToScreen.return_value=win.GetCursorPos.return_value=(301,202)
            self.assertTrue(perform(10,'click',Seen("test","skip",(600,400)),DEFAULTS,lambda:True,(720,1280)))
            move.assert_called_once_with((301,202))
            self.assertEqual(send.call_count,2)

if __name__=='__main__':unittest.main()
