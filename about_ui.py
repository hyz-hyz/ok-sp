"""About screen with offline release notes and links to component projects."""
from pathlib import Path
import re
from PySide6.QtCore import Qt,QUrl,QSize
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLabel,QVBoxLayout,QGridLayout,QMessageBox
from qfluentwidgets import ComboBox,FluentIcon as Icon
from panel_kit import Button,Glyph,label,caption,layout,scroll,surface,rule

ROOT=Path(__file__).resolve().parent
PROJECTS=(
    ('ok-script','窗口采集','ok-oldking/ok-script'),
    ('sp-auto-coffee','咖啡工坊','Qian0318/sp-auto-coffee'),
    ('OK-WW','任务与界面参考','ok-oldking/ok-wuthering-waves'),
    ('OK-NTE','设置与交互参考','ok-oldking/ok-nte'),
)


def notes_by_version(path):
    """Only display the local document's bullet points as plain text."""
    try:lines=path.read_text(encoding='utf-8-sig').splitlines()
    except (OSError,UnicodeError):return {}
    entries={}
    tag=None
    for line in lines:
        if line.startswith('## '):
            match=re.match(r'## OK-SP (v\d+\.\d+\.\d+)\b',line)
            tag=match.group(1) if match else None
        elif tag and line.startswith('- '):
            entries.setdefault(tag,[]).append(line[2:].replace('**','').replace('`',''))
    return entries


def build_about(p,edition,version=None,releases=None):
    area=scroll()
    p.pages['about']=area
    p.content.addWidget(area)
    body=layout(area.widget(),margins=(24,22,24,26),gap=12)
    body.setAlignment(Qt.AlignTop)

    def open_link(target):
        url=QUrl.fromLocalFile(str(target)) if isinstance(target,Path) else QUrl(target)
        if not QDesktopServices.openUrl(url):
            QMessageBox.information(p,'无法打开','请检查默认浏览器或文件关联。\n'+str(target))

    def link(title,icon,target):
        btn=Button('secondary',title,icon,lambda:open_link(target),32)
        btn.setToolTip(str(target))
        return btn

    def heading(title):
        body.addSpacing(5)
        body.addWidget(label(title,17,True))

    def box(horizontal=False):
        widget=surface()
        body.addWidget(widget)
        return layout(widget,horizontal,(18,15,18,15),12)

    header=box(True)
    if p.brand_icon:
        logo=QLabel()
        logo.setPixmap(p.brand_icon.pixmap(QSize(56,56),p.devicePixelRatioF()))
        header.addWidget(logo)
    else:header.addWidget(Glyph(Icon.GAME,'manual',44))
    brand=QVBoxLayout()
    brand.setSpacing(5)
    brand.addWidget(label('OK-SP',21,True))
    brand.addWidget(label((version+'  ·  ' if version else '白银之城  ·  ')+edition,13,ink='dim'))
    header.addLayout(brand,1)
    if releases:
        repo=releases.removesuffix('/releases')
        header.addWidget(link('GitHub',Icon.GITHUB,repo))
        header.addWidget(link('反馈问题',Icon.FEEDBACK,repo+'/issues/new'))
    header.addWidget(link('使用说明',Icon.DOCUMENT,ROOT/'使用说明.md'))

    if version:
        heading('应用更新')
        controls=box(True)
        controls.addWidget(label('当前版本',14,True))
        controls.addWidget(label(version,13,ink='chip'))
        p.update_status=caption('可手动检查正式版更新。')
        controls.addWidget(p.update_status,1)
        p.update_button=Button('secondary','检查更新',Icon.SYNC,lambda:p.updates.check(),34)
        controls.addWidget(p.update_button)

        heading('更新记录')
        details=box()
        from PySide6.QtWidgets import QHBoxLayout
        tools=QHBoxLayout()
        details.addLayout(tools)
        p.history=ComboBox()
        p.history.setAccessibleName('查看版本记录')
        p.history.setToolTip('仅切换更新说明，不安装或回退版本')
        p.history.setFixedWidth(151)
        entries=notes_by_version(ROOT/'CHANGELOG.md')
        if version=='开发版':
            entries[version]=['当前从源码运行。请在下拉列表中选择要查看的版本。']
        for tag in dict.fromkeys([version,*entries]):
            p.history.addItem(tag+('  ·  当前' if tag==version else ''),userData=tag)
        tools.addWidget(p.history)
        tools.addStretch()
        tools.addWidget(link('发布页',Icon.LINK,releases))
        rule(details)
        p.history_text=label('',13,wrap=True)
        p.history_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        p.history_text.setAttribute(Qt.WA_TransparentForMouseEvents,False)
        details.addWidget(p.history_text)
        def show_notes(*_):
            notes=entries.get(p.history.currentData(),[])
            p.history_text.setText('\n'.join('•  '+s for s in notes) or '未找到本地更新说明，可前往发布页查看。')
        p.history.currentIndexChanged.connect(show_notes)
        show_notes()
    else:
        heading('本地版本')
        info=box()
        info.addWidget(caption('当前使用本地构建，功能与配置以本机为准。可在运行日志中查看任务进度。'))

    heading('免责声明')
    warning=box()
    warning.addWidget(label('OK-SP 是独立维护的第三方工具，与《白银之城》官方无关。',14,True,wrap=True))
    warning.addWidget(label('游戏内《公平运营声明》禁止使用第三方辅助工具、自动挂机和模拟操作。前台和后台运行均有账号受限或封禁风险。',14,True,ink='danger',wrap=True))
    warning.addWidget(caption('画面识别出错可能造成误操作或意外消耗游戏资源。按 F8 可停止任务。'))

    heading('相关项目')
    grid=QGridLayout()
    grid.setSpacing(10)
    body.addLayout(grid)
    for i,(title,hint,slug) in enumerate(PROJECTS):
        url='https://github.com/'+slug
        item=Button('task',height=66)
        item.setObjectName('inset')
        item.setAccessibleName('打开 '+title+' 项目页')
        item.setToolTip(url)
        item.clicked.connect(lambda checked=False,target=url:open_link(target))
        row=layout(item,True,(15,0,15,0),12)
        row.addWidget(Glyph(Icon.GITHUB,'dim',18))
        text=QVBoxLayout()
        text.setSpacing(2)
        text.setAlignment(Qt.AlignVCenter)
        text.addWidget(label(title,14,True))
        text.addWidget(label(hint,12,ink='dim'))
        row.addLayout(text,1)
        row.addWidget(Glyph(Icon.LINK,'dim',14))
        grid.addWidget(item,i//2,i%2)
