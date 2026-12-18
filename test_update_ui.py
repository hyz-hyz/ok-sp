"""Qt tests for the PyAppify update flow, with PyAppify's network calls replaced."""
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

import update_ui as ui


def spin(until, seconds=5):
    loop = QEventLoop()
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        loop.processEvents(QEventLoop.AllEvents, 20)
        time.sleep(0.01)
    return until()


class UpdatesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch.object(ui.pyappify, "app_version", "v0.1.3"))
        self.panel = p = QWidget()
        p.setAttribute(Qt.WA_DontShowOnScreen)
        p.update_button = QPushButton(p)
        p.update_status = QLabel(p)
        p.auto_update = SimpleNamespace(isChecked=lambda: True)
        p.worker = SimpleNamespace(preparing=False)
        p.running = p.entering = p.brewing = False
        p.notes = []
        p.note = p.notes.append
        self.closed = self.enterContext(patch.object(p, "close"))
        self.u = ui.Updates(p, True)
        self.u.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        self.addCleanup(self.u.shutdown)

    def test_newest_ignores_current_and_older(self):
        entries = [{"version": "v0.1.9"}, {"version": "v0.2.0"}, {"version": "v0.1.3"}, {"version": "v0.1.0"}]
        self.assertEqual(ui.newest(entries), {"version": "v0.2.0"})
        self.assertIsNone(ui.newest([{"version": "v0.1.3"}]))

    def test_update_text_is_only_changelog_notes(self):
        entry = {"version": "v0.2.4", "update_note": ["- 新增功能", "- 修复问题"]}
        self.assertEqual(ui.notes_text(entry), "- 新增功能\n- 修复问题")
        self.assertEqual(ui.notes_text({"version": "v0.2.4"}), "")

    def test_stalled_startup_check_is_skipped(self):
        cancelled = threading.Event()

        def stalled(**kw):
            kw["exit_event"].wait(10)
            cancelled.set()
            raise InterruptedError

        with patch.object(ui, "CHECK_MS", 100), patch.object(ui.pyappify, "get_versions", stalled):
            self.u.startup()
            self.assertTrue(spin(lambda: self.u.check_job is None))
        self.assertTrue(cancelled.wait(2))
        self.assertTrue(self.panel.update_button.isEnabled())
        self.assertIn("超时", self.panel.update_status.text())

    def test_check_reports_latest(self):
        with patch.object(ui.pyappify, "get_versions", return_value=[{"version": "v0.1.3"}]):
            self.u.check()
            self.assertTrue(spin(lambda: self.u.check_job is None))
        self.assertIn("最新", self.panel.update_status.text())
        self.assertIsNone(self.u.offered)

    def test_cancelled_download_keeps_current_version(self):
        started = threading.Event()

        def download(version, timeout, exit_event, start):
            started.set()
            exit_event.wait(10)
            raise InterruptedError

        with patch("pyappify.package_update.update_to_version", download):
            self.u.download("v0.2.0")
            self.assertTrue(started.wait(2))
            self.u.dialog.reject()
        self.assertIsNone(self.u.job)
        self.assertIsNone(self.u.stage)
        self.assertIn("取消", self.panel.update_status.text())
        self.closed.assert_not_called()

    def test_download_installs_only_when_idle_and_in_front(self):
        self.panel.running = True
        result = {"job_path": "C:/app/.update/package-job.json"}
        with patch("pyappify.package_update.update_to_version", return_value=result), \
                patch.object(ui, "start_install") as start, \
                patch.object(self.panel, "isActiveWindow", return_value=True):
            self.u.download("v0.2.0")
            self.assertTrue(spin(lambda: self.u.stage is not None))
            start.assert_not_called()
            self.panel.running = False
            self.assertTrue(spin(lambda: start.called))
        start.assert_called_once_with(result["job_path"])
        self.closed.assert_called_once()
        self.assertFalse(self.u.installing)

    def test_failed_download_reports_error(self):
        with patch("pyappify.package_update.update_to_version", side_effect=OSError("timed out")), \
                patch.object(ui.QMessageBox, "warning") as warning:
            self.u.download("v0.2.0")
            self.assertTrue(spin(lambda: self.u.job is None))
        warning.assert_called_once()
        self.assertIn("timed out", self.panel.update_status.text())


if __name__ == "__main__":
    unittest.main()
