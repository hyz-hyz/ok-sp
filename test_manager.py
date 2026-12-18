"""Offline checks for the launcher, settings, game prompt and exit boundaries."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,Mock

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel
import app
import daily
from entry import Cue
from screen import Capture
import update_ui as ui


class ManagerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt=QApplication.instance() or QApplication([])

    def setUp(self):
        base=tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.root=Path(base.name)

    def test_native_version_controls(self):
        with (patch('app.CONFIG',self.root),patch('app.Worker.loop'),
              patch('app.locate',return_value=0),patch('app.read_only',return_value=False),
              patch.object(ui.pyappify,'open_updater') as updater,
              patch.object(ui.pyappify,'show_pyappify',return_value=123) as launcher,
              patch.object(ui.pyappify,'can_show_updater',return_value=True),
              patch.object(ui.pyappify,'is_package_install',return_value=True)):
            for managed in (False,True):
                with self.subTest(managed=managed),patch('pyappify.updates.uses_launcher',return_value=managed):
                    p=app.Panel()
                    try:
                        p.updates.job=object()
                        p.manage_version.click()
                        updater.assert_not_called()
                        launcher.assert_not_called()
                        p.updates.job=None
                        p.manage_version.click()
                        (launcher if managed else updater).assert_called_once_with()
                        (updater if managed else launcher).assert_not_called()
                    finally:
                        p.updates.job=None
                        p.close()
                        launcher.reset_mock()
                        updater.reset_mock()

    def test_preferences_and_tasks(self):
        with (patch('app.CONFIG',self.root),patch('app.Worker.loop'),
              patch('app.locate',return_value=0),patch('app.read_only',return_value=False),
              patch.object(Capture,'preferred','WGC')):
            p=app.Panel()
            try:
                p.timer.stop()
                p.window_monitor.stop()
                p.setAttribute(Qt.WA_DontShowOnScreen)
                p.show()
                p.switchTo(p.pages['settings'])
                self.qt.processEvents()
                self.assertTrue(p.monthly_prompt.isChecked())
                self.assertFalse(p.daily_exit.isChecked())
                p.theme_selector.group.button(1).click()
                p.auto_update.setChecked(False)

                p.monthly_prompt.setChecked(False)
                p.window_panel.cursor.setChecked(False)
                self.assertFalse(p.cursor_sync)
                self.assertFalse(p.worker.cfg['cursor_sync'])
                p.window_panel.cursor.setChecked(True)
                self.assertTrue(p.worker.cfg['cursor_sync'])
                p.window_panel.cursor.setChecked(False)
                p.window_panel.refresh()
                p.window_panel.capture['WGC HDR'].click()
                self.assertEqual(Capture.preferred,'WGC HDR')
                self.assertEqual(p.method.text(),'WGC_HDR')
                self.assertTrue(p.buttons['background'].isChecked())
                self.assertTrue(p.worker.cfg['combat_background'])
                self.assertFalse(p.worker.cfg['auto_combat'])
                p.window_panel.interact[False].click()
                self.assertFalse(p.buttons['background'].isChecked())
                self.assertFalse(p.worker.cfg['combat_background'])
                p.daily_exit.setChecked(True)
                cfg=json.loads(p.cfgpath.read_text(encoding='utf-8'))
                self.assertEqual(cfg['theme'],'light')
                self.assertFalse(cfg['cursor_sync'] or cfg['monthly_prompt'] or cfg['check_updates'])
                self.assertNotIn('vine_restore',cfg)
                self.assertNotIn('skip_manager',cfg)
                self.assertNotIn('daily_exit',cfg)
                with patch.object(p.daily,'begin') as begin:
                    p.start_daily()
                    plan=begin.call_args.args[0]
                    self.assertFalse(plan.monthly_prompt or p.monthly_prompt.isEnabled())
                    self.assertTrue(plan.exit_after)
                    self.assertFalse(plan.background)
                    p.entry_done('模拟结束')
                    self.assertFalse(p.daily_exit.isChecked())
                    self.assertTrue(p.monthly_prompt.isEnabled())
                self.assertFalse(p.running or p.entering or p.brewing)
            finally:
                p.close()

    def test_daily_targets_and_budget_opt_in(self):
        names=('实战锻炼','动机分析','资金筹集')
        labels=('角色经验 · 实战锻炼','武器经验 · 动机分析','盎司 · 资金筹集')
        (self.root/'settings-standard.json').write_text(json.dumps({'daily_name':names[1]}),encoding='utf8')
        with (patch('app.CONFIG',self.root),patch('app.Worker.loop'),patch('app.locate',return_value=0),
              patch('app.read_only',return_value=False)):
            p=app.Panel()
            try:
                p.timer.stop()
                p.window_monitor.stop()
                p.tasks.select('daily')
                self.assertTrue(p.daily_name.isVisibleTo(p.tasks.pages['daily']))
                page=p.tasks.pages['daily']
                reminders=[w for w in page.findChildren(QLabel) if '解锁传送点' in w.text()]
                self.assertEqual(len(reminders),1)
                warning=reminders[0]
                self.assertTrue(warning.isVisibleTo(page) and warning.wordWrap())
                self.assertEqual(warning.property('ink'),'danger')
                self.assertIn('手动跑到副本入口',warning.text())
                self.assertEqual(p.daily_estate.text(),'一键派遣')
                p.daily_estate.setChecked(True)
                self.assertTrue(json.loads(p.cfgpath.read_text(encoding='utf8'))['daily_estate'])
                self.assertFalse(p.daily_spend.isChecked())
                self.assertEqual(p.daily_group.currentText(),'日常筹备')
                self.assertEqual(p.daily_name.currentIndex(),1)
                self.assertEqual(tuple(p.daily_name.itemText(i) for i in range(p.daily_name.count())),labels)
                with patch.object(p.daily,'begin') as begin:
                    p.start_daily()
                    self.assertEqual(begin.call_args.args[0].budget,0)
                    self.assertTrue(begin.call_args.args[0].estate)
                    self.assertFalse(p.daily_name.isEnabled())
                    p.entry_done('模拟结束')
                    for i,name in enumerate(names):
                        p.daily_name.setCurrentIndex(i)
                        self.assertEqual(json.loads(p.cfgpath.read_text(encoding='utf8'))['daily_name'],name)
                        p.daily_spend.setChecked(True)
                        self.assertIn(labels[i],p.daily_fee.text())
                        p.daily_go.click()
                        plan=begin.call_args.args[0]
                        self.assertEqual((plan.group,plan.name,plan.unit,plan.budget),('日常筹备',name,30,210))
                        p.entry_done('模拟结束')
                        self.assertTrue(p.daily_spend.isChecked())
                        self.assertTrue(json.loads(p.cfgpath.read_text(encoding='utf8'))['daily_spend'])
                    p.daily_group.setCurrentIndex(4)
                    self.assertEqual(p.daily_limit(),180)
                    self.assertEqual(json.loads(p.cfgpath.read_text(encoding='utf8'))['daily_budget'],210)
                    p.daily_group.setCurrentIndex(0)
                    self.assertEqual(p.daily_limit(),210)
                    p.daily_group.setCurrentIndex(4)
                    p.daily_budget.setValue(60)
                    self.assertEqual(p.daily_limit(),60)
                p.daily_group.setCurrentIndex(1)
                self.assertEqual(p.daily_limit(),60)
                self.assertEqual(p.daily_name.currentData(),'燃烧实验')
                self.assertEqual(p.daily_name.currentText(),'燃烧实验')
                p.daily_budget.setValue(150)
                self.assertEqual(json.loads(p.cfgpath.read_text(encoding='utf8'))['daily_budget'],150)
                p.tasks.reset['daily'].click()
                self.assertEqual(p.daily_budget.value(),210)
                self.assertEqual(p.daily_name.currentText(),labels[0])
                self.assertFalse(p.daily_spend.isChecked())
            finally:
                p.close()

    def test_daily_resume_preferences_and_preview_do_not_start_a_run(self):
        with (patch('app.CONFIG',self.root),patch('app.Worker.loop'),patch('app.locate',return_value=0),
              patch('app.read_only',return_value=False)):
            for cfg,expected in (({},210),({'daily_budget':90,'background':False},90)):
                (self.root/'settings-standard.json').write_text(json.dumps(cfg),encoding='utf8')
                for restart in (False,True):
                    p=app.Panel()
                    try:
                        p.timer.stop()
                        p.window_monitor.stop()
                        self.assertEqual(p.daily_spend.isChecked(),restart)
                        p.daily_spend.setChecked(True)
                        with patch.object(p.daily,'begin') as begin:
                            p.tasks.quick['daily'].click()
                            self.assertIn('运行任务',p.daily_status.text())
                            begin.assert_not_called()
                            p.daily_go.click()
                            begin.assert_called_once()
                            self.assertEqual(begin.call_args.args[0].budget,expected)
                            self.assertEqual(begin.call_args.args[0].background,cfg.get('background',True))
                            p.entry_done('模拟结束')
                    finally:
                        p.close()

    def test_login_prompt(self):
        flow=daily.Daily()
        with patch('daily.Entry.detect',return_value=Cue('reward',(100,200))) as detect:
            self.assertEqual(flow.detect(None,True,None).kind,'reward')
            flow.plan=app.DailyPlan(monthly_prompt=False)
            self.assertEqual(flow.detect(None,True,None).kind,'manual_reward')
            detect.return_value=Cue('monthly',(640,565))
            self.assertEqual(flow.detect(None,True,None).kind,'manual_reward')
            detect.return_value=Cue('monthly_close',(640,566),'28')
            self.assertEqual(flow.detect(None,True,None).kind,'manual_reward')
            detect.return_value=Cue('auth')
            self.assertEqual(flow.detect(None,True,None).kind,'auth')

    def test_exit_once_only_when_safe(self):
        flow=daily.Daily()
        flow.stop=Mock()
        flow.stop.wait.return_value=False
        with (patch('daily.w') as windows,patch('daily.owner',return_value=7),
              patch('daily.down',return_value=False) as down,patch('daily.is_game',return_value=True),
              patch('daily.read_only',return_value=False)):
            flow.finish(20,7,'结束')
            flow.plan=app.DailyPlan(exit_after=True)
            flow.finish(20,8,'结束')
            down.return_value=True
            flow.finish(20,7,'结束')
            windows.PostMessage.assert_not_called()
            self.assertFalse(flow.close_assistant)
            down.return_value=False
            windows.IsWindow.return_value=False
            flow.finish(20,7,'结束')
            windows.PostMessage.assert_called_once_with(20,0x0010,0,0)
            self.assertTrue(flow.close_assistant)
