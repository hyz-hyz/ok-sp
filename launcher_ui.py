"""Shared first-run and settings UI for the official Silver Palace launcher."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QFileDialog,QHBoxLayout
from qfluentwidgets import FluentIcon as Icon

from entry import discover,official
from panel_kit import Button,Glyph,caption,colors,label,layout,surface


def current_path(saved):
    return saved if official(saved) else discover()


def load_preferences(p,cfg,legacy):
    p.launcher_path=cfg['launcher_path']
    p.launcher_candidate=current_path(p.launcher_path)
    # A fresh install must confirm even a valid suggestion. Prior installs
    # may already be using the desktop shortcut with no explicit path.
    p.launcher_setup_done=(cfg['launcher_setup_done'] or official(p.launcher_path)
                           or (legacy and bool(p.launcher_candidate)))


def show_path(p):
    path=p.launcher_candidate
    if not path:
        p.entry_path.setText('尚未找到启动器，请选择 SilverPalaceLauncherCN 目录下的 Launcher.exe。')
    elif path!=p.launcher_path:
        p.entry_path.setText('桌面快捷方式  ·  '+path)
    else:
        p.entry_path.setText(path)
    p.entry_path.setToolTip(path)


class LauncherDialog(QDialog):
    def __init__(self,parent,candidate,first):
        super().__init__(parent)
        self.setWindowTitle('OK-SP  ·  游戏启动器')
        self.setWindowFlag(Qt.WindowContextHelpButtonHint,False)
        self.setObjectName('gameLauncher')
        self.setStyleSheet('#gameLauncher {background:'+colors()['canvas']+'}')
        self.setFixedWidth(542)
        body=layout(self,margins=(23,22,23,18),gap=15)
        head=QHBoxLayout()
        head.addWidget(Glyph(Icon.GAME,'manual',23))
        head.addWidget(label('选择《白银之城》官方启动器',19,True),1)
        body.addLayout(head)
        body.addWidget(caption('请在 SilverPalaceLauncherCN 文件夹中选择 Launcher.exe。'))
        card=surface()
        body.addWidget(card)
        box=layout(card,margins=(15,13,15,14),gap=8)
        row=QHBoxLayout()
        self.source=label('',14,True)
        row.addWidget(self.source,1)
        self.browse=Button('secondary','选择文件',Icon.FOLDER,self.choose)
        row.addWidget(self.browse)
        box.addLayout(row)
        self.location=label('',13,ink='dim',wrap=True)
        self.location.setMaximumWidth(460)
        box.addWidget(self.location)
        self.error=label('',13,True,ink='danger',wrap=True)
        self.error.hide()
        box.addWidget(self.error)
        body.addWidget(caption('确认后只保存路径，不会启动游戏。以后可在「设置 → 游戏启动器」修改。'))
        buttons=QHBoxLayout()
        buttons.addStretch()
        self.later=Button('flat','稍后设置' if first else '取消',slot=self.reject)
        self.confirm=Button('go','确认位置',Icon.ACCEPT,self.save)
        buttons.addWidget(self.later)
        buttons.addWidget(self.confirm)
        body.addLayout(buttons)
        for item in self.findChildren(Button):item.setAutoDefault(False)
        self.set_candidate(candidate,'检测到启动器' if first else '当前启动器')

    def set_candidate(self,path,source):
        self.path=path if official(path) else ''
        self.source.setText(source if self.path else '请选择启动器')
        self.location.setText(self.path or '没有找到可用的官方启动器。')
        self.location.setToolTip(self.path)
        self.confirm.setEnabled(bool(self.path))
        self.error.hide()
        (self.confirm if self.path else self.browse).setDefault(True)

    def choose(self):
        path,_=QFileDialog.getOpenFileName(self,'选择白银之城官方启动器',self.path,
                                           '白银之城启动器 (Launcher.exe)')
        if not path:return
        self.set_candidate(path,'已选择启动器')
        if not self.path:self.invalid()

    def invalid(self):
        self.confirm.setEnabled(False)
        self.error.setText('无法核对游戏安装目录。请重新选择官方启动器 Launcher.exe。')
        self.error.show()

    def save(self):
        if not official(self.path):
            self.invalid()
            return
        self.accept()


def choose_launcher(p,first=False):
    if p.brewing or p.entering or (first and p.launcher_setup_done):return
    candidate=p.launcher_candidate if first else current_path(p.launcher_path)
    dialog=LauncherDialog(p,candidate,first)
    resume=p.timer.isActive() and not (p.running or p.worker.preparing)
    if resume:p.timer.stop()
    try:
        if dialog.exec()==QDialog.Accepted:
            p.launcher_path=p.launcher_candidate=dialog.path
            show_path(p)
        elif not first:
            return
        p.launcher_setup_done=True
        p.save_config()
    finally:
        dialog.deleteLater()
        if resume:p.timer.start()
