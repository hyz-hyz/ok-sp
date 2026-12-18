"""Budget and daily route tests. No game input."""
import unittest
from unittest.mock import Mock, call, patch
from pathlib import Path
from daily import Daily, Ledger, Route, RewardApproach, start_stage
from daily_vision import Plan, Bill, GROUPS, ALL_NAMES, budget_limit


class DailyTakeover(unittest.TestCase):
    def route(self,**options):
        r=Route.__new__(Route)
        r.plan=Plan(**options)
        r.book=Ledger(r.plan)
        r.free=0
        r.reader=None
        for name in ('note','page','home','send','click','stable','attack','cam','battle',
                     'select','setup','enter','estate','gifts','battle_pass','stages'):
            setattr(r,name,Mock())
        r.select.return_value=False
        return r

    def test_recognized_pages_respect_enabled_tasks(self):
        with patch('daily.dv.navigation') as nav:
            for stage in ('plan','pass_tasks','pass_track','got','pass_up','events','settings','combat'):
                nav.return_value=stage
                self.assertEqual(start_stage(None,None,Plan()),stage)
            for stage in ('claim','detail','estate_report','estate_team'):
                nav.return_value=stage
                self.assertEqual(start_stage(None,None,Plan()),'')
                self.assertEqual(start_stage(None,None,Plan(budget=60,estate=True)),stage)

    def test_f2_direct_takeover_respects_budget_switch(self):
        for stage in ('roam','training','todo'):
            r=self.route(budget=210,estate=True)
            r.page.return_value=stage
            order=Mock()
            order.attach_mock(r.select,'select')
            order.attach_mock(r.estate,'estate')
            r.execute()
            r.home.assert_not_called()
            r.setup.assert_not_called()
            self.assertEqual([c[0] for c in order.method_calls],['select','estate'])
        r=self.route(budget=0)
        r.page.return_value='roam'
        r.execute()
        r.select.assert_not_called()
        r.gifts.assert_called_once()

    def test_training_label_requires_inactive_f2_tab(self):
        import daily_vision as dv
        import numpy as np
        img=np.zeros((720,1280,3),np.uint8)
        reader=Mock()
        point=('历练',458,159)
        with patch('daily_vision.scene',return_value='roam') as scene:
            for rows in ([],[point,point],[('领取',458,159)],[('历练',458,298)]):
                reader.words.return_value=rows
                self.assertIsNone(dv.training_tab(reader,img))
            reader.words.return_value=[point]
            self.assertEqual(dv.training_tab(reader,img),point[1:])
            scene.return_value='world'
            self.assertIsNone(dv.training_tab(reader,img))
            scene.return_value='training'
            self.assertEqual(dv.training_tab(reader,img),())
            scene.return_value='todo'
            x,y=dv.T['xy_training']
            h,w=dv.T['training'].shape
            img[y:y+h,x:x+w]=dv.T['training'][:,:,None]
            self.assertIsNone(dv.training_tab(reader,img))

    def test_training_direct_mouse_and_retry_only_same_tab(self):
        pt=(458,159)
        for frames,expected in (([()],0),([pt,()],1),([pt,pt,()],2)):
            r=self.route(budget=210)
            r.h=1
            r.valid=Mock(return_value=True)
            r.stable.side_effect=frames
            r.page.return_value='roam'
            r.wait=Mock()
            with patch('daily.w.GetForegroundWindow',return_value=2),patch('daily.focus') as focus:
                r.todo('training')
                focus.assert_called_once_with(1)
            self.assertEqual(r.send.call_count,expected)
            for c in r.send.call_args_list:
                self.assertEqual(c.args[:2],('click',pt))
                self.assertTrue(c.kwargs['foreground'])
        for frames in ([pt,(465,159)],[pt,pt,pt]):
            r.stable.side_effect=frames
            r.send.reset_mock()
            with patch('daily.w.GetForegroundWindow',return_value=1),self.assertRaises(RuntimeError):
                r.open_training()
            self.assertEqual(r.send.call_count,len(frames)-1)

    def test_training_physical_click_never_falls_back_to_messages(self):
        r=Mock(plan=Plan(budget=210),h=1,stamp=0)
        with patch('daily.clock',return_value=0),patch('daily.perform') as fg,patch('daily.background_input') as bg:
            r.valid.return_value=False
            with self.assertRaises(RuntimeError):Route.send(r,'click',(458,159),foreground=True)
            fg.assert_not_called()
            r.valid.return_value=True
            Route.send(r,'click',(458,159),foreground=True)
            self.assertEqual(fg.call_args.args[2].point,(916,318))
            bg.assert_not_called()

    def test_navigation_turn_reclaims_foreground_after_user_switch(self):
        r=self.route(budget=210)
        r.h=1
        r.stamp=0
        r.shape=(720,1280)
        r.wait=Mock()
        foreground={'window':2}
        with patch('daily.w.GetForegroundWindow',side_effect=lambda:foreground['window']), \
             patch('daily.focus',side_effect=lambda h:foreground.__setitem__('window',h)) as focus, \
             patch('daily.clock',return_value=0), \
             patch('daily.perform') as fg,patch('daily.background_input') as bg:
            fg.return_value=True
            Route.send(r,'turn_left',(240,180),.12)
        focus.assert_called_once_with(1)
        fg.assert_called_once()
        bg.assert_not_called()

    def test_background_click_reclaims_foreground_before_claiming_estate(self):
        r=self.route(budget=210)
        r.h=1
        r.stamp=0
        r.shape=(720,1280)
        r.wait=Mock()
        foreground={'window':2}
        with patch('daily.w.GetForegroundWindow',side_effect=lambda:foreground['window']), \
             patch('daily.focus',side_effect=lambda h:foreground.__setitem__('window',h)) as focus, \
             patch('daily.clock',return_value=0), \
             patch('daily.perform') as fg,patch('daily.background_input') as bg:
            fg.return_value=True
            Route.send(r,'click',(237,76),.38)
        focus.assert_called_once_with(1)
        fg.assert_called_once()
        bg.assert_not_called()

    def test_setup_esc_returns_directly_or_through_menu(self):
        from test_defense import settings,exit_frame
        for via_menu in (True,False):
            r=self.route(budget=60)
            r.stable.return_value=False
            frames=[settings(795,'on')]
            if via_menu:frames.append(exit_frame('menu'))
            frames.append(exit_frame('world'))
            r.frame=lambda:frames[0]
            r.send.side_effect=lambda *args:frames.pop(0)
            r.wait=Mock()
            with patch('daily.clock',side_effect=lambda:float(r.wait.call_count)):
                Route.setup(r)
            self.assertEqual([c.args for c in r.send.call_args_list],[('menu',(),0)]*(1+via_menu))
            r.page.assert_called_once_with('world')

    def test_setup_resumes_in_place_only_when_required(self):
        for stage in ('settings','combat'):
            r=self.route(budget=60)
            r.page.return_value=stage
            r.execute()
            r.click.assert_not_called()
            r.home.assert_not_called()
            r.setup.assert_called_once()
            r.select.assert_called_once()
            r=self.route(budget=60,auto_combat=False)
            r.page.side_effect=[stage,'world']
            r.execute()
            r.click.assert_called_once_with(1230,42)
            r.setup.assert_not_called()

    def test_take_over_fight_then_select_configured_target(self):
        for stage in ('battle','loot','weekly_loot','claim'):
            r=self.route(budget=90,estate=True)
            r.page.side_effect=[stage,'world']
            r.stable.side_effect=[Bill(176,30,2,2),(30,2)]
            r.execute()
            self.assertEqual(r.book.confirmed,60)
            self.assertEqual(r.book.left,30)
            self.assertEqual([c.args for c in r.click.call_args_list],[(754,510),(470,660)])
            if stage=='claim':r.battle.assert_not_called()
            else:r.battle.assert_called_once_with(resume=stage)
            r.select.assert_called_once()
            r.estate.assert_called_once_with('world')

    def test_claim_mismatch_and_last_budget_unit(self):
        r=self.route(budget=30)
        r.stable.return_value=Bill(120,60,1,2)
        r.page.return_value='claim'
        with self.assertRaisesRegex(RuntimeError,'费用不符'):r.execute()
        r.click.assert_not_called()
        r=self.route(budget=30)
        r.page.side_effect=['claim','world']
        r.stable.side_effect=[Bill(180,30,2,2),Bill(180,30,1,2),(30,1)]
        r.execute()
        self.assertEqual(r.book.confirmed,30)
        r.select.assert_not_called()
        self.assertEqual(r.click.call_args_list[-1].args,(470,660))

    def test_old_receipt_is_not_a_new_payment(self):
        r=self.route(budget=60)
        r.page.side_effect=['result','world']
        r.stable.return_value=(30,2)
        r.execute()
        r.click.assert_called_once_with(470,660)
        self.assertEqual(r.book.confirmed,0)
        r.select.assert_called_once()

    def test_intermediate_pages_and_dispatch_are_not_repeated(self):
        r=self.route(estate=True,budget=60)
        r.page.side_effect=['got','estate_report']
        r.execute()
        r.click.assert_called_once_with(640,661)
        r.estate.assert_called_once_with('estate_report')
        r.select.assert_called_once()
        r=self.route()
        r.page.side_effect=['pass_up','pass_track']
        r.execute()
        r.click.assert_called_once_with(640,555)
        r.home.assert_called_once()
        r.gifts.assert_called_once()

    def test_resumed_detail_checks_name_before_entering(self):
        r=self.route(budget=60)
        r.page.side_effect=['detail','world']
        r.stable.return_value=('其他副本',2,30,120)
        r.execute()
        r.send.assert_called_once_with('menu')
        r.enter.assert_not_called()
        r.select.assert_called_once()


