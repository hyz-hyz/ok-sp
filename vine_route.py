"""Red Vine progression only advances through a verified clear or an unlocked portrait."""
import re
import cv2
from vine_vision import BANK, match, corr
from spcoffee.coffee_bot import BotError


def character_page(g):
    if not (match(g,'role_heading') and match(g,'role_next') and match(g,'challenge')):
        return False
    # On entry the challenge button appears before the portrait animation
    # finishes. The first character has all three numbered portraits on the right.
    if match(g,'hero'):
        return all(match(g,'role_'+str(i),.75) for i in (2,3,4))
    return True


def actor(reader,a,g,menu):
    rect=(72,178,190,296) if menu else (210,470,336,615)
    for scale in (1.1,2.3):
        hits=[int(t) for t,_,_ in reader.words(a,*rect,.76,scale) if re.fullmatch('0[1-4]',t)]
        if len(hits)==1:return hits[0]
    if match(g,'hero' if menu else 'hero_label'):return 1


def overview(reader,a,g):
    if not character_page(g):return
    hero=actor(reader,a,g,True)
    if not hero:return
    for scale in (2.3,4):
        label=''.join(t for t,_,_ in reader.words(a,1044,645,1198,683,.74,scale))
        m=re.fullmatch(r'已通关([0-8])/8',label)
        if m:return hero,int(m[1])


def next_portrait(g,current):
    """Request only a preview. A separate challenge button and clear count prove availability."""
    for number in range(current+1,5):
        t=BANK['role_'+str(number)]
        response=cv2.matchTemplate(g[55:160,20:1240],t,cv2.TM_CCOEFF_NORMED)
        _,score,_,(left,top)=cv2.minMaxLoc(response)
        if score<.81:raise BotError(f'未认清角色 {number:02d} 的编号，未切换')
        x,y=left+38,top+71
        if x+86>=1280:raise BotError('未识别完整的角色卡片')
        lock=corr(g[y+377:y+435,x+19:x+86],BANK['role_lock'])
        if lock>.76:continue
        if lock>.53:raise BotError('角色锁定标志不确定，未切换')
        return number,x+39,y+190
    return (0,0,0)


def level_y(i):
    return round(120+73.5*i)


def cleared(g):
    checks=[]
    for i in range(8):
        y=level_y(i)
        patch=g[y-17:y+17,39:90]
        checks.append(corr(patch,BANK['done_mark'])>.76)
    n=sum(checks)
    if checks!=[True]*n+[False]*(8-n):return None
    return n


def locked(g,i):
    y=level_y(i)
    return corr(g[y-17:y+17,39:90],BANK['level_lock'])>.61


def start_next(bot,initial,stage,selected):
    """Return False at the end. first is the next unplayed zero-based difficulty."""
    reader=bot.v
    previous=bot.current_level
    expected=None
    screen=initial
    for _ in range(6):
        if screen=='hero':
            def menu(a,g):
                info=overview(reader,a,g)
                if not info:return
                if expected is not None and info[0]!=expected:return
                if previous and expected is None:
                    if info[0]!=previous[0] or info[1]!=previous[1]+1:return
                return info
            (hero,first),img=bot.wait(menu,'角色或已通关数量未更新，未开局',12)
            if first==8:
                def portrait(a,g):
                    if menu(a,g)==(hero,first):return next_portrait(g,hero)
                (next_id,x,y),_=bot.wait(portrait,'未确认下一名可用角色')
                if not next_id:return False
                bot.report(f'角色 {hero:02d} 已通关，切换到角色 {next_id:02d}')
                bot.click(x,y,.8)
                expected=next_id
                continue
            expected=hero
            bot.click(1107,632,.65)
        else:
            first=None

        def choice(a,g):
            active=selected(g)
            if active is None:return
            who=actor(reader,a,g,False)
            count=cleared(g)
            if who is None or count is None:return
            if expected is not None and who!=expected:return
            if first is not None and count!=first:return
            if previous and who==previous[0] and count!=previous[1]+1:return
            if previous and expected is None and who!=previous[0]:return
            if count<8 and locked(g,count):return
            return who,count,active
        (hero,index,active),img=bot.wait(choice,'未能确认下一关已解锁，未开局',10)
        if index==8:
            bot.wait(lambda a,g:choice(a,g)==(hero,index,active) and match(g,'level_back'),
                     '未确认关卡返回按钮')
            bot.click(1230,40,.65)
            expected=hero
            screen='hero'
            continue
        if active!=index:bot.click(106,level_y(index),.55)
        bot.wait(lambda a,g:choice(a,g)==(hero,index,index),'角色或目标关卡不一致，未开局')
        bot.current_level=(hero,index)
        bot.difficulty=index
        bot.report(f'逐关挑战 · 角色 {hero:02d} · 第 {index+1}/8 关')
        bot.click(1118,660,.5)
        return True
    raise BotError('没有找到可继续的关卡')

