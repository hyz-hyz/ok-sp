"""Check, download and install updates through PyAppify without blocking the panel.

PyAppify installs (setup EXEs and the portable ZIP) download from Mirror酱 with a
CD-KEY, otherwise from GitHub Releases. The download runs in the background and
can be cancelled; the verified package is installed only once the assistant is
idle and in front, then OK-SP restarts. A source checkout only reports releases.
"""
import logging
import os
import threading

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QLabel, QMessageBox, QProgressBar,
                               QPushButton, QVBoxLayout)

import pyappify

RELEASES = "https://github.com/Els00Qan/ok-sp/releases"
VERSION = pyappify.app_version or "开发版"
CHECK_MS = 6000      # the startup check gives up after this
CHECK_TIMEOUT = 6    # seconds without an answer from a source
STALL_TIMEOUT = 15   # seconds without data before a download is cancelled


def newest(entries):
    """The newest entry above the running version, or None."""
    best = None
    for entry in entries or ():
        version = entry.get("version") if isinstance(entry, dict) else None
        if not version or not pyappify.is_greater_version(version, pyappify.app_version):
            continue
        if best is None or pyappify.is_greater_version(version, best["version"]):
            best = entry
    return best


def notes_text(entry):
    """The update dialog shows only the release changelog, without boilerplate."""
    return "\n".join(pyappify.entry_notes(entry, "zh_CN") or []).strip()


def start_install(job_path):
    """Start PyAppify's applier for a downloaded package; it waits for this process to exit."""
    from pyappify import package_update
    folder = os.path.dirname(job_path)
    package_update._start_applier(os.path.join(folder, package_update.APPLY_SCRIPT), job_path, folder)


class Progress(logging.Handler):
    """Forward PyAppify's "downloaded N% of" log lines as a percentage."""

    def __init__(self, emit):
        super().__init__(logging.INFO)
        self.report = emit

    def emit(self, record):
        if record.msg.startswith("pyappify downloaded %d%%") and record.args:
            self.report(int(record.args[0]))


