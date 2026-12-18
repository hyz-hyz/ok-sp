"""First-run tests use temporary empty launcher files, never a running game."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QTimer,Qt
from PySide6.QtWidgets import QApplication
import app
import launcher_ui as ui


class LauncherPreferences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt=QApplication.instance() or QApplication([])

    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.cfg=self.root/'settings-standard.json'
        root=self.root/'示例 游戏'/'SilverPalaceLauncherCN'
        self.exe=root/'Launcher.exe'
        for path in (self.exe,root/'Silver Palace'/'SilverPalaceClient.exe',
                     root/'1.0'/'SilverPalaceLauncherCN.exe'):
            path.parent.mkdir(parents=True,exist_ok=True)
            path.touch()
        self.enterContext(patch.object(app,'CONFIG',self.root))
        self.enterContext(patch.object(app.Worker,'loop'))
        self.enterContext(patch.object(app,'locate',return_value=0))
        self.enterContext(patch.object(app,'read_only',return_value=False))
        self.discover=self.enterContext(patch.object(ui,'discover',return_value=''))
        self.daily=self.enterContext(patch.object(app.Daily,'begin'))

    def panel(self):
        p=app.Panel()
        self.addCleanup(p.close)
        p.window_monitor.stop()
        p.setAttribute(Qt.WA_DontShowOnScreen)
        p.show()
        return p

    def data(self):
        return json.loads(self.cfg.read_text(encoding='utf-8'))

    def respond(self,p,accept=True,settings=False,browse=False):
        real=ui.LauncherDialog
        class AutoDialog(real):
            def exec(self):
                self.setAttribute(Qt.WA_DontShowOnScreen)
                if browse:QTimer.singleShot(0,self.browse.click)
                QTimer.singleShot(0,self.confirm.click if accept else self.later.click)
                QTimer.singleShot(1000,self.reject)
                return super().exec()
        with patch.object(ui,'LauncherDialog',AutoDialog):
            if settings:p.entry_browse.click()
            else:ui.choose_launcher(p,first=True)
        self.assertTrue(p.timer.isActive())
        p.timer.stop()
        self.assertFalse(p.running or p.brewing or p.entering)

    def test_new_user_confirms_detected_path_once(self):
        self.discover.return_value=str(self.exe)
        p=self.panel()
        self.assertFalse(p.launcher_setup_done)
        self.assertFalse(self.data()['launcher_path'])
        self.respond(p)
        self.daily.assert_not_called()
        self.assertEqual(self.data()['launcher_path'],str(self.exe))
        self.assertTrue(self.data()['launcher_setup_done'])
        self.discover.return_value=''
        fresh=self.panel()
        with patch.object(ui,'LauncherDialog') as dialog:
            ui.choose_launcher(fresh,first=True)
            dialog.assert_not_called()
        self.assertTrue(fresh.pages['settings'].isAncestorOf(fresh.entry_browse))
        self.assertTrue(fresh.pages['settings'].isAncestorOf(fresh.entry_record))
        self.assertFalse(fresh.tasks.isAncestorOf(fresh.entry_path))
        self.assertIn('示例 游戏',fresh.entry_path.text())
        fresh.entry_record.setChecked(False)
        fresh.start_daily()
        self.assertEqual(self.daily.call_args.args[1:],(str(self.exe),None))
        self.assertFalse(fresh.entry_browse.isEnabled())
        fresh.entry_done('模拟完成')

    def test_skip_then_select_from_settings(self):
        p=self.panel()
        self.respond(p,accept=False)
        self.assertTrue(self.data()['launcher_setup_done'])
        self.assertEqual(self.data()['launcher_path'],'')
        fresh=self.panel()
        self.assertTrue(fresh.launcher_setup_done)
        fresh.timer.stop()
        picker=ui.LauncherDialog(fresh,'',False)
        self.assertFalse(picker.confirm.isEnabled())
        with patch.object(ui.QFileDialog,'getOpenFileName',
                          side_effect=[(str(self.root/'Launcher.exe'),''),('',''),(str(self.exe),'')]):
            picker.choose()
            self.assertFalse(picker.confirm.isEnabled())
            self.assertFalse(picker.error.isHidden())
            picker.choose()
            self.assertFalse(picker.confirm.isEnabled())
            picker.choose()
            self.assertTrue(picker.confirm.isEnabled())
        self.exe.unlink()
        picker.save()
        self.assertFalse(picker.confirm.isEnabled())
        self.assertNotEqual(picker.result(),ui.QDialog.Accepted)
        self.exe.touch()
        fresh.timer.start()
        with patch.object(ui.QFileDialog,'getOpenFileName',return_value=(str(self.exe),'')):
            self.respond(fresh,settings=True,browse=True)
        self.assertEqual(self.data()['launcher_path'],str(self.exe))
        fresh.timer.start()
        self.respond(fresh,accept=False,settings=True)
        self.assertEqual(self.data()['launcher_path'],str(self.exe))
        self.daily.assert_not_called()

    def test_legacy_auto_path_does_not_interrupt_upgrade(self):
        self.cfg.write_text('{"launcher_path":"","entry_record":false}',encoding='utf-8')
        self.discover.return_value=str(self.exe)
        p=self.panel()
        self.assertTrue(p.launcher_setup_done)
        self.assertFalse(p.entry_record.isChecked())
        self.assertEqual(p.launcher_path,'')
        self.assertIn(str(self.exe),p.entry_path.text())

    def test_stale_legacy_path_prompts_without_running(self):
        self.cfg.write_text('{"launcher_path":"missing.exe"}',encoding='utf-8')
        p=self.panel()
        self.assertFalse(p.launcher_setup_done)
        self.respond(p,accept=False)
        self.daily.assert_not_called()
