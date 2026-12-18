"""Offline order confirmation and guarded retries. Never use game input."""
from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock,call,patch

import numpy as np

from affairs import CafeAnalyzer,CafeBot,core
from coffee import CONFIG
from screen import CaptureUnavailable,StaleFrame


class CoffeeSelection(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg=core.load_config(CONFIG)

    def setUp(self):
        self.bot=bot=CafeBot.__new__(CafeBot)
        bot.config=self.cfg
        bot.retry_cursor=True
        bot.screen=bot.input=Mock()
        bot.screen.stop.wait.return_value=False
        bot.analyzer=Mock()
        bot._wait_for_target_markers=Mock(return_value=False)
        self.read=bot.analyzer.pending_selection
        self.bean=self.order(0,(0,))
        self.pair=self.order(0,(0,4))
        self.mix=self.order(1,(4,6))

    def order(self,n,indices):
        step=self.cfg.steps[n]
        targets=tuple(core.TargetMatch(i,index,step.candidates[index],60,1)
                      for i,index in enumerate(indices))
        return core.Observation(step,{},0,False,targets,(False,)*len(step.candidates))

    def confirm(self,order):
        clicked=tuple(m for m in order.target_matches if not order.marker_states[m.candidate_index])
        return self.bot._confirm_selection(order,clicked)

    def test_session_advances_only_after_missed_bean_is_confirmed(self):
        self.bot.analyzer.analyze.side_effect=[self.bean,core.Observation(None,{},99,True)]
        self.read.side_effect=[{0},{0},set(),set()]
        with patch.object(core,'esc_pressed',return_value=False):
            self.assertEqual(self.bot._run_session(),0)
        first,retry=self.bot.input.click.call_args_list
        self.assertEqual(first,call(self.bean.clicks[0]))
        self.assertEqual(retry.args,first.args)
        self.assertIn('retry_check',retry.kwargs)
        self.bot.input.press.assert_called_once_with('space')

    def test_manual_marker_deadline_is_shorter_but_daily_uses_config(self):
        self.bot._wait_for_target_markers.side_effect=[False,True,True]
        self.read.side_effect=[{0},{0},set(),set()]
        self.assertTrue(self.confirm(self.bean))
        self.bot.retry_cursor=None
        self.assertTrue(self.confirm(self.bean))
        self.assertEqual([c.args[1] for c in self.bot._wait_for_target_markers.call_args_list],
                         [.65,.65,self.cfg.marker_settings.click_confirm_timeout_seconds])
        first,second,daily=self.bot._wait_for_target_markers.call_args_list
        self.assertEqual(first.kwargs,{'poll_interval_seconds':.05})
        self.assertEqual(second.kwargs,first.kwargs)
        self.assertFalse(daily.kwargs)
        self.bot.input.click.assert_called_once()

    def test_marker_polling_sleeps_only_while_unlit_and_within_deadline(self):
        bot=self.bot
        bot.screen.grab_regions.return_value=(np.zeros((48,48),np.uint8),)
        bot.analyzer.marker_lit.side_effect=[False,False,True]
        with patch.object(core,'esc_pressed',return_value=False),patch.object(core,'time') as clock:
            clock.monotonic.side_effect=[0.,0.,.05]
            self.assertTrue(core.CoffeeBot._wait_for_target_markers(
                bot,self.bean.target_matches,.08,poll_interval_seconds=.05))
        self.assertEqual(bot.screen.grab_regions.call_count,3)
        self.assertEqual(clock.sleep.call_args_list,[call(.05),call(.03)])

    def test_normal_and_late_success_never_retry(self):
        self.bot._wait_for_target_markers.return_value=True
        self.assertTrue(self.confirm(self.bean))
        self.read.assert_not_called()
        self.bot._wait_for_target_markers.return_value=False
        self.read.side_effect=[{0},set(),set()]
        self.assertTrue(self.confirm(self.bean))
        self.bot.input.click.assert_not_called()

    def test_only_missing_cup_is_retried(self):
        self.read.side_effect=[{4},{4},set(),set()]
        self.assertTrue(self.confirm(self.pair))
        self.bot.input.click.assert_called_once()
        self.assertEqual(self.bot.input.click.call_args.args,(self.pair.clicks[1],))

    def test_two_missing_additions_and_delayed_markers(self):
        self.read.side_effect=[{4,6},{4,6},{4,6},{4,6},set(),set()]
        self.assertTrue(self.confirm(self.mix))
        first,second=self.bot.input.click.call_args_list
        self.assertEqual([first.args[0],second.args[0]],list(self.mix.clicks))
        self.read.side_effect=[{6},{6}]
        self.assertFalse(first.kwargs['retry_check']())
        self.assertTrue(second.kwargs['retry_check']())

    def test_change_while_waiting_for_cursor_suppresses_retry(self):
        for late in (None,set(),{0}):
            with self.subTest(late=late):
                self.read.side_effect=[{4},{4},late,set(),set()]
                def send(point,**opts):
                    self.assertFalse(opts['retry_check']())
                    return False
                self.bot.input.click.side_effect=send
                self.assertTrue(self.confirm(self.pair))

    def test_already_lit_target_is_never_toggled_even_if_it_goes_dark(self):
        order=replace(self.pair,marker_states=(True,False,False,False,False,False))
        self.read.side_effect=[{0,4},{0,4},{0},{0}]
        with self.assertRaisesRegex(core.BotError,'果香型'):
            self.confirm(order)
        self.assertEqual(self.bot.input.click.call_count,1)
        self.assertEqual(self.bot.input.click.call_args.args,(order.clicks[1],))

    def test_disabled_cursor_and_daily_task_are_separate(self):
        self.bot.retry_cursor=False
        self.read.side_effect=[{0},{0},set(),set()]
        self.assertTrue(self.confirm(self.bean))
        self.assertIsNone(self.bot.input.click.call_args.kwargs.get('retry_check'))
        self.bot.retry_cursor=None
        self.assertFalse(self.confirm(self.bean))
        self.bot.input.click.assert_called_once()

    def test_stale_frame_breaks_consecutive_misses_and_stop_interrupts(self):
        self.read.side_effect=[{0},StaleFrame(),{0},CaptureUnavailable(),set(),set()]
        self.assertTrue(self.confirm(self.bean))
        self.bot.screen.stop.wait.return_value=True
        self.read.side_effect=[{0}]
        with self.assertRaises(core.AbortRequested):
            self.confirm(self.bean)
        self.bot.input.click.assert_not_called()

    def test_unconfirmed_order_never_retries(self):
        self.read.return_value=None
        with self.assertRaisesRegex(core.BotError,'同一订单'):
            self.confirm(self.bean)
        self.bot.input.click.assert_not_called()

    def test_permanent_miss_fails_without_advancing_or_looping(self):
        self.bot.analyzer.analyze.return_value=self.bean
        self.read.return_value={0}
        with patch.object(core,'esc_pressed',return_value=False):
            with self.assertRaisesRegex(core.BotError,'仍未选中果香型'):
                self.bot._run_session()
        self.assertEqual(self.bot.input.click.call_count,3)  # Original click and two verified retries.
        self.bot.input.press.assert_not_called()

    def test_second_retry_is_for_the_missing_large_cup_only(self):
        order=self.order(0,(1,5))
        self.read.side_effect=[{1,5}]*2+[{5}]*6+[set()]*2
        self.assertTrue(self.confirm(order))
        self.assertEqual([c.args[0] for c in self.bot.input.click.call_args_list],
                         [order.clicks[0],order.clicks[1],order.clicks[1]])
        self.bot.screen.stop.wait.assert_any_call(.35)
        final=self.bot.input.click.call_args.kwargs
        self.read.side_effect=[{5},{1,5},set(),None]
        self.assertTrue(final['retry_check']())
        for _ in range(3):self.assertFalse(final['retry_check']())

    def test_late_cup_during_settle_cancels_last_retry(self):
        self.read.side_effect=[{4}]*4+[StaleFrame(),{4},set(),set()]
        self.assertTrue(self.confirm(self.pair))
        self.bot.input.click.assert_called_once()

    def test_refused_click_or_once_lit_marker_never_retried_again(self):
        for sent,lit in ((False,False),(None,True)):
            with self.subTest(sent=sent,lit=lit):
                self.bot.input.click.reset_mock()
                self.bot.input.click.return_value=sent
                self.bot._wait_for_target_markers.side_effect=[False,lit]
                self.read.return_value={4}
                with self.assertRaisesRegex(core.BotError,'仍未选中中杯'):
                    self.confirm(self.pair)
                self.bot.input.click.assert_called_once()
                self.bot.input.press.assert_not_called()

    def test_f8_while_waiting_for_final_retry(self):
        self.read.return_value={4}
        self.bot.screen.stop.wait.side_effect=lambda s:s==.35
        with self.assertRaises(core.AbortRequested):self.confirm(self.pair)
        self.bot.input.click.assert_called_once()

    def test_disabled_cursor_still_cannot_move_on_last_retry(self):
        self.bot.retry_cursor=False
        self.read.side_effect=[{4}]*6+[set()]*2
        self.assertTrue(self.confirm(self.pair))
        self.assertEqual(self.bot.input.click.call_count,2)
        for sent in self.bot.input.click.call_args_list:
            self.assertIsNone(sent.kwargs['retry_check'])

    def test_confirmation_reads_live_order_instead_of_step1_cache(self):
        a=CafeAnalyzer.__new__(CafeAnalyzer)
        a.config=self.cfg
        a._recorded_order_row=Mock()
        a._detect_step=Mock(return_value=(self.mix.step,{}))
        a._get_candidate_descriptors=Mock()
        a._match_targets=Mock(return_value=self.mix.target_matches)
        img=np.zeros((1536,2730,3),np.uint8)
        self.assertEqual(a.pending_selection(img,self.mix),{4,6})
        a.marker_rect(self.mix.step.candidates[4]).crop(img)[:]=230
        self.assertEqual(a.pending_selection(img,self.mix),{6})
        a.marker_rect(self.mix.step.candidates[6]).crop(img)[:]=180
        self.assertIsNone(a.pending_selection(img,self.mix))
        a.marker_rect(self.mix.step.candidates[6]).crop(img)[:]=0
        a._match_targets.return_value=self.order(1,(3,6)).target_matches
        self.assertIsNone(a.pending_selection(img,self.mix))
        a._detect_step.return_value=self.bean.step,{}
        self.assertIsNone(a.pending_selection(img,self.mix))