class Budgets(unittest.TestCase):
    def test_group_validation(self):
        self.assertEqual([len(t) for t in GROUPS.values()],[3,7,8,6,2])
        self.assertEqual(len(set(ALL_NAMES)),26)
        self.assertEqual(Plan().budget,0)
        for p in (dict(name='燃烧实验'),dict(tier=7),dict(budget=-1),dict(budget=270),
                  dict(budget=40),dict(budget=240),dict(launch=False,rewards=False),
                  dict(group='重案回顾',name='永恒与瞬息',budget=30)):
            with self.assertRaises(ValueError):Plan(**p)

    def test_auto_budget_by_initial_balance(self):
        for group,amounts in (('日常筹备',[(240,210),(211,210),(180,180),(150,150),(149,120),(120,120),(29,0)]),
                              ('重案回顾',[(240,180),(210,180),(150,120),(59,0)])):
            plan=Plan(group=group,name=GROUPS[group][0],budget=budget_limit(group))
            for balance,expected in amounts:
                with self.subTest(group=group,balance=balance):
                    book=Ledger(plan)
                    book.cap_to_balance(balance)
                    self.assertEqual(book.left,expected)
                    while book.left:
                        n=book.choice(Bill(balance,plan.unit,1,2))
                        book.reserve(Bill(balance,plan.unit,n,2))
                        balance-=n*plan.unit
                        again=book.settle((plan.unit,n))
                        self.assertEqual(again,book.confirmed<expected)
                    self.assertEqual(book.confirmed,expected)
                    self.assertEqual(book.choice(Bill(balance+1,plan.unit,1,2)),0)

    def test_low_balance_goes_home_without_travel(self):
        plan=Plan(budget=210)
        r=Mock(plan=plan,book=Ledger(plan))
        r.stable.return_value=((223,276),18)
        self.assertFalse(Route.select(r))
        r.home.assert_called_once()
        r.click.assert_not_called()
        self.assertIn('不足一份',r.book.summary())

    def test_preparation_matches_named_card_above_its_own_link(self):
        from daily_vision import destination
        reader=Mock()
        names=('实战锻炼','动机分析','资金筹集')
        links=[('前往',582,298),('前往',835,298),('前往',1088,298)]
        titles=[(name,x,208) for name,x in zip(names,(567,819,1073))]
        with patch('daily_vision.scene',return_value='training'):
            for i,name in enumerate(names):
                reader.words.return_value=titles+links[::-1]
                self.assertEqual(destination(reader,None,name),links[i][1:])
                reader.words.return_value=titles+links[:i]+links[i+1:]
                self.assertIsNone(destination(reader,None,name))

    def test_travel_requires_matching_dungeon_price_and_button_pair(self):
        import daily_vision as dv
        plan=Plan(group='行装整顿',name='狼王的狩猎',budget=210)
        titles=[(plan.name,998,42)]
        amounts=[('消耗精力：',1061,614),('30',1126,614)]
        buttons=[('前往',994,660),('追踪',1169,660)]
        def read(title=titles,cost=amounts,actions=buttons,single=False):
            v=Mock()
            v.words.side_effect=[title,cost,actions]
            with patch.object(dv,'scene',return_value='map'),patch.object(dv,'gray'),patch.object(dv,'has',return_value=single):
                return dv.travel(v,None,plan)
        self.assertEqual(read(),(994,659))
        self.assertEqual(read(cost=[('消耗精力：30',1083,614)],single=True),(1087,658))
        self.assertIsNone(read(title=[('督察的管制',998,42)]))
        self.assertIsNone(read(cost=[('消耗精力：60',1083,614)]))
        self.assertIsNone(read(actions=buttons[:1]))
        self.assertIsNone(read(actions=[('追踪',994,660),('前往',1169,660)]))

    def test_pin_prompt_must_only_confirm_travel(self):
        from daily_vision import pin_dialog
        prompt='是否快速移动到距离最近的思维图钉处并追踪目标'
        def check(text,action='确认'):
            v=Mock()
            v.words.side_effect=[[(text,636,352)],[('提示',640,276)],[('取消',526,427),(action,754,427)]]
            return pin_dialog(v,None)
        for suffix in ('？','?'):
            self.assertEqual(check(prompt+suffix),(754,427))
        self.assertIsNone(check('是否消耗30精力？'))
        self.assertIsNone(check(prompt+'？','购买'))

    def test_weekly_price_and_party_are_unambiguous(self):
        import daily_vision as dv
        reader=Mock()
        label=('消耗：',1092,622)
        value=('60',1143,622)
        for rows,expected in (([value,label],60),([value],None),([label,('60',1143,629)],None),
                              ([label,('600',1143,622)],None),([('补充',1092,622),value],None)):
            reader.words.return_value=rows
            self.assertEqual(dv.cost(reader,None),expected)
        quick=('快速编队',918,659)
        start=('开始战斗',1143,659)
        for buttons,title,expected in (([start,quick],'搭档',(1143,659)),([start],'搭档',None),
                ([quick,start],'确认',None),([quick,('购买',1143,659)],'搭档',None)):
            reader.words.side_effect=[buttons,[(title,90,44)]]
            self.assertEqual(dv.weekly_start(reader,None),expected)

    def test_weekly_card_goes_straight_to_matching_detail(self):
        plan=Plan(group='重案回顾',name='永恒与瞬息',budget=60)
        r=Mock(plan=plan,book=Ledger(plan),at_detail=False)
        info=(plan.name,2,60,72)
        r.stable.side_effect=[False,((233,542),72),(448,558),('detail',info),info]
        self.assertTrue(Route.select(r))
        self.assertTrue(r.at_detail)
        check=r.stable.call_args.args[0]
        with patch('daily.dv.scene',return_value='detail'),patch('daily.dv.detail') as detail:
            for candidate in (('告别与焚毁',2,60,72),(plan.name,2,30,72),(plan.name,2,60,None),info):
                detail.return_value=candidate
                self.assertEqual(check(None),('detail',info) if candidate==info else None)
        Route.enter(r)
        r.open_gate.assert_not_called()
        r.confirm_pin.assert_not_called()
        r.weekly_party.assert_called_once()
        self.assertEqual([c.args for c in r.click.call_args_list],[(233,542),(448,558),(1110,660)])
        r.stable.side_effect=[(plan.name,2,60,36)]
        with self.assertRaisesRegex(RuntimeError,'体力不足'):Route.enter(r)
        self.assertEqual(r.click.call_count,3)

    def test_start_at_gate_rechecks_dungeon_and_funds(self):
        plan=Plan(group='行装整顿',name='狼王的狩猎',budget=210)
        r=Mock(plan=plan,book=Ledger(plan))
        detail=(plan.name,2,30,127)
        r.stable.side_effect=[True,detail,detail]
        self.assertTrue(Route.select(r))
        self.assertEqual(r.book.limit,120)
        r.send.assert_called_once_with('F')
        r.todo.assert_not_called()
        Route.enter(r)
        r.open_gate.assert_not_called()
        r.click.assert_called_once_with(1110,660)
        r=Mock(plan=plan,book=Ledger(plan))
        r.stable.side_effect=[True,(plan.name,2,30,13)]
        self.assertFalse(Route.select(r))
        r.click.assert_not_called()
        self.assertEqual(r.book.limit,0)
        r=Mock(plan=plan,book=Ledger(plan))
        r.stable.side_effect=[True,('动机分析',2,30,240),((),0)]
        self.assertFalse(Route.select(r))
        r.todo.assert_called_once_with('training')
        r.click.assert_not_called()

    def test_start_near_clock_requires_open_prompt_and_checks_target(self):
        plan=Plan(group='行装整顿',name='狼王的狩猎',budget=210)
        r=Mock(plan=plan,book=Ledger(plan))
        r.stable.side_effect=['clock','clock',True,(plan.name,2,30,121)]
        self.assertTrue(Route.select(r))
        self.assertEqual([c.args[0] for c in r.send.call_args_list],['near','near','F'])
        self.assertTrue(r.at_detail)
        r.todo.assert_not_called()
        r=Mock(plan=plan,book=Ledger(plan))
        r.stable.side_effect=['clock']*4+[((),0)]
        self.assertFalse(Route.select(r))
        self.assertEqual([c.args[0] for c in r.send.call_args_list],['near']*3)
        r.todo.assert_called_once_with('training')

    def test_gate_profiles_exclude_plain_blue_light_and_loot(self):
        import daily_vision as dv
        import numpy as np
        import cv2
        a=np.zeros((720,1280,3),np.uint8)
        a[140:540,574:706]=(255,232,201)
        self.assertIsNone(dv.clock_center(a))
        for profile in dv.T['gate_profiles']:
            a[:]=0
            mask=cv2.resize(profile,(144,400),interpolation=cv2.INTER_NEAREST)>.25
            a[140:540,568:712][mask]=(255,232,201)
            self.assertIsNone(dv.marker(a))
            self.assertFalse(dv.clock_in_front(a))
            with patch('daily_vision.navigation',return_value='world'):
                self.assertTrue(dv.clock_in_front(a))
                self.assertFalse(dv.clock_in_front(np.roll(a,284,axis=1)))

    def test_hourglass_entrance_with_crossing_light(self):
        import daily_vision as dv
        import numpy as np
        import cv2
        for scale in (1,2,3):
            img=np.zeros((720,1280,3),np.uint8)
            w,h=66*scale,100*scale
            mask=cv2.resize(dv.T['hourglass_profile'],(w,h))>.42
            light=(255,230,200)
            img[120:120+h,640-w//2:640+w//2][mask]=light
            img[120+h//2:122+h//2,350:930]=light
            self.assertIsNone(dv.marker(img))
            with patch('daily_vision.navigation',return_value='world'):
                self.assertTrue(dv.clock_in_front(img))
                self.assertTrue(dv.clock_in_front(cv2.flip(img,1)))
                self.assertFalse(dv.clock_in_front(np.roll(img,220,axis=1)))
            with patch('daily_vision.navigation',return_value='menu'):
                self.assertFalse(dv.clock_in_front(img))
        self.assertIsNone(dv.clock_center(np.maximum(img,np.roll(img,265,axis=1))))
        img[:]=0
        for y in (200,380):img[y:y+18,585:695]=light
        self.assertIsNone(dv.clock_center(img))
        img[290:293,350:930]=light
        self.assertIsNone(dv.clock_center(img))

    def test_wolf_badge_tracking(self):
        import daily_vision as dv
        import numpy as np
        img=np.zeros((720,1280,3),np.uint8)
        plan=Plan(group='行装整顿',name='狼王的狩猎',budget=210)
        with patch.object(dv,'navigation',return_value='world'):
            self.assertIsNone(dv.wolf_target(img,plan))
            for k in ('wolf','wolf_mini'):
                x,y=dv.T['xy_'+k]
                h,w=dv.T[k].shape
                img[y:y+h,x:x+w]=dv.T[k][:,:,None]
            self.assertEqual(dv.wolf_target(img,plan),((1100,367),(160,67)))
            self.assertIsNone(dv.wolf_target(img,Plan()))
        with patch.object(dv,'navigation',return_value='menu'):
            self.assertIsNone(dv.wolf_target(img,plan))
        reader=Mock()
        for s,expected in (('119m',119),('701m',None),('119',None)):
            reader.words.return_value=[(s,702,391)]
            self.assertEqual(dv.wolf_distance(reader,img,(698,369)),expected)

    def test_high_gate_and_last_steps_to_prompt(self):
        import daily_vision as dv
        import numpy as np
        img=np.zeros((720,1280,3),np.uint8)
        plan=Plan(group='行装整顿',name='狼王的狩猎',budget=210)
        reader=Mock()
        reader.words.return_value=[(plan.name,544,81)]
        self.assertIsNone(dv.gate(reader,img,plan))
        h,w=dv.T['wolf'].shape
        img[42:42+h,531:531+w]=dv.T['wolf'][:,:,None]
        self.assertEqual(dv.gate(reader,img,plan),(544,81))
        reader.words.return_value=[('狼王',544,81)]
        self.assertIsNone(dv.gate(reader,img,plan))
        r=Mock(plan=plan,follow_pin=False)
        r.stable.side_effect=[13,'clock','open']
        Route.open_gate(r)
        self.assertEqual([c.args[0] for c in r.send.call_args_list],['walk','walk','F'])

    def test_first_visit_needs_a_manual_approach_from_the_pin(self):
        plan=Plan(group='潜质探索',name='腐化实验',budget=30)
        for pin in (True,False):
            r=Mock(plan=plan,follow_pin=pin)
            r.stable.return_value='open'
            Route.open_gate(r)
            message=r.note.call_args.args[0]
            reason=r.stable.call_args.args[1]
            self.assertEqual('手动跑到' in message,pin)
            self.assertEqual('解锁快速移动' in reason,pin)
            if pin:self.assertIn(plan.name,message)
            r.approach_wolf.assert_not_called()
            r.send.assert_called_once_with('F')

    def test_wolf_stops_when_route_is_blocked(self):
        r=Mock()
        r.stable.return_value=((700,369),(131,51))
        with patch('daily.dv.wolf_distance',return_value=119),patch('daily.dv.wolf_target',return_value=r.stable.return_value),patch('daily.dv.prompt',return_value=False):
            with self.assertRaisesRegex(RuntimeError,'距离没有缩短'):
                Route.approach_wolf(r)
        self.assertEqual([c.args[0] for c in r.send.call_args_list].count('right'),33)
        r.click.assert_not_called()

    def test_budget_remainder_and_extra_one_point(self):
        l=Ledger(Plan(budget=90))
        l.reserve(Bill(179,30,2,2))
        self.assertEqual(l.left,30)
        with self.assertRaises(RuntimeError):l.reserve(Bill(179,30,2,2))
        with self.assertRaises(RuntimeError):l.settle((30,1))
        self.assertEqual(l.pending,60)
        self.assertTrue(l.settle((30,2)))
        with self.assertRaises(RuntimeError):l.choice(Bill(179,30,2,2))
        with self.assertRaises(RuntimeError):l.reserve(Bill(119,30,2,2))
        l.reserve(Bill(120,30,1,2))
        self.assertFalse(l.settle((30,1)))
        self.assertEqual((l.left,l.pending,l.confirmed),(0,0,90))
        with self.assertRaises(RuntimeError):l.settle((30,1))

    def test_low_balance_wrong_price_no_double(self):
        l=Ledger(Plan(budget=120,double=False))
        self.assertEqual(l.choice(Bill(140,30,2,2)),1)
        self.assertEqual(l.choice(Bill(29,30,2,2)),0)
        with self.assertRaises(RuntimeError):l.reserve(Bill(29,30,1,2))
        with self.assertRaises(RuntimeError):l.choice(Bill(140,60,1,2))
        l=Ledger(Plan(group='重案回顾',name='永恒与瞬息',budget=120))
        self.assertEqual(l.choice(Bill(121,60,1,2)),2)
        self.assertEqual(l.choice(Bill(90,60,2,2)),1)
        self.assertEqual(Ledger(Plan()).choice(Bill(240,30,2,2)),0)

    def test_no_retry_after_timeout(self):
        r=Route.__new__(Route)
        r.reader=None
        r.note=Mock()
        r.book=Ledger(Plan(budget=120))
        r.click=Mock()
        b=Bill(119,30,2,2)
        r.stable=Mock(side_effect=[b,RuntimeError('timeout'),b])
        for _ in range(2):
            with self.assertRaises(RuntimeError):r.payout()
        r.click.assert_called_once_with(754,510)
        self.assertIn('60 点待核对',r.book.summary())

    def test_matching_receipt_cost_ignores_false_x2_badge(self):
        r=Route.__new__(Route)
        r.reader=None
        r.note=Mock()
        r.plan=Plan(budget=30)
        r.book=Ledger(r.plan)
        r.click=Mock()
        r.stable=Mock(side_effect=[Bill(60,30,1,2),(30,2)])
        self.assertFalse(r.payout())
        self.assertEqual((r.book.confirmed,r.book.pending),(30,0))
        self.assertEqual(r.click.call_args_list,[call(754,510),call(470,660)])

    def test_result_fee_requires_whole_line_above_retry(self):
        import daily_vision as dv
        reader=Mock()
        retry=('再来一次',810,658)
        split=[('消耗：',789,625),('：30',825,624)]
        for rows,expected in (([retry,('消耗：30',810,624)],30),([('消耗：30',810,624)],None),
                              ([retry,('消耗：60',460,624)],None),([retry,*split],None)):
            reader.words.side_effect=[split,rows]
            self.assertEqual(dv.cost(reader,None,True),expected)

    def test_weekly_loop_requires_completed_arena_and_handles_different_distances(self):
        import cv2
        import numpy as np
        import daily_vision as dv
        img=np.zeros((720,1280,3),np.uint8)
        def show(key):
            x,y=dv.T['xy_'+key]
            t=dv.T[key]
            h,w=t.shape
            img[y:y+h,x:x+w]=t[:,:,None]
        show('weekly_esc')
        self.assertFalse(dv.weekly_complete(img))
        show('weekly_done')
        self.assertTrue(dv.weekly_complete(img))
        self.assertIsNone(dv.weekly_marker(img))
        for key,scale in (('weekly_light',1),('weekly_light',2),('weekly_light',4),('weekly_close',6)):
            img[100:]=0
            t=cv2.resize(dv.T[key],None,fx=scale,fy=scale)
            h,w=t.shape
            img[240:240+h,480:480+w]=t[:,:,None]
            x,y=dv.weekly_marker(img)
            self.assertAlmostEqual(x,480+w//2,delta=8)
            self.assertAlmostEqual(y,240+h//2,delta=8)

    def test_weekly_completion_releases_attack_before_scanning(self):
        r=Mock(plan=Plan(group='重案回顾',name='永恒与瞬息',budget=60),h=1,stamp=0)
        with patch('daily.clock',return_value=0),patch('daily.Guard') as guard, \
             patch('daily.dv.weekly_complete',return_value=True),patch('daily.dv.navigation',return_value=''), \
             patch('daily.dv.prompt',return_value=True),patch('daily.dv.marker') as world_marker:
            guard.return_value.observe.side_effect=[('战斗中',(),''),('战斗中',(),''),None,None]
            Route.battle(r)
        r.attack.sustain.assert_not_called()
        r.attack.release.assert_called()
        world_marker.assert_not_called()
        r.send.assert_called_once_with('F')

    def test_weekly_search_and_approach_stop_at_prompt(self):
        r=Mock()
        finder=RewardApproach(weekly=True)
        with patch('daily.dv.navigation',return_value='') as nav,patch('daily.dv.weekly_complete',return_value=False) as done, \
             patch('daily.dv.weekly_marker',return_value=None) as marker,patch('daily.dv.prompt',return_value=False) as prompt:
            finder.step(r,None,1)
            done.return_value=True
            nav.return_value='menu'
            finder.step(r,None,2)
            marker.assert_not_called()
            r.send.assert_not_called()
            nav.return_value=''
            for t in (3,4):finder.step(r,None,t)
            r.send.assert_called_once_with('turn_right',(1040,180),.19)
            marker.return_value=(330,215)
            for t in (4.5,4.7):finder.step(r,None,t)
            r.send.assert_called_with('turn_left',(330,215),.12)
            marker.return_value=None
            for t in (5,5.6):finder.step(r,None,t)
            r.send.assert_called_with('turn_left',(240,180),.19)
            marker.return_value=(642,255)
            for t in (6,6.3):finder.step(r,None,t)
            r.send.assert_called_with('walk',delay=.17)
            prompt.return_value=True
            self.assertFalse(finder.step(r,None,7))
            self.assertTrue(finder.step(r,None,7.2))
            self.assertEqual([c.args[0] for c in r.send.call_args_list],['turn_right','turn_left','turn_left','walk','F'])

    def test_reward_keeps_approaching_until_two_take_prompts(self):
        r=Mock()
        finder=RewardApproach()
        with patch('daily.dv.navigation',return_value='world'),patch('daily.dv.prompt') as prompt,patch('daily.dv.marker') as marker:
            prompt.return_value=False
            marker.return_value=(943,168)
            self.assertFalse(finder.step(r,None,1))
            r.send.assert_not_called()
            finder.step(r,None,1.2)
            r.send.assert_called_once_with('turn_right',(943,168),.12)
            marker.return_value=(697,119)
            finder.step(r,None,2)
            finder.step(r,None,2.2)
            r.send.assert_called_with('near',delay=.25)
            marker.return_value=None
            for t in (3,3.5,4,5):finder.step(r,None,t)
            self.assertEqual(r.send.call_count,2)
            marker.return_value=(659,117)
            for t in (5.2,5.4):finder.step(r,None,t)
            self.assertEqual(r.send.call_count,3)
            prompt.return_value=True
            self.assertFalse(finder.step(r,None,5.7))
            self.assertTrue(finder.step(r,None,5.9))
            self.assertEqual([c.args[0] for c in r.send.call_args_list],['turn_right','near','near','F'])

    def test_flickering_reward_prompt_brakes_before_confirming(self):
        r=Mock()
        finder=RewardApproach()
        with patch('daily.dv.navigation',return_value='world'),patch('daily.dv.marker',return_value=(708,119)), \
             patch('daily.dv.prompt',side_effect=[False,False,True,False,False,True,True]):
            for t in (1,1.1,1.6,1.7,1.8,1.9):self.assertFalse(finder.step(r,None,t))
            r.send.assert_called_once_with('near',delay=.25)
            self.assertTrue(finder.step(r,None,2))
            r.send.assert_called_with('F')

    def test_blocked_turn_checks_new_frames_before_next_step(self):
        from daily import MovementBlocked
        r=Mock()
        r.send.side_effect=[MovementBlocked(),None]
        finder=RewardApproach()
        with patch('daily.dv.navigation',return_value='world'),patch('daily.dv.prompt',return_value=False), \
             patch('daily.dv.marker',side_effect=[(860,140),(860,140),(640,155),(640,155)]):
            for t in (1,1.2,2):self.assertFalse(finder.step(r,None,t))
            r.send.assert_called_once_with('turn_right',(860,140),.12)
            finder.step(r,None,2.2)
            r.send.assert_called_with('walk',delay=.17)

    def test_reward_ignores_non_game_scenes_and_stops_on_timeout(self):
        r=Mock()
        finder=RewardApproach()
        with patch('daily.dv.navigation',return_value='menu'),patch('daily.dv.prompt',return_value=False),patch('daily.dv.marker') as marker:
            for t in (4,6,8,12):finder.step(r,None,t)
            marker.assert_not_called()
            with self.assertRaises(RuntimeError):finder.step(r,None,66)
            r.send.assert_not_called()

    def test_daily_background_dispatch_and_stop(self):
        r=Mock(plan=Plan(),h=1,shape=(720,1280),stamp=0,identity=(1,10))
        r.stop.is_set.return_value=False
        with (patch('daily.w') as win,patch('daily.owner',return_value=r.identity),
              patch('daily.down',return_value=False),patch('daily.is_game',return_value=True),
              patch('daily.clock',return_value=0),patch('daily.perform') as fg,
              patch('daily.background_input') as bg):
            win.GetForegroundWindow.return_value=3
            win.IsIconic.return_value=False
            self.assertTrue(Route.valid(r))
            Route.send(r,'todo')
            self.assertTrue(bg.call_args.args[3]['daily_nav'])
            bg.return_value=False
            with self.assertRaises(RuntimeError):Route.send(r,'click',(223,125))
            fg.assert_not_called()
            r.plan=Plan(background=False)
            self.assertFalse(Route.valid(r))
            win.GetForegroundWindow.return_value=r.h
            self.assertTrue(Route.valid(r))
            Route.send(r,'menu')
            fg.assert_called_once()
            win.IsIconic.return_value=True
            self.assertFalse(Route.valid(r,True))
            win.IsIconic.return_value=False
            r.stop.is_set.return_value=True
            self.assertFalse(Route.valid(r,True))

    @patch('daily.w.GetForegroundWindow',return_value=1)
    def test_daily_auto_combat_default(self,foreground):
        r=Mock(plan=Plan(budget=60),h=1,shape=(720,1280),stamp=0)
        self.assertTrue(r.plan.auto_combat)
        r.attack.sustain.return_value=False
        with patch('daily.dv.navigation',return_value='world'),patch('daily.Guard') as guard,patch('daily.dv.prompt',return_value=True), \
             patch('daily.clock',return_value=0),patch('daily.perform') as dispatch:
            guard.return_value.observe.side_effect=[
                ('战斗中',(),''),('战斗中',(),''),('按键提示 · 右键化解',(),'guard'),('按键提示 · Shift 闪避',(),'dodge'),None,None]
            Route.battle(r)
        self.assertEqual(r.attack.update.call_count,4)
        self.assertEqual(r.attack.update.call_args.args[:4],(r.h,False,r.valid,r.shape))
        self.assertEqual([c[0] for c in r.attack.method_calls[:5]],['end_battle']+['update']*4)
        self.assertTrue(guard.return_value.observe.call_args.kwargs['prompts_only'])
        self.assertEqual([c.args[1] for c in dispatch.call_args_list],['guard','dodge'])
        r.send.assert_called_once_with('F')
        self.assertTrue(r.attack.release.called)

    def test_daily_background_combat_through_reward(self):
        self.assertTrue(Plan().background and Plan().combat_background)
        r=Mock(plan=Plan(budget=60,combat_background=True),h=1,shape=(720,1280),stamp=0)
        with patch('daily.dv.navigation',return_value='world'),patch('daily.Guard') as guard,patch('daily.dv.prompt',return_value=True) as prompt, \
             patch('daily.clock',return_value=0),patch('daily.w') as window,patch('daily.background_input') as bg:
            window.GetForegroundWindow.return_value=2
            guard.return_value.observe.side_effect=[
                ('战斗中',(),''),('战斗中',(),''),('按键提示 · 右键化解',(),'guard'),None,None,None]
            Route.battle(r)
        self.assertEqual(prompt.call_count,2)
        self.assertEqual(r.attack.update.call_count,3)
        self.assertTrue(all(c.args[1] for c in r.attack.update.call_args_list))
        self.assertEqual(bg.call_args.args[1],'guard')
        r.send.assert_called_once_with('F')

    def test_manual_combat_skips_setup_and_inputs(self):
        plan=Plan(budget=60,auto_combat=False)
        r=Mock(plan=plan,free=0,book=Ledger(plan))
        r.payout.return_value=False
        r.battle.side_effect=lambda:Route.battle(r)
        with patch('daily.Guard') as guard,patch('daily.active',side_effect=[True,True,False,False]), \
             patch('daily.dv.prompt',return_value=True):
            Route.execute(r)
        guard.assert_not_called()
        r.setup.assert_not_called()
        r.attack.update.assert_not_called()
        r.send.assert_called_once_with('F')
        r.payout.assert_called_once()
        r.gifts.assert_called_once()

    def test_no_spend_default_route(self):
        r=Mock(plan=Plan(),free=0,book=Ledger(Plan()))
        Route.execute(r)
        r.events.assert_not_called()
        r.stages.assert_called_once()
        r.gifts.assert_called_once()
        r.battle_pass.assert_called_once()
        r.setup.assert_not_called()
        r.select.assert_not_called()
        r.battle.assert_not_called()
        r.payout.assert_not_called()
        r.attack.release.assert_called_once()
        r.cam.close.assert_called_once()

    def test_order_and_cleanup(self):
        r=Mock(plan=Plan(budget=90),free=0,book=Ledger(Plan(budget=90)))
        r.payout.side_effect=[True,False]
        Route.execute(r)
        self.assertEqual([c[0] for c in r.mock_calls if c[0] not in ('home','page','book.summary')],
                         ['setup','select','enter','battle','payout','battle','payout',
                          'gifts','battle_pass','stages','attack.release','cam.close'])
        r.payout.side_effect=[False]
        r.stages.side_effect=RuntimeError('unknown')
        with self.assertRaises(RuntimeError):Route.execute(r)
        self.assertEqual(r.attack.release.call_count,2)

    def test_launch_only(self):
        d=Daily()
        d.plan=Plan(rewards=False)
        self.assertTrue(d.plan.launch_only)
        with patch('entry.Entry.loop',return_value='已进入大世界 · 任务完成') as run,patch('daily.locate') as locate:
            self.assertIn('已进入大世界',d.loop('',None))
            run.assert_called_once()
            locate.assert_not_called()

    def test_rewards_only_and_spend_only(self):
        for claim in (True,False):
            plan=Plan(launch=False,rewards=claim,budget=0 if claim else 30)
            r=Mock(plan=plan,free=0,book=Ledger(plan))
            r.select.return_value=False
            Route.execute(r)
            self.assertEqual([c[0] for c in r.method_calls if c[0] in ('events','stages','gifts','battle_pass')],
                             ['gifts','battle_pass','stages'] if claim else [])
            self.assertEqual(r.select.called,not claim)

    def test_no_fallthrough_login(self):
        d=Daily()
        with patch('entry.Entry.loop',return_value='验证'),patch('daily.locate') as locate:
            self.assertEqual(d.loop('',None),'验证')
            locate.assert_not_called()