class Updates(QObject):
    checked = Signal(object, object, str)
    downloaded = Signal(object, object, str)
    progress = Signal(int)

    def __init__(self, panel, packaged):
        super().__init__(panel)
        self.panel = panel
        self.packaged = packaged
        self.offered = None
        self.check_job = None   # cancel event of the running check
        self.job = None         # cancel event of the running download
        self.stage = None       # (version, job path) of a verified download
        self.installing = False
        self.closing = False
        self.checked.connect(self.on_checked)
        self.downloaded.connect(self.on_downloaded)
        self.progress.connect(self.on_progress)
        self.prompt_timer = QTimer(self)
        self.prompt_timer.setInterval(1500)
        self.prompt_timer.timeout.connect(self.offer)
        self.install_timer = QTimer(self)
        self.install_timer.setInterval(1500)
        self.install_timer.timeout.connect(self.install)
        self.watch = QTimer(self)
        self.watch.setSingleShot(True)
        self.watch.timeout.connect(self.check_timeout)

        self.dialog = QDialog(panel)
        self.dialog.setWindowTitle("更新 OK-SP")
        self.dialog.setMinimumWidth(380)
        layout = QVBoxLayout(self.dialog)
        self.label = QLabel()
        self.label.setTextFormat(Qt.PlainText)
        self.bar = QProgressBar()
        self.cancel_button = QPushButton("取消更新")
        self.cancel_button.clicked.connect(self.dialog.reject)
        self.dialog.rejected.connect(self.cancel)
        layout.addWidget(self.label)
        layout.addWidget(self.bar)
        layout.addWidget(QLabel("下载时可继续使用助手，取消不会影响当前版本。"))
        layout.addWidget(self.cancel_button, alignment=Qt.AlignRight)

    # --- checking -------------------------------------------------------------

    def startup(self):
        if self.packaged and self.panel.auto_update.isChecked():
            self.check(quiet=True)

    def check(self, quiet=False):
        if self.check_job or self.job or self.stage or self.installing or self.closing:
            return
        if not pyappify.app_version:
            self.report("源码运行无版本号，请在 GitHub 查看正式版。")
            return
        self.prompt_timer.stop()
        self.panel.update_button.setEnabled(False)
        self.panel.update_status.setText("正在检查新版本…")
        cancel = self.check_job = threading.Event()
        if quiet:
            self.watch.start(CHECK_MS)

        def work():
            try:
                entries = pyappify.get_versions(number_versions=5, release_only=True,
                                                timeout=CHECK_TIMEOUT, exit_event=cancel)
            except InterruptedError:
                return
            except Exception as e:
                self.checked.emit(cancel, None, "检查失败 · " + (str(e) or type(e).__name__))
            else:
                self.checked.emit(cancel, newest(entries), "")

        threading.Thread(target=work, daemon=True).start()

    def check_timeout(self):
        if self.check_job:
            self.check_job.set()
            self.check_job = None
            self.panel.update_button.setEnabled(True)
            self.report("启动检查超时，已跳过。可在「关于」重新检查。")

    def on_checked(self, cancel, entry, error):
        if cancel is not self.check_job or self.closing:
            return
        self.check_job = None
        self.watch.stop()
        self.panel.update_button.setEnabled(True)
        self.offered = entry
        if not entry:
            self.report(error or f"当前已是最新正式版  ·  {VERSION}")
        elif not self.packaged:
            self.report(f"发现 {entry['version']}，请从 GitHub 更新源码。")
        else:
            self.report(f"发现 {entry['version']}，助手空闲且窗口在前台时提示安装。")
            self.prompt_timer.start()
            self.offer()

    def report(self, text):
        self.panel.update_status.setText(text)
        self.panel.note(text)

    def busy(self):
        p = self.panel
        return p.running or p.entering or p.brewing or p.worker.preparing

    def ready(self):
        p = self.panel
        return not self.busy() and p.isActiveWindow() and not QApplication.activeModalWidget()

    # --- offering and downloading ---------------------------------------------

    def offer(self):
        if self.closing or self.job or self.stage or not self.offered or not self.ready():
            return
        self.prompt_timer.stop()
        p = self.panel
        entry = self.offered
        notes = notes_text(entry)
        box = QMessageBox(p)
        box.setWindowTitle("发现 OK-SP 新版本")
        box.setTextFormat(Qt.PlainText)
        box.setText(f"{VERSION}  →  {entry['version']}")
        box.setInformativeText(notes or "发现新的正式版。")
        install = box.addButton("下载并安装", QMessageBox.AcceptRole)
        manager = None
        if pyappify.is_package_install() and pyappify.can_show_updater():
            manager = box.addButton("更新管理器（CD-KEY）", QMessageBox.ActionRole)
        later = box.addButton("稍后再说", QMessageBox.RejectRole)
        box.setDefaultButton(later)
        box.exec()
        clicked = box.clickedButton()
        if manager is not None and clicked == manager:
            try:
                pyappify.open_updater()
            except Exception as e:
                QMessageBox.warning(p, "无法打开更新管理器", str(e))
            return
        if clicked != install or self.closing:
            self.report(f"已暂缓更新至 {entry['version']}。可随时重新检查。")
            return
        self.download(entry["version"])

    def download(self, version):
        cancel = self.job = threading.Event()
        self.panel.update_button.setEnabled(False)
        self.label.setText(f"正在下载 {version}…")
        self.bar.setRange(0, 0)
        self.dialog.show()
        self.report(f"正在下载 {version}…")

        def work():
            handler = Progress(self.progress.emit)
            logger = logging.getLogger("pyappify")
            logger.addHandler(handler)
            try:
                from pyappify import package_update
                result = package_update.update_to_version(version, timeout=STALL_TIMEOUT,
                                                          exit_event=cancel, start=False)
            except InterruptedError:
                return
            except Exception as e:
                self.downloaded.emit(cancel, None, str(e) or type(e).__name__)
            else:
                self.downloaded.emit(cancel, (version, result["job_path"]), "")
            finally:
                logger.removeHandler(handler)

        threading.Thread(target=work, daemon=True).start()

    def on_progress(self, percent):
        if self.job:
            self.bar.setRange(0, 100)
            self.bar.setValue(percent)

    def cancel(self):
        if self.job:
            self.job.set()
            self.job = None
            self.panel.update_button.setEnabled(True)
            self.report("已取消更新，继续使用当前版本。")

    def on_downloaded(self, cancel, stage, error):
        if cancel is not self.job or self.closing:
            return
        self.job = None
        self.dialog.hide()
        self.panel.update_button.setEnabled(True)
        if stage is None:
            self.report("更新已取消 · " + error)
            QMessageBox.warning(self.panel, "未安装更新", error)
            return
        self.stage = stage
        self.report(f"{stage[0]} 已下载并校验。助手空闲且窗口在前台时安装并重启。")
        self.install_timer.start()
        self.install()

    # --- installing -----------------------------------------------------------

    def install(self):
        if not self.stage or self.closing or not self.ready():
            return
        self.install_timer.stop()
        version, job_path = self.stage
        self.installing = True
        try:
            start_install(job_path)
        except OSError as e:
            self.installing = False
            self.stage = None
            self.report("更新已取消 · " + str(e))
            QMessageBox.warning(self.panel, "未安装更新", str(e))
            return
        # PyAppify replaces the files once OK-SP has exited, then starts it again.
        self.installing = False
        self.closing = True
        self.report(f"正在安装 {version}，助手将重启。")
        self.panel.close()

    def shutdown(self):
        self.closing = True
        for timer in (self.prompt_timer, self.install_timer, self.watch):
            timer.stop()
        for event in (self.check_job, self.job):
            if event:
                event.set()
        self.check_job = self.job = None
        self.dialog.hide()
